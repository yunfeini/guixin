import asyncio
import json
import os
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ["LLM_MOCK_MODE"] = "true"

from app.core.config import get_settings
from app.agents.prompts import (
    BATTLEFIELD_SYSTEM_PROMPT,
    ORACLE_JUDGE_SYSTEM_PROMPT,
    XRAG_SYSTEM_PROMPT,
)
from app.models.search import RankedCandidate, SearchPipelineRequest
from app.models.sandbox import RunState, SandboxRunRequest
from app.services.llm_client import LLMClient
from app.services.mock_supabase import MockSupabaseRepository, default_role_schema
from app.services.sandbox_orchestrator import SandboxOrchestrator
from app.services.search_pipeline import SearchPipeline, weighted_rrf
from scripts.generate_mock_cert_report import build_report, layer_summary, load_chain_result


class SystemCases(unittest.TestCase):
    def run_async(self, coro):
        return asyncio.run(coro)

    def make_orchestrator(self) -> tuple[SandboxOrchestrator, MockSupabaseRepository]:
        repository = MockSupabaseRepository()
        orchestrator = SandboxOrchestrator(repository, LLMClient(get_settings()))
        return orchestrator, repository

    def make_request(self) -> SandboxRunRequest:
        return SandboxRunRequest(
            candidate_name="系统测试候选人",
            role_code="ai_backend_l9",
            resume_text=(
                "7年后端经验，主导 Golang 高并发服务，处理 Redis 分布式锁、"
                "幂等重试、故障降级和链路追踪。"
            ),
            selected_abilities=["Golang", "Redis", "高并发", "分布式锁"],
            job_description="需要能处理 Redis 分布式死锁和高并发 RPC 故障的后端架构师",
            mode="sandbox_code",
        )

    def test_01_sandbox_run_reaches_certified_state(self):
        orchestrator, _repository = self.make_orchestrator()
        result = self.run_async(orchestrator.run_full_sandbox(self.make_request()))
        self.assertEqual(result.state, RunState.certified)
        self.assertIsNotNone(result.candidate_dna)
        self.assertIsNotNone(result.battlefield)
        self.assertIsNotNone(result.xrag)
        self.assertIsNotNone(result.judge)

    def test_02_sandbox_run_persists_to_repository(self):
        orchestrator, repository = self.make_orchestrator()
        result = self.run_async(orchestrator.run_full_sandbox(self.make_request()))
        stored = self.run_async(repository.get_run(result.run_id))
        self.assertIsNotNone(stored)
        self.assertEqual(stored.run_id, result.run_id)

    def test_03_agent_events_follow_expected_state_order(self):
        orchestrator, _repository = self.make_orchestrator()
        result = self.run_async(orchestrator.run_full_sandbox(self.make_request()))
        states = [event.state for event in result.events]
        self.assertIn(RunState.provisioning, states)
        self.assertIn(RunState.combat_active, states)
        self.assertIn(RunState.evaluating, states)
        self.assertEqual(states[-1], RunState.certified)

    def test_04_agent_atom_ids_stay_inside_role_schema(self):
        orchestrator, _repository = self.make_orchestrator()
        result = self.run_async(orchestrator.run_full_sandbox(self.make_request()))
        allowed = {ability.atom_id for ability in result.role_schema.abilities}
        dna_atoms = set(result.candidate_dna.target_atom_ids)
        battle_atoms = {item.atom_id for item in result.battlefield.ability_weights}
        judge_atoms = {item.atom_id for item in result.judge.vector_updates}
        self.assertTrue(dna_atoms.issubset(allowed))
        self.assertTrue(battle_atoms.issubset(dna_atoms))
        self.assertTrue(judge_atoms.issubset(battle_atoms))

    def test_05_xrag_policy_contains_token_storm_circuit_breakers(self):
        orchestrator, _repository = self.make_orchestrator()
        result = self.run_async(orchestrator.run_full_sandbox(self.make_request()))
        policy = result.xrag.websocket_policy
        breakers = " ".join(result.xrag.circuit_breakers)
        self.assertGreaterEqual(policy["debounce_ms"], 1000)
        self.assertEqual(policy["max_followups_per_checkpoint"], 1)
        self.assertIn("diff", breakers)

    def test_06_weighted_rrf_promotes_candidates_seen_by_multiple_recall_paths(self):
        fused = weighted_rrf(
            {
                "dense": [
                    RankedCandidate(candidate_id="cand_a", rank=1),
                    RankedCandidate(candidate_id="cand_b", rank=2),
                ],
                "sparse": [
                    RankedCandidate(candidate_id="cand_b", rank=1),
                    RankedCandidate(candidate_id="cand_c", rank=2),
                ],
            },
            {"dense": 0.5, "sparse": 0.5},
            k=60,
            limit=3,
        )
        self.assertEqual(fused[0].candidate_id, "cand_b")
        self.assertEqual([item.rank for item in fused], [1, 2, 3])

    def test_07_search_pipeline_runs_l1_l2_l3_sparse_and_rerank(self):
        result = self.run_async(
            SearchPipeline().run(
                SearchPipelineRequest(
                    query_text="需要高并发 Redis 分布式死锁后端",
                    top_k=3,
                )
            )
        )
        self.assertTrue(result.requirement_profile.profile_id.startswith("jrp_"))
        self.assertEqual(len(result.requirement_profile.target_vec_32), 32)
        self.assertEqual(len(result.requirement_profile.target_vec_128), 128)
        self.assertEqual(len(result.requirement_profile.target_vec_1024), 1024)
        self.assertTrue(result.filter_gate.applied_in_sql_rpc)
        self.assertGreater(len(result.l1_vec32), 0)
        self.assertGreater(len(result.l2_vec128), 0)
        self.assertGreater(len(result.l3_vec1024), 0)
        covered = {item.candidate_id for item in result.l1_vec32 + result.l2_vec128}
        self.assertTrue({item.candidate_id for item in result.sparse_text}.isdisjoint(covered))
        self.assertEqual(result.rerank_payload_fetch_ids, [item.candidate_id for item in result.fused_top])
        self.assertEqual(len(result.final_top), 3)
        self.assertEqual(len(result.rerank_results), 3)

    def test_08_report_builder_outputs_required_frontend_sections(self):
        report = build_report(load_chain_result())
        self.assertEqual(report["schema_version"], "l9-geek-cert-report/v1")
        for key in [
            "candidate",
            "assessment",
            "certification",
            "radar",
            "ability_matrix",
            "battlefield_evidence",
            "xrag_challenges",
            "anti_fraud",
            "frontend_rendering",
        ]:
            self.assertIn(key, report)
        self.assertGreaterEqual(len(report["radar"]["axes"]), 3)

    def test_09_report_anti_fraud_fields_are_derivable_and_well_formed(self):
        report = build_report(load_chain_result())
        anti_fraud = report["anti_fraud"]
        self.assertTrue(anti_fraud["verification_id"].startswith("verify_"))
        self.assertEqual(len(anti_fraud["verification_id"]), 39)
        self.assertTrue(anti_fraud["ledger_hash"].startswith("sha256:"))
        self.assertEqual(len(anti_fraud["ledger_hash"]), 71)
        self.assertGreaterEqual(anti_fraud["source_trace"]["agent_trace_count"], 0)

    def test_10_schema_file_and_vector_layers_cover_required_dimensions(self):
        schema = json.loads(
            (PROJECT_ROOT / "schemas" / "geek_certification_report.schema.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertIn("radar", schema["properties"])
        self.assertIn("anti_fraud", schema["properties"])
        vector_updates = [
            {"atom_id": 42, "score": 0.5},
            {"atom_id": 145, "score": 0.7},
            {"atom_id": 377, "score": 0.6},
        ]
        self.assertEqual(layer_summary(32, vector_updates)["dimension"], 32)
        self.assertEqual(layer_summary(128, vector_updates)["dimension"], 128)
        self.assertEqual(layer_summary(1024, vector_updates)["dimension"], 1024)
        ddl = (PROJECT_ROOT / "sql" / "001_l9_refactor.sql").read_text(encoding="utf-8")
        for table_name in [
            "ability_library",
            "ability_taxonomy_nodes",
            "ability_taxonomy_edges",
            "role_schemas",
            "question_ability_scores",
            "candidate_vectors",
            "job_requirement_profiles",
            "search_candidate_scores",
        ]:
            self.assertIn(table_name, ddl)
        self.assertIn("using hnsw", ddl.lower())
        self.assertIn("search_candidates_by_vec32", ddl)
        review = (PROJECT_ROOT / "reports" / "legacy_schema_review.md").read_text(encoding="utf-8")
        self.assertIn("49", review)
        self.assertIn("51", review)
        self.assertIn("系统性缺陷", review)

    def test_11_prompts_encode_battlefield_xrag_and_oracle_hard_requirements(self):
        for phrase in [
            "链路 A：代码/工程岗 Sandbox Mode",
            "归心私有 RPC 框架",
            "完整 Markdown 文档入口",
            "runtime_attack_surface",
            "链路 B：产品/架构岗 Interview & PRD Mode",
            "成本超标 300%",
        ]:
            self.assertIn(phrase, BATTLEFIELD_SYSTEM_PROMPT)
        for phrase in [
            "WebSocket",
            "代码运行通过测试用例",
            "停留超过 60 秒",
            "模拟 Redis 节点宕机",
            "语音/文本回答摘要",
            "逻辑漏洞或资源悖论",
        ]:
            self.assertIn(phrase, XRAG_SYSTEM_PROMPT)
        for phrase in [
            "完整 Battle_Log",
            "代码 Diff",
            "X-RAG 追问问答对",
            "耗时 TTR",
            "capability_vector_1024",
            "profile_data.verified_skills",
            "profile_data.reranker_payload",
        ]:
            self.assertIn(phrase, ORACLE_JUDGE_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main(verbosity=2)

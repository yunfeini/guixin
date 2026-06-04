from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from time import monotonic
from uuid import uuid4

from app.models.search import (
    FilterGateResult,
    RankedCandidate,
    RequirementProfile,
    RerankResult,
    RetrievalLogItem,
    SearchPipelineRequest,
    SearchPipelineResult,
)


@dataclass(frozen=True)
class RecallPlan:
    l1_limit: int = 200
    l2_limit: int = 80
    l3_limit: int = 40
    sparse_limit: int = 40
    fused_limit: int = 30
    rrf_k: int = 60


class MockSearchRPC:
    async def create_requirement_profile(self, query_text: str) -> RequirementProfile:
        tags = []
        for tag in ["高并发", "Redis", "死锁", "后端", "Golang", "分布式"]:
            if tag.lower() in query_text.lower():
                tags.append(tag)
        if not tags:
            tags = ["后端", "系统设计"]
        target_vec1024 = [0.0] * 1024
        for idx in [41, 144, 187, 230, 376, 511]:
            target_vec1024[idx] = 0.82
        target_vec128 = [0.0] * 128
        target_vec32 = [0.0] * 32
        for atom_index, score in enumerate(target_vec1024, start=1):
            if score <= 0:
                continue
            target_vec128[(atom_index - 1) % 128] = max(target_vec128[(atom_index - 1) % 128], score)
            target_vec32[(atom_index - 1) % 32] = max(target_vec32[(atom_index - 1) % 32], score)
        return RequirementProfile(
            profile_id=f"jrp_{uuid4().hex[:16]}",
            query_text=query_text,
            query_text_clean=query_text.strip(),
            extracted_tags=tags,
            target_vec_32=target_vec32,
            target_vec_128=target_vec128,
            target_vec_1024=target_vec1024,
            ability_weights={tag: round(1 / len(tags), 4) for tag in tags},
            must_have_abilities=[tag for tag in tags if tag in {"Redis", "死锁", "高并发"}],
            nice_to_have_abilities=[tag for tag in tags if tag not in {"Redis", "死锁", "高并发"}],
            llm_parse_payload={"parser": "mock_query_parser", "source": "deterministic_tags"},
        )

    async def filter_gate(self, profile: RequirementProfile, filters: dict) -> FilterGateResult:
        return FilterGateResult(
            filters=filters or {"visibility": "public", "private_pool": "allowed"},
            eligible_count=1200,
            dropped_count=37,
            applied_in_sql_rpc=True,
        )

    async def search_candidates_by_vec32(
        self, profile_id: str, _target_vec32: list[float], limit: int, filters: dict
    ) -> list[RankedCandidate]:
        return [
            RankedCandidate(candidate_id=f"cand_{idx:03d}", rank=idx, score=1 - idx / 260)
            for idx in range(1, min(limit, 12) + 1)
        ]

    async def search_candidates_by_vec128(
        self, profile_id: str, candidate_ids: list[str], limit: int
    ) -> list[RankedCandidate]:
        preferred = candidate_ids[2:8] + candidate_ids[:2] + candidate_ids[8:]
        return [
            RankedCandidate(candidate_id=candidate_id, rank=rank, score=1 - rank / 140)
            for rank, candidate_id in enumerate(preferred[:limit], start=1)
        ]

    async def search_candidates_by_vec1024(
        self, profile: RequirementProfile, candidate_ids: list[str], limit: int
    ) -> list[RankedCandidate]:
        preferred = list(reversed(candidate_ids[:8])) + candidate_ids[8:]
        results = []
        for rank, candidate_id in enumerate(preferred[:limit], start=1):
            must_have_boost = 0.025 if profile.must_have_abilities else 0.0
            hard_drop = candidate_id == "cand_012" and "Redis" in profile.must_have_abilities
            if hard_drop:
                continue
            results.append(
                RankedCandidate(
                    candidate_id=candidate_id,
                    rank=len(results) + 1,
                    score=round(1 - rank / 100 + must_have_boost, 6),
                )
            )
        return results

    async def sparse_text_recall_sidecar(
        self, tags: list[str], covered_candidate_ids: set[str], limit: int
    ) -> list[RankedCandidate]:
        seed_ids = ["cand_007", "cand_002", "cand_014", "cand_009", "cand_021"]
        boost = 0.02 * len(tags)
        sidecar_ids = [candidate_id for candidate_id in seed_ids if candidate_id not in covered_candidate_ids]
        return [
            RankedCandidate(candidate_id=candidate_id, rank=rank, score=0.72 + boost - rank / 100)
            for rank, candidate_id in enumerate(sidecar_ids[:limit], start=1)
        ]

    async def fetch_reranker_payloads(self, candidate_ids: list[str]) -> dict[str, str]:
        return {
            candidate_id: (
                f"{candidate_id} verified payload: Redis distributed locking, high-concurrency RPC, "
                "fallback evidence, and latest assessment summary."
            )
            for candidate_id in candidate_ids
        }

    async def rerank(
        self,
        profile: RequirementProfile,
        candidates: list[RankedCandidate],
        payloads: dict[str, str],
        top_k: int,
    ) -> list[RerankResult]:
        query_text = profile.query_text
        query_boost = 0.03 if "Redis" in query_text else 0.0
        reranked = []
        for candidate in candidates:
            payload = payloads[candidate.candidate_id]
            redis_boost = 0.04 if "Redis" in payload else 0.0
            score = min(1.0, round(candidate.score * 8 + query_boost + redis_boost, 6))
            reranked.append(
                RerankResult(
                    candidate_id=candidate.candidate_id,
                    rank=999,
                    rerank_score=score,
                    decision_reason="Cross-encoder mock matched query against reranker_payload evidence.",
                    missing_abilities=[] if "Redis" in payload else profile.must_have_abilities,
                    strength_abilities=profile.must_have_abilities[:3],
                    risk_flags=[],
                )
            )
        reranked.sort(key=lambda item: item.rerank_score, reverse=True)
        return [
            item.model_copy(update={"rank": rank})
            for rank, item in enumerate(reranked[:top_k], start=1)
        ]


def weighted_rrf(
    ranked_lists: dict[str, list[RankedCandidate]],
    weights: dict[str, float],
    *,
    k: int = 60,
    limit: int = 30,
) -> list[RankedCandidate]:
    scores: defaultdict[str, float] = defaultdict(float)
    for source_name, candidates in ranked_lists.items():
        source_weight = weights.get(source_name, 1.0)
        for candidate in candidates:
            scores[candidate.candidate_id] += source_weight / (k + candidate.rank)

    fused = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:limit]
    return [
        RankedCandidate(candidate_id=candidate_id, rank=rank, score=round(score, 8))
        for rank, (candidate_id, score) in enumerate(fused, start=1)
    ]


class SearchPipeline:
    def __init__(self, rpc: MockSearchRPC | None = None, plan: RecallPlan | None = None):
        self.rpc = rpc or MockSearchRPC()
        self.plan = plan or RecallPlan()

    async def run(self, request: SearchPipelineRequest) -> SearchPipelineResult:
        retrieval_log: list[RetrievalLogItem] = []

        start = monotonic()
        profile = await self.rpc.create_requirement_profile(request.query_text)
        retrieval_log.append(
            RetrievalLogItem(
                stage="QueryParserAgent.persist_requirement_profile",
                input_count=1,
                output_count=1,
                latency_ms=int((monotonic() - start) * 1000),
            )
        )

        start = monotonic()
        filter_gate = await self.rpc.filter_gate(profile, request.filters)
        retrieval_log.append(
            RetrievalLogItem(
                stage="FilterGate.sql_rpc",
                input_count=filter_gate.eligible_count + filter_gate.dropped_count,
                output_count=filter_gate.eligible_count,
                latency_ms=int((monotonic() - start) * 1000),
                eliminated_reason="hard filters: city/remote/salary/experience/private_pool/visibility",
            )
        )

        start = monotonic()
        l1 = await self.rpc.search_candidates_by_vec32(
            profile.profile_id, profile.target_vec_32, self.plan.l1_limit, filter_gate.filters
        )
        retrieval_log.append(
            RetrievalLogItem(stage="L1.vec32_coarse_recall", input_count=filter_gate.eligible_count, output_count=len(l1), latency_ms=int((monotonic() - start) * 1000))
        )

        start = monotonic()
        l2 = await self.rpc.search_candidates_by_vec128(
            profile.profile_id, [item.candidate_id for item in l1], self.plan.l2_limit
        )
        retrieval_log.append(
            RetrievalLogItem(stage="L2.vec128_mid_recall", input_count=len(l1), output_count=len(l2), latency_ms=int((monotonic() - start) * 1000))
        )

        start = monotonic()
        l3 = await self.rpc.search_candidates_by_vec1024(profile, [item.candidate_id for item in l2], self.plan.l3_limit)
        retrieval_log.append(
            RetrievalLogItem(stage="L3.vec1024_precise_recall_with_must_have", input_count=len(l2), output_count=len(l3), latency_ms=int((monotonic() - start) * 1000), eliminated_reason="hard drop if must_have ability is absent")
        )

        covered = {item.candidate_id for item in l1 + l2}
        start = monotonic()
        sparse = await self.rpc.sparse_text_recall_sidecar(
            profile.extracted_tags, covered, self.plan.sparse_limit
        )
        retrieval_log.append(
            RetrievalLogItem(stage="SparseText.sidecar_jsonb_bm25", input_count=filter_gate.eligible_count - len(covered), output_count=len(sparse), latency_ms=int((monotonic() - start) * 1000), eliminated_reason="sidecar only supplements candidates missed by L1/L2")
        )

        start = monotonic()
        fused = weighted_rrf(
            {
                "vec32": l1,
                "vec128": l2,
                "vec1024": l3,
                "sparse_text": sparse,
            },
            {
                "vec32": 0.15,
                "vec128": 0.25,
                "vec1024": 0.40,
                "sparse_text": 0.20,
            },
            k=self.plan.rrf_k,
            limit=self.plan.fused_limit,
        )
        retrieval_log.append(
            RetrievalLogItem(stage="RRF.backend_memory_no_llm", input_count=len(l1) + len(l2) + len(l3) + len(sparse), output_count=len(fused), latency_ms=int((monotonic() - start) * 1000))
        )

        rerank_payload_fetch_ids = [item.candidate_id for item in fused]
        payloads = await self.rpc.fetch_reranker_payloads(rerank_payload_fetch_ids)
        rerank_results = await self.rpc.rerank(profile, fused, payloads, request.top_k)
        final_top = [
            RankedCandidate(
                candidate_id=item.candidate_id,
                rank=item.rank,
                score=item.rerank_score,
            )
            for item in rerank_results
        ]
        retrieval_log.append(
            RetrievalLogItem(stage="CrossEncoder.rerank_after_payload_fetch", input_count=len(payloads), output_count=len(final_top), latency_ms=0)
        )
        return SearchPipelineResult(
            query_text=request.query_text,
            requirement_profile=profile,
            filter_gate=filter_gate,
            extracted_tags=profile.extracted_tags,
            l1_vec32=l1,
            l2_vec128=l2,
            l3_vec1024=l3,
            sparse_text=sparse,
            fused_top=fused,
            rerank_payload_fetch_ids=rerank_payload_fetch_ids,
            final_top=final_top,
            rerank_results=rerank_results,
            retrieval_log=retrieval_log,
        )

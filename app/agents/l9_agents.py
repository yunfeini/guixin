from __future__ import annotations

import hashlib
from typing import Any

from app.agents.base import BaseAgent
from app.agents.prompts import (
    BATTLEFIELD_SYSTEM_PROMPT,
    INGESTION_SYSTEM_PROMPT,
    ORACLE_JUDGE_SYSTEM_PROMPT,
    XRAG_SYSTEM_PROMPT,
)
from app.models.sandbox import (
    BattlefieldOutput,
    CandidateDNA,
    CombatMode,
    OracleJudgeOutput,
    XragOutput,
)


def _select_language(resume_text: str, selected_abilities: list[str]) -> str | None:
    text = " ".join([resume_text, *selected_abilities]).lower()
    for marker, language in [
        ("golang", "Go"),
        ("go ", "Go"),
        ("python", "Python"),
        ("java", "Java"),
        ("typescript", "TypeScript"),
        ("rust", "Rust"),
    ]:
        if marker in text:
            return language
    return None


class IngestionAgent(BaseAgent[CandidateDNA]):
    agent_name = "ingestion"
    system_prompt = INGESTION_SYSTEM_PROMPT
    output_model = CandidateDNA

    def mock(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = payload["request"]
        role_schema = payload["role_schema"]
        resume_text: str = request["resume_text"]
        selected = request.get("selected_abilities", [])
        abilities = role_schema["abilities"]
        dominant_language = _select_language(resume_text, selected)
        selected_atom_ids = [item["atom_id"] for item in abilities[: min(6, len(abilities))]]
        evidence = []
        for item in abilities[: min(4, len(abilities))]:
            evidence.append(
                {
                    "atom_id": item["atom_id"],
                    "ability_name": item["name"],
                    "evidence": f"Resume and selected direction indicate {item['name']} exposure.",
                    "confidence": 0.72,
                }
            )

        seniority = "staff_plus" if "架构" in resume_text or "architect" in resume_text.lower() else "senior"
        return {
            "candidate_name": request["candidate_name"],
            "role_code": request["role_code"],
            "seniority_signal": seniority,
            "dominant_language": dominant_language,
            "target_atom_ids": selected_atom_ids,
            "evidence": evidence,
            "risk_flags": [],
        }


class BattlefieldAgent(BaseAgent[BattlefieldOutput]):
    agent_name = "battlefield"
    system_prompt = BATTLEFIELD_SYSTEM_PROMPT
    output_model = BattlefieldOutput

    def mock(self, payload: dict[str, Any]) -> dict[str, Any]:
        dna = payload["candidate_dna"]
        request = payload["request"]
        role_schema = payload["role_schema"]
        abilities = role_schema["abilities"]
        role_blueprint = role_schema.get("role_blueprint", {})
        mode = request["mode"]
        language = dna.get("dominant_language") or "Python"

        if mode == CombatMode.sandbox_code:
            title = f"{language} private RPC shard meltdown"
            tasks = [
                "Read the private RPC markdown contract and identify the hidden failure mode.",
                "Patch the deadlock-prone lock renewal path without breaking idempotency.",
                "Add a graceful degradation branch for Redis node outage.",
            ]
            blueprint = {
                "blueprint_id": role_blueprint.get("blueprint_id", "fallback_blueprint"),
                "meta_template": role_blueprint.get("meta_template", "private_rpc_residue"),
                "private_framework": role_blueprint.get("sandbox_mode", {}).get(
                    "private_framework", "Guixin-RPC/ShardGate"
                ),
                "seed_bug": "lock renewal and retry loop can deadlock under partial Redis outage",
                "required_artifacts": role_blueprint.get("sandbox_mode", {}).get("required_artifacts", []),
                "hidden_failure_modes": role_blueprint.get("sandbox_mode", {}).get("hidden_failure_modes", []),
                "runtime": language,
            }
        else:
            title = "LLM inference cost crisis PRD drill"
            tasks = [
                "Produce a 10-minute PRD adjustment plan under cost and accuracy constraints.",
                "Defend the trade-off between latency, token budget, and customer SLA.",
            ]
            blueprint = {
                "blueprint_id": role_blueprint.get("blueprint_id", "fallback_blueprint"),
                "meta_template": "interview_prd_mode",
                "business_conflict": "inference cost exceeds budget by 300 percent",
                "blocked_option": "customer rejects quality downgrade",
            }

        selected_ids = set(dna.get("target_atom_ids") or [])
        weighted = [item for item in abilities if item["atom_id"] in selected_ids] or abilities[:4]
        weight = round(1 / len(weighted), 5)
        return {
            "title": title,
            "mode": mode,
            "private_blueprint": blueprint,
            "tasks": tasks,
            "ability_weights": [
                {
                    "atom_id": item["atom_id"],
                    "ability_name": item["name"],
                    "weight": weight,
                }
                for item in weighted
            ],
            "timebox_minutes": 45,
        }


class XragAgent(BaseAgent[XragOutput]):
    agent_name = "xrag"
    system_prompt = XRAG_SYSTEM_PROMPT
    output_model = XragOutput

    def mock(self, payload: dict[str, Any]) -> dict[str, Any]:
        battlefield = payload["battlefield"]
        atom_ids = [item["atom_id"] for item in battlefield["ability_weights"][:3]]
        return {
            "websocket_policy": {
                "debounce_ms": 3000,
                "checkpoint_window_minutes": 5,
                "trigger_sources": ["test_failure_log", "runtime_checkpoint", "idle_timeout"],
                "max_followups_per_checkpoint": 1,
            },
            "followups": [
                {
                    "trigger": "unit tests pass while Redis outage simulation is enabled",
                    "injection": "simulate Redis primary node outage and duplicate lock token",
                    "question": "Your patch passes the happy path. Explain how it prevents duplicated critical-section execution during failover.",
                    "target_atom_ids": atom_ids,
                    "severity": "critical",
                }
            ],
            "circuit_breakers": [
                "stop_xrag_after_3_failed_model_calls",
                "collapse_repeated_diff_events_into_checkpoint",
                "fallback_to_static_followup_when_latency_exceeds_15s",
            ],
        }


class OracleJudgeAgent(BaseAgent[OracleJudgeOutput]):
    agent_name = "oracle_judge"
    system_prompt = ORACLE_JUDGE_SYSTEM_PROMPT
    output_model = OracleJudgeOutput

    def mock(self, payload: dict[str, Any]) -> dict[str, Any]:
        run_id = payload["run_id"]
        battlefield = payload["battlefield"]
        xrag = payload["xrag"]
        signature_input = f"{run_id}:{battlefield['scenario_id']}:{len(xrag['followups'])}"
        signature = hashlib.sha256(signature_input.encode("utf-8")).hexdigest()[:24]

        updates = []
        radar = []
        capability_vector = [0.0] * 1024
        for index, item in enumerate(battlefield["ability_weights"]):
            score = round(max(0.55, 0.86 - index * 0.04), 2)
            capability_vector[item["atom_id"] - 1] = score
            updates.append(
                {
                    "atom_id": item["atom_id"],
                    "score": score,
                    "rationale": f"Validated by scenario task evidence for {item['ability_name']}.",
                }
            )
            radar.append(
                {
                    "axis": item["ability_name"],
                    "score": score,
                    "weight": item["weight"],
                }
            )

        verified = [item["ability_name"] for item in battlefield["ability_weights"][:5]]
        reranker_payload = (
            "候选人在私有沙箱中处理高并发、故障注入与降级设计，能解释关键锁路径风险，"
            "并给出可运行的恢复策略。X-RAG 追问下表现稳定，证据与岗位核心能力匹配。"
        )
        return {
            "vector_updates": updates,
            "capability_vector_1024": capability_vector,
            "verified_skills": verified,
            "profile_data": {
                "verified_skills": verified,
                "reranker_payload": reranker_payload,
                "battlefield_summary": battlefield["title"],
            },
            "reranker_payload": reranker_payload,
            "radar": radar,
            "combat_confidence": 0.86,
            "anti_fraud_signature": signature,
        }

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def load_chain_result() -> dict[str, Any]:
    path = PROJECT_ROOT / "full_chain_result.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    seed = uuid4().hex
    candidate_suffix = seed[:6]
    run_id = str(uuid4())
    scenario_id = f"scenario_{seed[6:14]}"
    return {
        "sandbox": {
            "run_id": run_id,
            "state": "CERTIFIED",
            "candidate_dna": {
                "candidate_name": f"Candidate-{candidate_suffix}",
                "role_code": "ai_backend_l9",
                "seniority_signal": "senior",
                "dominant_language": "Go",
                "risk_flags": ["mock data generated without battle log"],
            },
            "role_schema": {
                "role_name": "L9 AI Backend Architect",
                "abilities": [],
            },
            "battlefield": {
                "scenario_id": scenario_id,
                "title": f"Private RPC Failure Drill {seed[14:20]}",
                "mode": "sandbox_code",
                "tasks": ["Diagnose lock renewal failure"],
                "ability_weights": [],
                "timebox_minutes": 45,
            },
            "xrag": {"followups": []},
            "judge": {
                "vector_updates": [
                    {
                        "atom_id": 42,
                        "score": 0.58,
                        "rationale": "Generated evidence for concurrency control under private RPC load.",
                    },
                    {
                        "atom_id": 145,
                        "score": 0.62,
                        "rationale": "Generated evidence for distributed lock handling.",
                    },
                    {
                        "atom_id": 377,
                        "score": 0.54,
                        "rationale": "Generated evidence for degradation and fallback reasoning.",
                    },
                ],
                "verified_skills": ["redis_distributed_locking"],
                "reranker_payload": "Mock candidate completed a private lock failure drill.",
                "radar": [
                    {"axis": "goroutine_concurrency_control", "score": 0.58, "weight": 0.33},
                    {"axis": "redis_distributed_locking", "score": 0.62, "weight": 0.34},
                    {"axis": "degradation_and_fallback", "score": 0.54, "weight": 0.33},
                ],
                "combat_confidence": 0.55,
                "anti_fraud_signature": f"{run_id}:{scenario_id}:{seed[-12:]}",
            },
            "events": [],
            "traces": [],
        }
    }


def sha256_json(data: Any) -> str:
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def recommendation_tier(overall_score: float, confidence: float) -> str:
    if confidence < 0.35:
        return "LOW_EVIDENCE"
    if overall_score >= 0.86:
        return "S"
    if overall_score >= 0.74:
        return "A"
    if overall_score >= 0.60:
        return "B"
    return "C"


def ability_name_map(sandbox: dict[str, Any]) -> dict[int, str]:
    names: dict[int, str] = {}
    for ability in sandbox.get("role_schema", {}).get("abilities", []):
        names[int(ability["atom_id"])] = ability["name"]
    for ability in sandbox.get("battlefield", {}).get("ability_weights", []):
        names[int(ability["atom_id"])] = ability["ability_name"]
    return names


def ability_weight_map(sandbox: dict[str, Any]) -> dict[int, float]:
    return {
        int(item["atom_id"]): float(item.get("weight", 0.0))
        for item in sandbox.get("battlefield", {}).get("ability_weights", [])
    }


def layer_summary(dimension: int, vector_updates: list[dict[str, Any]]) -> dict[str, Any]:
    if dimension == 1024:
        top_indices = [
            {"index": int(item["atom_id"]), "score": float(item["score"])}
            for item in sorted(vector_updates, key=lambda row: row["score"], reverse=True)[:8]
        ]
    else:
        buckets: dict[int, float] = {}
        for item in vector_updates:
            bucket = ((int(item["atom_id"]) - 1) % dimension) + 1
            buckets[bucket] = max(buckets.get(bucket, 0.0), float(item["score"]))
        top_indices = [
            {"index": index, "score": score}
            for index, score in sorted(buckets.items(), key=lambda row: row[1], reverse=True)[:8]
        ]
    return {
        "dimension": dimension,
        "non_zero_count": len(top_indices),
        "coverage": round(len(top_indices) / dimension, 5),
        "top_indices": top_indices,
    }


def vector_layer_summary(dimension: int, vector_1024: list[float]) -> dict[str, Any]:
    if not vector_1024:
        return layer_summary(dimension, [])
    if dimension == 1024:
        indexed = [(index, score) for index, score in enumerate(vector_1024, start=1) if score > 0]
    else:
        buckets: dict[int, float] = {}
        for atom_id, score in enumerate(vector_1024, start=1):
            if score <= 0:
                continue
            bucket = ((atom_id - 1) % dimension) + 1
            buckets[bucket] = max(buckets.get(bucket, 0.0), float(score))
        indexed = list(buckets.items())
    top_indices = [
        {"index": index, "score": score}
        for index, score in sorted(indexed, key=lambda row: row[1], reverse=True)[:8]
    ]
    non_zero_count = len(indexed)
    return {
        "dimension": dimension,
        "non_zero_count": non_zero_count,
        "coverage": round(non_zero_count / dimension, 5),
        "top_indices": top_indices,
    }


def build_report(chain_result: dict[str, Any]) -> dict[str, Any]:
    sandbox = chain_result["sandbox"]
    candidate_dna = sandbox["candidate_dna"]
    battlefield = sandbox["battlefield"]
    judge = sandbox["judge"]
    vector_updates = judge["vector_updates"]
    capability_vector = judge.get("capability_vector_1024") or []
    profile_data = judge.get("profile_data") or {}
    name_by_atom = ability_name_map(sandbox)
    weight_by_atom = ability_weight_map(sandbox)
    ledger_hash = sha256_json(
        {
            "run_id": sandbox["run_id"],
            "scenario_id": battlefield["scenario_id"],
            "vector_updates": vector_updates,
            "signature": judge["anti_fraud_signature"],
        }
    )
    report_hash = sha256_json({"run_id": sandbox["run_id"], "ledger_hash": ledger_hash})
    overall_score = round(
        sum(float(item["score"]) * weight_by_atom.get(int(item["atom_id"]), 1.0) for item in vector_updates)
        / max(sum(weight_by_atom.get(int(item["atom_id"]), 1.0) for item in vector_updates), 1e-9),
        5,
    )
    confidence = float(judge["combat_confidence"])

    radar_axes = []
    judge_radar = judge.get("radar") or []
    if judge_radar:
        for index, item in enumerate(judge_radar, start=1):
            radar_axes.append(
                {
                    "axis_id": f"radar_{index:02d}",
                    "label": item["axis"],
                    "score": float(item["score"]),
                    "weight": float(item["weight"]),
                    "evidence_count": 1,
                }
            )
    else:
        for item in vector_updates:
            atom_id = int(item["atom_id"])
            radar_axes.append(
                {
                    "axis_id": f"atom_{atom_id}",
                    "label": name_by_atom.get(atom_id, f"atom_{atom_id}"),
                    "score": float(item["score"]),
                    "weight": weight_by_atom.get(atom_id, 0.0),
                    "evidence_count": 1,
                }
            )

    top_atoms = [
        {
            "atom_id": int(item["atom_id"]),
            "ability_name": name_by_atom.get(int(item["atom_id"]), f"atom_{item['atom_id']}"),
            "score": float(item["score"]),
            "weight": weight_by_atom.get(int(item["atom_id"]), 0.0),
            "rationale": item["rationale"],
        }
        for item in sorted(vector_updates, key=lambda row: row["score"], reverse=True)
    ]

    return {
        "schema_version": "l9-geek-cert-report/v1",
        "report_id": f"gcr_{report_hash[:24]}",
        "issued_at": datetime.now(timezone.utc).isoformat(),
        "candidate": {
            "candidate_id": f"cand_{sha256_json(candidate_dna)[:12]}",
            "display_name": candidate_dna["candidate_name"],
            "role_code": candidate_dna["role_code"],
            "role_name": sandbox.get("role_schema", {}).get("role_name", "L9 Certification Role"),
            "seniority_signal": candidate_dna["seniority_signal"],
            "dominant_language": candidate_dna.get("dominant_language"),
            "verified_skill_tags": profile_data.get("verified_skills") or judge.get("verified_skills", []),
        },
        "assessment": {
            "run_id": sandbox["run_id"],
            "scenario_id": battlefield["scenario_id"],
            "scenario_title": battlefield["title"],
            "mode": battlefield["mode"],
            "state": sandbox["state"],
            "timebox_minutes": battlefield["timebox_minutes"],
            "agent_latency_ms": {
                trace["agent_name"]: trace["latency_ms"]
                for trace in sandbox.get("traces", [])
            },
        },
        "certification": {
            "overall_score": overall_score,
            "combat_confidence": confidence,
            "recommendation_tier": recommendation_tier(overall_score, confidence),
            "reranker_payload": judge["reranker_payload"],
            "risk_flags": candidate_dna.get("risk_flags", []),
        },
        "radar": {
            "scale": {"min": 0, "max": 1},
            "axes": radar_axes,
        },
        "ability_matrix": {
            "vector_version": f"l9-v1:{battlefield['scenario_id']}",
            "layers": {
                "macro_32": vector_layer_summary(32, capability_vector) if capability_vector else layer_summary(32, vector_updates),
                "family_128": vector_layer_summary(128, capability_vector) if capability_vector else layer_summary(128, vector_updates),
                "atom_1024": vector_layer_summary(1024, capability_vector) if capability_vector else layer_summary(1024, vector_updates),
            },
            "top_atoms": top_atoms,
        },
        "battlefield_evidence": [
            {
                "evidence_id": f"task_{index:02d}",
                "kind": "task",
                "summary": task,
                "linked_atom_ids": [item["atom_id"] for item in battlefield.get("ability_weights", [])],
                "confidence": confidence,
            }
            for index, task in enumerate(battlefield.get("tasks", []), start=1)
        ]
        + [
            {
                "evidence_id": f"judge_{item['atom_id']}",
                "kind": "judge_rationale",
                "summary": item["rationale"],
                "linked_atom_ids": [int(item["atom_id"])],
                "confidence": confidence,
            }
            for item in vector_updates
        ],
        "xrag_challenges": sandbox.get("xrag", {}).get("followups", []),
        "anti_fraud": {
            "signature": judge["anti_fraud_signature"],
            "signature_algorithm": "sha256-run-scenario-evidence-v1",
            "verification_id": f"verify_{report_hash[:32]}",
            "ledger_hash": f"sha256:{ledger_hash}",
            "source_trace": {
                "run_id": sandbox["run_id"],
                "scenario_id": battlefield["scenario_id"],
                "agent_trace_count": len(sandbox.get("traces", [])),
                "event_count": len(sandbox.get("events", [])),
            },
        },
        "frontend_rendering": {
            "theme": "ops_dark",
            "default_view": "radar",
            "sections": ["summary", "radar", "ability_matrix", "battlefield", "xrag", "anti_fraud"],
        },
    }


def main() -> None:
    report = build_report(load_chain_result())
    output_path = PROJECT_ROOT / "mock_outputs" / "geek_certification_report.mock.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output_path)


if __name__ == "__main__":
    main()

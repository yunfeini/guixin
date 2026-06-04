from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
from uuid import UUID

from app.models.sandbox import RoleAbility, RoleSchema, SandboxRunResult


def default_role_schema(role_code: str = "ai_backend_l9") -> RoleSchema:
    return RoleSchema(
        role_code=role_code,
        role_name="L9 AI Backend Architect",
        version="ai_backend_l9.locked.2026-06",
        version_status="locked",
        dimensions=[
            "concurrency_control",
            "distributed_storage",
            "failure_recovery",
            "system_design",
            "observability",
            "ai_engineering",
        ],
        abilities=[
            RoleAbility(atom_id=42, name="goroutine_concurrency_control", dimension="concurrency_control", weight=0.16),
            RoleAbility(atom_id=145, name="redis_distributed_locking", dimension="distributed_storage", weight=0.18),
            RoleAbility(atom_id=188, name="idempotent_retry_design", dimension="failure_recovery", weight=0.14),
            RoleAbility(atom_id=231, name="rpc_timeout_budgeting", dimension="system_design", weight=0.12),
            RoleAbility(atom_id=377, name="degradation_and_fallback", dimension="failure_recovery", weight=0.16),
            RoleAbility(atom_id=512, name="observability_slo_debugging", dimension="observability", weight=0.12),
            RoleAbility(atom_id=777, name="llm_context_engineering", dimension="ai_engineering", weight=0.12),
        ],
        role_blueprint={
            "blueprint_id": "role_blueprint_ai_backend_shardgate_v1",
            "meta_template": "private_rpc_deadlock_residue",
            "sandbox_mode": {
                "private_framework": "Guixin-RPC/ShardGate",
                "required_artifacts": [
                    "README.md contract",
                    "broken lock renewal path",
                    "redis outage simulator",
                    "latency and duplicate execution tests",
                ],
                "hidden_failure_modes": [
                    "lock token replay",
                    "retry loop deadlock",
                    "context cancellation leak",
                ],
            },
            "interview_prd_mode": {
                "business_conflict": "LLM inference gateway cost exceeds budget while SLA cannot drop",
                "timebox_minutes": 20,
            },
        },
    )


@dataclass
class MockSupabaseRepository:
    """In-memory repository with the same service boundary as a Supabase adapter."""

    runs: dict[UUID, SandboxRunResult] = field(default_factory=dict)
    _lock: Lock = field(default_factory=Lock)

    async def get_role_schema(self, role_code: str) -> RoleSchema:
        return default_role_schema(role_code)

    async def save_run(self, run: SandboxRunResult) -> SandboxRunResult:
        with self._lock:
            self.runs[run.run_id] = run
        return run

    async def get_run(self, run_id: UUID) -> SandboxRunResult | None:
        with self._lock:
            return self.runs.get(run_id)

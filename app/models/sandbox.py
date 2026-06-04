from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, field_validator


class CombatMode(StrEnum):
    sandbox_code = "sandbox_code"
    interview_prd = "interview_prd"


class RunState(StrEnum):
    provisioning = "PROVISIONING"
    combat_active = "COMBAT_ACTIVE"
    evaluating = "EVALUATING"
    certified = "CERTIFIED"
    failed = "FAILED"


class PipelineEvent(BaseModel):
    state: RunState
    message: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = Field(default_factory=dict)


class RoleAbility(BaseModel):
    atom_id: int = Field(ge=1, le=1024)
    name: str
    dimension: str
    weight: float = Field(ge=0.0, le=1.0)


class RoleSchema(BaseModel):
    role_code: str
    role_name: str
    version: str = "role-schema-v1"
    version_status: Literal["draft", "locked"] = "locked"
    dimensions: list[str] = Field(min_length=1)
    abilities: list[RoleAbility] = Field(min_length=1)
    role_blueprint: dict[str, Any] = Field(default_factory=dict)


class SandboxRunRequest(BaseModel):
    candidate_name: str = Field(min_length=1, max_length=80)
    role_code: str = Field(default="ai_backend_l9", min_length=1, max_length=80)
    resume_text: str = Field(min_length=20, max_length=20000)
    selected_abilities: list[str] = Field(default_factory=list, max_length=24)
    job_description: str = Field(
        default="L9 AI backend architect with high-concurrency system design ownership.",
        min_length=10,
        max_length=5000,
    )
    mode: CombatMode = CombatMode.sandbox_code


class AbilityEvidence(BaseModel):
    atom_id: int = Field(ge=1, le=1024)
    ability_name: str
    evidence: str
    confidence: float = Field(ge=0.0, le=1.0)


class CandidateDNA(BaseModel):
    candidate_name: str
    role_code: str
    seniority_signal: Literal["junior", "mid", "senior", "staff_plus"]
    dominant_language: str | None = None
    target_atom_ids: list[int] = Field(default_factory=list)
    evidence: list[AbilityEvidence] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)


class QuestionAbilityWeight(BaseModel):
    atom_id: int = Field(ge=1, le=1024)
    ability_name: str
    weight: float = Field(ge=0.0, le=1.0)


class BattlefieldOutput(BaseModel):
    scenario_id: str = Field(default_factory=lambda: f"bf_{uuid4().hex[:10]}")
    title: str
    mode: CombatMode
    private_blueprint: dict[str, Any]
    tasks: list[str] = Field(min_length=1)
    ability_weights: list[QuestionAbilityWeight] = Field(min_length=1)
    timebox_minutes: int = Field(default=45, ge=5, le=180)

    @field_validator("ability_weights")
    @classmethod
    def weights_should_be_meaningful(
        cls, value: list[QuestionAbilityWeight]
    ) -> list[QuestionAbilityWeight]:
        total = sum(item.weight for item in value)
        if total <= 0:
            raise ValueError("ability weight total must be positive")
        return value


class XragFollowUp(BaseModel):
    trigger: str
    injection: str
    question: str
    target_atom_ids: list[int] = Field(default_factory=list)
    severity: Literal["medium", "high", "critical"] = "high"


class XragOutput(BaseModel):
    websocket_policy: dict[str, Any]
    followups: list[XragFollowUp] = Field(default_factory=list)
    circuit_breakers: list[str] = Field(default_factory=list)


class VectorUpdate(BaseModel):
    atom_id: int = Field(ge=1, le=1024)
    score: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=1, max_length=300)


class RadarAxis(BaseModel):
    axis: str
    score: float = Field(ge=0.0, le=1.0)
    weight: float = Field(ge=0.0, le=1.0)


class OracleJudgeOutput(BaseModel):
    vector_updates: list[VectorUpdate] = Field(default_factory=list)
    capability_vector_1024: list[float] = Field(default_factory=list)
    verified_skills: list[str] = Field(default_factory=list)
    profile_data: dict[str, Any] = Field(default_factory=dict)
    reranker_payload: str = Field(min_length=1, max_length=700)
    radar: list[RadarAxis] = Field(default_factory=list)
    combat_confidence: float = Field(ge=0.0, le=1.0)
    anti_fraud_signature: str

    @field_validator("capability_vector_1024")
    @classmethod
    def vector_must_be_1024_or_empty(cls, value: list[float]) -> list[float]:
        if value and len(value) != 1024:
            raise ValueError("capability_vector_1024 must contain exactly 1024 values")
        for score in value:
            if score < 0.0 or score > 1.0:
                raise ValueError("capability_vector_1024 values must be in [0.0, 1.0]")
        return value


class AgentTrace(BaseModel):
    agent_name: str
    latency_ms: int
    mock_mode: bool
    warnings: list[str] = Field(default_factory=list)


class SandboxRunResult(BaseModel):
    run_id: UUID = Field(default_factory=uuid4)
    state: RunState
    request: SandboxRunRequest
    role_schema: RoleSchema
    candidate_dna: CandidateDNA | None = None
    battlefield: BattlefieldOutput | None = None
    xrag: XragOutput | None = None
    judge: OracleJudgeOutput | None = None
    events: list[PipelineEvent] = Field(default_factory=list)
    traces: list[AgentTrace] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

"""
Guixin L9 Agent Harness - Python-style pseudocode.

This file is intentionally written as executable-looking pseudocode. It focuses
on the orchestration contract, state transitions, exception fuses, and
validation boundaries for the four L9 agents:

1. Ingestion Agent
2. Battlefield Agent
3. X-RAG Agent
4. Oracle Judge Agent
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from time import monotonic
from typing import Any, Callable
from uuid import UUID, uuid4


class State(StrEnum):
    INIT = "INIT"
    PROVISIONING = "PROVISIONING"
    DNA_READY = "DNA_READY"
    COMBAT_ACTIVE = "COMBAT_ACTIVE"
    XRAG_ARMED = "XRAG_ARMED"
    EVALUATING = "EVALUATING"
    CERTIFIED = "CERTIFIED"
    FAILED = "FAILED"
    FALLBACK_CERTIFIED = "FALLBACK_CERTIFIED"


class FuseReason(StrEnum):
    LLM_TIMEOUT = "LLM_TIMEOUT"
    SCHEMA_VIOLATION = "SCHEMA_VIOLATION"
    ATOM_SCOPE_VIOLATION = "ATOM_SCOPE_VIOLATION"
    TOKEN_STORM = "TOKEN_STORM"
    REPEATED_DIFF_NOISE = "REPEATED_DIFF_NOISE"
    LOW_EVIDENCE = "LOW_EVIDENCE"
    STORAGE_FAILURE = "STORAGE_FAILURE"


@dataclass
class Budget:
    total_deadline_ms: int = 180_000
    per_agent_timeout_ms: int = 20_000
    max_agent_retries: int = 2
    max_total_llm_calls: int = 8
    max_xrag_followups: int = 4
    max_schema_repair_attempts: int = 1


@dataclass
class HarnessContext:
    run_id: UUID = field(default_factory=uuid4)
    state: State = State.INIT
    candidate_id: UUID | None = None
    assessment_id: UUID | None = None
    role_schema: dict[str, Any] = field(default_factory=dict)
    request: dict[str, Any] = field(default_factory=dict)
    candidate_dna: dict[str, Any] | None = None
    battlefield: dict[str, Any] | None = None
    xrag: dict[str, Any] | None = None
    judge: dict[str, Any] | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    fuses: list[dict[str, Any]] = field(default_factory=list)
    llm_calls: int = 0
    started_at: float = field(default_factory=monotonic)

    def transition(self, next_state: State, message: str, **metadata: Any) -> None:
        self.state = next_state
        self.events.append(
            {
                "state": next_state,
                "message": message,
                "metadata": metadata,
            }
        )

    def trip_fuse(self, reason: FuseReason, recoverable: bool, **metadata: Any) -> None:
        self.fuses.append(
            {
                "reason": reason,
                "recoverable": recoverable,
                "state": self.state,
                "metadata": metadata,
            }
        )


class AgentHarness:
    def __init__(
        self,
        llm_json_call: Callable[..., dict[str, Any]],
        schema_validate: Callable[[str, dict[str, Any]], dict[str, Any]],
        repository: Any,
        budget: Budget,
    ):
        self.llm_json_call = llm_json_call
        self.schema_validate = schema_validate
        self.repository = repository
        self.budget = budget

    async def run_agent(
        self,
        ctx: HarnessContext,
        *,
        agent_name: str,
        system_prompt: str,
        input_payload: dict[str, Any],
        output_schema_name: str,
        invariant_check: Callable[[dict[str, Any], HarnessContext], None],
        fallback_factory: Callable[[HarnessContext], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Shared controlled LLM execution envelope.

        The LLM is never trusted directly. Every output must pass:
        1. JSON parse
        2. Pydantic/JSON Schema validation
        3. Agent-specific invariant checks
        4. Optional schema repair once
        """
        last_error: Exception | None = None

        for attempt in range(self.budget.max_agent_retries + 1):
            if self._deadline_exceeded(ctx):
                ctx.trip_fuse(FuseReason.LLM_TIMEOUT, recoverable=fallback_factory is not None)
                break
            if ctx.llm_calls >= self.budget.max_total_llm_calls:
                ctx.trip_fuse(FuseReason.TOKEN_STORM, recoverable=fallback_factory is not None)
                break

            try:
                ctx.llm_calls += 1
                raw = await self.llm_json_call(
                    system_prompt=system_prompt,
                    input_payload=input_payload,
                    required_schema=output_schema_name,
                    timeout_ms=self.budget.per_agent_timeout_ms,
                )
                output = self.schema_validate(output_schema_name, raw)
                invariant_check(output, ctx)
                ctx.events.append(
                    {
                        "agent": agent_name,
                        "event": "agent_output_validated",
                        "attempt": attempt,
                    }
                )
                return output
            except TimeoutError as exc:
                last_error = exc
                ctx.trip_fuse(FuseReason.LLM_TIMEOUT, recoverable=True, agent=agent_name, attempt=attempt)
            except ValueError as exc:
                last_error = exc
                ctx.trip_fuse(
                    FuseReason.SCHEMA_VIOLATION,
                    recoverable=attempt < self.budget.max_schema_repair_attempts,
                    agent=agent_name,
                    attempt=attempt,
                    error=str(exc),
                )
            except AtomScopeError as exc:
                last_error = exc
                ctx.trip_fuse(
                    FuseReason.ATOM_SCOPE_VIOLATION,
                    recoverable=False,
                    agent=agent_name,
                    error=str(exc),
                )
                break

        if fallback_factory is not None:
            fallback = fallback_factory(ctx)
            validated_fallback = self.schema_validate(output_schema_name, fallback)
            invariant_check(validated_fallback, ctx)
            ctx.events.append({"agent": agent_name, "event": "fallback_output_used"})
            return validated_fallback

        raise RuntimeError(f"{agent_name} failed without fallback") from last_error

    async def run_l9_assessment(self, request: dict[str, Any]) -> HarnessContext:
        ctx = HarnessContext(request=request)
        await self.repository.acquire_idempotency_lock(request["assessment_id"])

        try:
            ctx.transition(State.PROVISIONING, "load role schema and seed run envelope")
            ctx.role_schema = await self.repository.load_role_schema(request["role_code"])
            self._assert_role_schema_locked(ctx.role_schema)

            ctx.candidate_dna = await self.run_agent(
                ctx,
                agent_name="ingestion",
                system_prompt="INGESTION_SYSTEM_PROMPT",
                input_payload={
                    "resume_text": request["resume_text"],
                    "selected_abilities": request["selected_abilities"],
                    "role_schema": ctx.role_schema,
                },
                output_schema_name="CandidateDNA",
                invariant_check=self._check_candidate_dna,
                fallback_factory=self._fallback_candidate_dna,
            )
            ctx.transition(
                State.DNA_READY,
                "candidate dna accepted",
                target_atom_ids=ctx.candidate_dna["target_atom_ids"],
            )

            ctx.battlefield = await self.run_agent(
                ctx,
                agent_name="battlefield",
                system_prompt="BATTLEFIELD_SYSTEM_PROMPT",
                input_payload={
                    "candidate_dna": ctx.candidate_dna,
                    "role_schema": ctx.role_schema,
                    "job_description": request["job_description"],
                    "mode": request["mode"],
                },
                output_schema_name="BattlefieldOutput",
                invariant_check=self._check_battlefield,
                fallback_factory=self._fallback_battlefield,
            )
            await self.repository.persist_question_instances(ctx.run_id, ctx.battlefield)
            ctx.transition(State.COMBAT_ACTIVE, "private battlefield provisioned")

            xrag_event_stream = self._build_xrag_event_stream(
                debounce_ms=3_000,
                checkpoint_window_seconds=300,
                max_events_per_window=1,
            )
            ctx.xrag = await self.run_agent(
                ctx,
                agent_name="xrag",
                system_prompt="XRAG_SYSTEM_PROMPT",
                input_payload={
                    "battlefield": ctx.battlefield,
                    "event_stream_policy": xrag_event_stream,
                },
                output_schema_name="XragOutput",
                invariant_check=self._check_xrag,
                fallback_factory=self._fallback_xrag,
            )
            ctx.transition(State.XRAG_ARMED, "xrag policy armed with debounce and checkpoint gates")

            battle_log = await self.repository.collect_battle_log(
                run_id=ctx.run_id,
                max_bytes=512_000,
                redact_secrets=True,
            )
            ctx.transition(State.EVALUATING, "battle log frozen and judge started")
            ctx.judge = await self.run_agent(
                ctx,
                agent_name="oracle_judge",
                system_prompt="ORACLE_JUDGE_SYSTEM_PROMPT",
                input_payload={
                    "run_id": str(ctx.run_id),
                    "role_schema": ctx.role_schema,
                    "battlefield": ctx.battlefield,
                    "xrag": ctx.xrag,
                    "battle_log": battle_log,
                },
                output_schema_name="OracleJudgeOutput",
                invariant_check=self._check_judge,
                fallback_factory=self._fallback_low_confidence_judge,
            )

            await self._atomic_certification_commit(ctx)
            ctx.transition(State.CERTIFIED, "judge output committed to ability ledger and report store")
            return ctx
        except Exception as exc:
            ctx.transition(State.FAILED, "assessment failed and will not publish vector", error=str(exc))
            await self.repository.persist_failure(ctx.run_id, ctx.events, ctx.fuses)
            raise
        finally:
            await self.repository.release_idempotency_lock(request["assessment_id"])

    def _check_candidate_dna(self, output: dict[str, Any], ctx: HarnessContext) -> None:
        allowed = {ability["atom_id"] for ability in ctx.role_schema["abilities"]}
        if not set(output["target_atom_ids"]).issubset(allowed):
            raise AtomScopeError("Candidate_DNA contains atom_id outside role_schema")

    def _check_battlefield(self, output: dict[str, Any], ctx: HarnessContext) -> None:
        allowed = set(ctx.candidate_dna["target_atom_ids"])
        emitted = {item["atom_id"] for item in output["ability_weights"]}
        if not emitted.issubset(allowed):
            raise AtomScopeError("Battlefield uses atom_id outside Candidate_DNA")
        if not output["tasks"]:
            raise ValueError("Battlefield must include executable tasks")

    def _check_xrag(self, output: dict[str, Any], ctx: HarnessContext) -> None:
        allowed = {item["atom_id"] for item in ctx.battlefield["ability_weights"]}
        for followup in output["followups"]:
            if not set(followup["target_atom_ids"]).issubset(allowed):
                raise AtomScopeError("X-RAG follow-up targets unbound atom_id")
        if output["websocket_policy"]["max_followups_per_checkpoint"] > 1:
            raise ValueError("X-RAG policy can create token storm")

    def _check_judge(self, output: dict[str, Any], ctx: HarnessContext) -> None:
        allowed = {item["atom_id"] for item in ctx.battlefield["ability_weights"]}
        scored = {item["atom_id"] for item in output["vector_updates"]}
        if not scored.issubset(allowed):
            raise AtomScopeError("Judge scored atom_id outside battlefield")
        if output["combat_confidence"] < 0.25:
            ctx.trip_fuse(FuseReason.LOW_EVIDENCE, recoverable=True)

    async def _atomic_certification_commit(self, ctx: HarnessContext) -> None:
        """
        One transaction boundary:
        - insert question ability scores
        - insert assessment aggregates
        - deactivate old contribution version if this assessment is a redo
        - insert active contribution version
        - recompute candidate ability snapshots
        - publish 32/128/1024 candidate vectors
        - write cert report snapshot

        If any write fails, no capability_vector is published.
        """
        async with self.repository.transaction() as tx:
            await tx.write_question_scores(ctx.run_id, ctx.judge["vector_updates"])
            await tx.write_assessment_aggregates(ctx.run_id)
            await tx.replace_candidate_contributions(ctx.run_id)
            await tx.recompute_candidate_snapshots(ctx.candidate_id)
            await tx.publish_candidate_vectors(ctx.candidate_id)
            await tx.write_certification_report(ctx.run_id)

    def _deadline_exceeded(self, ctx: HarnessContext) -> bool:
        elapsed_ms = int((monotonic() - ctx.started_at) * 1000)
        return elapsed_ms > self.budget.total_deadline_ms

    def _assert_role_schema_locked(self, role_schema: dict[str, Any]) -> None:
        if role_schema.get("version_status") != "locked":
            raise ValueError("role_schema must be locked before L9 assessment")

    def _build_xrag_event_stream(
        self,
        *,
        debounce_ms: int,
        checkpoint_window_seconds: int,
        max_events_per_window: int,
    ) -> dict[str, Any]:
        return {
            "sources": ["test_failure_log", "runtime_metric", "idle_timeout", "checkpoint_diff"],
            "debounce_ms": debounce_ms,
            "checkpoint_window_seconds": checkpoint_window_seconds,
            "max_events_per_window": max_events_per_window,
            "drop_repeated_hashes": True,
            "never_call_llm_on_raw_diff": True,
        }

    def _fallback_candidate_dna(self, ctx: HarnessContext) -> dict[str, Any]:
        return {
            "candidate_name": ctx.request["candidate_name"],
            "role_code": ctx.request["role_code"],
            "seniority_signal": "mid",
            "dominant_language": None,
            "target_atom_ids": [ability["atom_id"] for ability in ctx.role_schema["abilities"][:6]],
            "evidence": [],
            "risk_flags": ["LLM ingestion fallback used; resume evidence not trusted for certification"],
        }

    def _fallback_battlefield(self, ctx: HarnessContext) -> dict[str, Any]:
        return self.repository.load_static_fallback_blueprint(ctx.request["role_code"])

    def _fallback_xrag(self, ctx: HarnessContext) -> dict[str, Any]:
        return {
            "websocket_policy": {
                "debounce_ms": 5000,
                "checkpoint_window_minutes": 5,
                "trigger_sources": ["test_failure_log", "idle_timeout"],
                "max_followups_per_checkpoint": 1,
            },
            "followups": [],
            "circuit_breakers": [
                "disable_llm_followups_after_timeout",
                "dedupe_diff_by_content_hash",
                "freeze_xrag_after_four_followups",
            ],
        }

    def _fallback_low_confidence_judge(self, ctx: HarnessContext) -> dict[str, Any]:
        return {
            "vector_updates": [
                {
                    "atom_id": item["atom_id"],
                    "score": 0.0,
                    "rationale": "No valid battle evidence; certification not trusted.",
                }
                for item in ctx.battlefield["ability_weights"]
            ],
            "verified_skills": [],
            "reranker_payload": "本次沙箱证据不足，不进入高置信推荐池。",
            "radar": [
                {"axis": item["ability_name"], "score": 0.0, "weight": item["weight"]}
                for item in ctx.battlefield["ability_weights"]
            ],
            "combat_confidence": 0.0,
            "anti_fraud_signature": f"{ctx.run_id}:fallback:low_confidence",
        }


class AtomScopeError(ValueError):
    pass


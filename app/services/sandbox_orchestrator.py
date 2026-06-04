from __future__ import annotations

from datetime import datetime, timezone

from app.agents.l9_agents import BattlefieldAgent, IngestionAgent, OracleJudgeAgent, XragAgent
from app.models.sandbox import (
    PipelineEvent,
    RunState,
    SandboxRunRequest,
    SandboxRunResult,
)
from app.services.llm_client import LLMClient
from app.services.mock_supabase import MockSupabaseRepository


class SandboxOrchestrator:
    def __init__(self, repository: MockSupabaseRepository, llm: LLMClient):
        self.repository = repository
        self.ingestion = IngestionAgent(llm)
        self.battlefield = BattlefieldAgent(llm)
        self.xrag = XragAgent(llm)
        self.oracle = OracleJudgeAgent(llm)

    async def run_full_sandbox(self, request: SandboxRunRequest) -> SandboxRunResult:
        role_schema = await self.repository.get_role_schema(request.role_code)
        result = SandboxRunResult(
            state=RunState.provisioning,
            request=request,
            role_schema=role_schema,
            events=[
                PipelineEvent(
                    state=RunState.provisioning,
                    message="Loaded role schema and started Candidate DNA extraction.",
                )
            ],
        )

        try:
            ingestion = await self.ingestion.run(
                {"request": request.model_dump(), "role_schema": role_schema.model_dump()}
            )
            result.candidate_dna = ingestion.output
            result.traces.append(ingestion.trace)
            result.events.append(
                PipelineEvent(
                    state=RunState.provisioning,
                    message="Candidate DNA extracted and validated.",
                    metadata={"target_atom_count": len(ingestion.output.target_atom_ids)},
                )
            )

            battlefield = await self.battlefield.run(
                {
                    "request": request.model_dump(),
                    "role_schema": role_schema.model_dump(),
                    "candidate_dna": ingestion.output.model_dump(),
                }
            )
            result.battlefield = battlefield.output
            result.traces.append(battlefield.trace)
            result.state = RunState.combat_active
            result.events.append(
                PipelineEvent(
                    state=RunState.combat_active,
                    message="Private battlefield scenario generated.",
                    metadata={"scenario_id": battlefield.output.scenario_id},
                )
            )

            xrag = await self.xrag.run(
                {
                    "request": request.model_dump(),
                    "candidate_dna": ingestion.output.model_dump(),
                    "battlefield": battlefield.output.model_dump(),
                }
            )
            result.xrag = xrag.output
            result.traces.append(xrag.trace)
            result.events.append(
                PipelineEvent(
                    state=RunState.combat_active,
                    message="X-RAG follow-up policy and injections prepared.",
                    metadata={"followup_count": len(xrag.output.followups)},
                )
            )

            result.state = RunState.evaluating
            result.events.append(
                PipelineEvent(
                    state=RunState.evaluating,
                    message="Oracle Judge started controlled scoring.",
                )
            )
            oracle = await self.oracle.run(
                {
                    "run_id": str(result.run_id),
                    "request": request.model_dump(),
                    "role_schema": role_schema.model_dump(),
                    "candidate_dna": ingestion.output.model_dump(),
                    "battlefield": battlefield.output.model_dump(),
                    "xrag": xrag.output.model_dump(),
                }
            )
            result.judge = oracle.output
            result.traces.append(oracle.trace)
            result.state = RunState.certified
            result.events.append(
                PipelineEvent(
                    state=RunState.certified,
                    message="Oracle output validated and sandbox run certified.",
                    metadata={"signature": oracle.output.anti_fraud_signature},
                )
            )
        except Exception as exc:
            result.state = RunState.failed
            result.events.append(
                PipelineEvent(
                    state=RunState.failed,
                    message="Sandbox run failed and should use fallback blueprint.",
                    metadata={"error": str(exc)},
                )
            )
            raise
        finally:
            result.updated_at = datetime.now(timezone.utc)
            await self.repository.save_run(result)

        return result


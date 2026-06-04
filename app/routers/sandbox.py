from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.dependencies import get_repository, get_sandbox_orchestrator
from app.models.sandbox import SandboxRunRequest, SandboxRunResult
from app.services.mock_supabase import MockSupabaseRepository
from app.services.sandbox_orchestrator import SandboxOrchestrator

router = APIRouter(prefix="/sandbox", tags=["sandbox"])


@router.post("/runs", response_model=SandboxRunResult, status_code=status.HTTP_201_CREATED)
async def create_sandbox_run(
    request: SandboxRunRequest,
    orchestrator: SandboxOrchestrator = Depends(get_sandbox_orchestrator),
) -> SandboxRunResult:
    return await orchestrator.run_full_sandbox(request)


@router.get("/runs/{run_id}", response_model=SandboxRunResult)
async def get_sandbox_run(
    run_id: UUID,
    repository: MockSupabaseRepository = Depends(get_repository),
) -> SandboxRunResult:
    run = await repository.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="sandbox run not found")
    return run


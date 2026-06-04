from fastapi import APIRouter, Depends

from app.dependencies import get_search_pipeline
from app.models.search import SearchPipelineRequest, SearchPipelineResult
from app.services.search_pipeline import SearchPipeline

router = APIRouter(prefix="/search", tags=["search"])


@router.post("/pipeline", response_model=SearchPipelineResult)
async def run_search_pipeline(
    request: SearchPipelineRequest,
    pipeline: SearchPipeline = Depends(get_search_pipeline),
) -> SearchPipelineResult:
    return await pipeline.run(request)


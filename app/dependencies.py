from functools import lru_cache

from app.core.config import get_settings
from app.services.llm_client import LLMClient
from app.services.mock_supabase import MockSupabaseRepository
from app.services.sandbox_orchestrator import SandboxOrchestrator
from app.services.search_pipeline import SearchPipeline


@lru_cache(maxsize=1)
def get_repository() -> MockSupabaseRepository:
    return MockSupabaseRepository()


@lru_cache(maxsize=1)
def get_llm_client() -> LLMClient:
    return LLMClient(get_settings())


def get_sandbox_orchestrator() -> SandboxOrchestrator:
    return SandboxOrchestrator(get_repository(), get_llm_client())


@lru_cache(maxsize=1)
def get_search_pipeline() -> SearchPipeline:
    return SearchPipeline()


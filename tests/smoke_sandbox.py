import asyncio
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ["LLM_MOCK_MODE"] = "true"

from app.core.config import get_settings
from app.models.search import SearchPipelineRequest
from app.models.sandbox import SandboxRunRequest
from app.services.llm_client import LLMClient
from app.services.mock_supabase import MockSupabaseRepository
from app.services.sandbox_orchestrator import SandboxOrchestrator
from app.services.search_pipeline import SearchPipeline


async def main() -> None:
    orchestrator = SandboxOrchestrator(MockSupabaseRepository(), LLMClient(get_settings()))
    sandbox_result = await orchestrator.run_full_sandbox(
        SandboxRunRequest(
            candidate_name="张三",
            resume_text="8年后端架构经验，主导 Golang 高并发 RPC 服务、Redis 分布式锁、故障降级和可观测性建设。",
            selected_abilities=["Golang", "Redis", "高并发", "分布式锁"],
        )
    )
    print("sandbox_state=", sandbox_result.state)
    print("signature=", sandbox_result.judge.anti_fraud_signature if sandbox_result.judge else None)

    search_result = await SearchPipeline().run(SearchPipelineRequest(top_k=3))
    print("search_tags=", search_result.extracted_tags)
    print("search_final_top=", [item.candidate_id for item in search_result.final_top])


if __name__ == "__main__":
    asyncio.run(main())

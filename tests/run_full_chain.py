import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def load_local_env() -> None:
    for filename in [".env", ".env.example"]:
        path = PROJECT_ROOT / filename
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, value = stripped.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)


load_local_env()
os.environ["LLM_MOCK_MODE"] = "false"
if os.environ.get("DEEPSEEK_MODEL") == "deepseek-flash":
    os.environ["DEEPSEEK_MODEL"] = "deepseek-v4-flash"

from app.core.config import get_settings
from app.models.search import SearchPipelineRequest
from app.models.sandbox import SandboxRunRequest
from app.services.llm_client import LLMClient
from app.services.mock_supabase import MockSupabaseRepository
from app.services.sandbox_orchestrator import SandboxOrchestrator
from app.services.search_pipeline import SearchPipeline


def compact_result(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "run_id": data["run_id"],
        "state": data["state"],
        "role_schema": data.get("role_schema"),
        "candidate_dna": data.get("candidate_dna"),
        "battlefield": data.get("battlefield"),
        "xrag": data.get("xrag"),
        "judge": data.get("judge"),
        "events": data.get("events"),
        "traces": data.get("traces"),
    }


async def main() -> None:
    settings = get_settings()
    print(
        {
            "mock_mode": settings.llm_mock_mode,
            "has_key": bool(settings.deepseek_api_key),
            "base_url": settings.deepseek_base_url,
            "model": settings.deepseek_model,
        }
    )
    if not settings.deepseek_api_key:
        raise RuntimeError("DEEPSEEK_API_KEY is missing. Put it in .env or .env.example.")

    orchestrator = SandboxOrchestrator(MockSupabaseRepository(), LLMClient(settings))
    sandbox_result = await orchestrator.run_full_sandbox(
        SandboxRunRequest(
            candidate_name="张三",
            role_code="ai_backend_l9",
            resume_text=(
                "8年后端架构经验，主导 Golang 高并发 RPC 服务、Redis 分布式锁、"
                "故障降级、链路追踪和大模型网关建设。曾负责千万级请求流量治理，"
                "处理过 Redis 主从切换导致的锁续约异常。"
            ),
            selected_abilities=["Golang", "Redis", "高并发", "分布式锁", "故障降级"],
            job_description="需要能设计高并发 AI 后端和处理 Redis 分布式死锁的 L9 架构师",
            mode="sandbox_code",
        )
    )

    search_result = await SearchPipeline().run(
        SearchPipelineRequest(
            query_text="需要一个能在高并发下处理 Redis 分布式死锁的后端，不限语言",
            top_k=3,
        )
    )

    output = {
        "sandbox": compact_result(sandbox_result.model_dump(mode="json")),
        "search": search_result.model_dump(mode="json"),
    }
    output_path = PROJECT_ROOT / "full_chain_result.json"
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")

    print("sandbox_state=", sandbox_result.state)
    print("agent_traces=", [trace.model_dump() for trace in sandbox_result.traces])
    print("signature=", sandbox_result.judge.anti_fraud_signature if sandbox_result.judge else None)
    print("search_final_top=", [item.model_dump() for item in search_result.final_top])
    print("result_path=", output_path)


if __name__ == "__main__":
    asyncio.run(main())

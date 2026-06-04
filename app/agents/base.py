from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from app.models.sandbox import AgentTrace
from app.services.llm_client import LLMClient

OutputT = TypeVar("OutputT", bound=BaseModel)


class AgentRun(BaseModel, Generic[OutputT]):
    output: OutputT
    trace: AgentTrace


class BaseAgent(ABC, Generic[OutputT]):
    agent_name: str
    system_prompt: str
    output_model: type[OutputT]

    def __init__(self, llm: LLMClient):
        self.llm = llm

    async def run(self, payload: dict[str, Any]) -> AgentRun[OutputT]:
        start = time.monotonic()
        warnings: list[str] = []

        if self.llm.mock_mode:
            raw_output = self.mock(payload)
            warnings.append("mock_llm_enabled")
        else:
            raw_output = await self.llm.chat_json(
                self.system_prompt,
                {
                    "input": payload,
                    "required_output_json_schema": self.output_model.model_json_schema(),
                    "contract": {
                        "return_json_only": True,
                        "no_markdown": True,
                        "validate_before_answering": True,
                    },
                },
            )

        output = self.output_model.model_validate(raw_output)
        latency_ms = int((time.monotonic() - start) * 1000)
        return AgentRun(
            output=output,
            trace=AgentTrace(
                agent_name=self.agent_name,
                latency_ms=latency_ms,
                mock_mode=self.llm.mock_mode,
                warnings=warnings,
            ),
        )

    @abstractmethod
    def mock(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

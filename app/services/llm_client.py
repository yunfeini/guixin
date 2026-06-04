from __future__ import annotations

import json
from typing import Any

from openai import AsyncOpenAI

from app.core.config import Settings


class LLMConfigurationError(RuntimeError):
    pass


class LLMClient:
    """OpenAI-compatible DeepSeek chat client.

    DeepSeek's API follows the OpenAI Chat Completions shape, so the official
    OpenAI Python client can be used by changing base_url and model.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self._client: AsyncOpenAI | None = None

    @property
    def mock_mode(self) -> bool:
        return self.settings.llm_mock_mode

    def _get_client(self) -> AsyncOpenAI:
        if not self.settings.deepseek_api_key:
            raise LLMConfigurationError(
                "DEEPSEEK_API_KEY is required when LLM_MOCK_MODE=false"
            )
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.settings.deepseek_api_key,
                base_url=self.settings.deepseek_base_url,
                timeout=self.settings.llm_timeout_seconds,
            )
        return self._client

    async def chat_json(self, system_prompt: str, payload: dict[str, Any]) -> dict[str, Any]:
        client = self._get_client()
        response = await client.chat.completions.create(
            model=self.settings.deepseek_model,
            temperature=self.settings.llm_temperature,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(payload, ensure_ascii=False),
                },
            ],
        )
        content = response.choices[0].message.content
        if not content:
            raise ValueError("LLM returned an empty response")
        return json.loads(content)


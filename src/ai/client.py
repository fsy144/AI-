from __future__ import annotations

import os
from dataclasses import dataclass

from src.config import AISettings

@dataclass(frozen=True)
class AIResponse:
    text: str
    available: bool
    reason: str


class AIClient:
    def __init__(self, settings: AISettings, api_key: str | None, model: str | None) -> None:
        self.settings = settings
        self.api_key = api_key
        self.model = model

    @classmethod
    def from_env(cls, settings: AISettings) -> "AIClient":
        return cls(
            settings=settings,
            api_key=os.getenv(settings.api_key_env),
            model=os.getenv(settings.model_env),
        )

    def generate(self, customer_text: str) -> AIResponse:
        if not self.settings.enabled:
            return AIResponse(text="", available=False, reason="AI 已关闭")
        if not self.api_key:
            return AIResponse(text="", available=False, reason="未配置 OPENAI_API_KEY")

        try:
            from openai import OpenAI
            import os

            # 兼容火山引擎方舟API：支持从环境变量读取base_url
            base_url = os.getenv("OPENAI_BASE_URL")
            client = OpenAI(
                api_key=self.api_key,
                base_url=base_url,
            )
            response = client.chat.completions.create(
                model=self.model or "gpt-4.1-mini",
                messages=[
                    {"role": "system", "content": self.settings.system_prompt},
                    {"role": "user", "content": f"客户消息：{customer_text}\n请给出一条可直接发送的客服回复。"},
                ],
                temperature=self.settings.temperature,
                max_tokens=self.settings.max_output_tokens,
            )
            text = response.choices[0].message.content.strip()
            return AIResponse(text=text, available=True, reason="AI 生成")
        except Exception as exc:
            return AIResponse(text="", available=False, reason=f"AI 调用失败：{exc}")

from __future__ import annotations

from dataclasses import dataclass

from src.ai.client import AIClient
from src.config import Settings
from src.knowledge.product_knowledge import ProductKnowledgeBase
from src.knowledge.rules import RuleBook
from src.logging_jsonl import JsonlLogger


@dataclass(frozen=True)
class ReplyResult:
    action: str
    reply_text: str
    reason: str
    source: str


class ReplyPipeline:
    def __init__(
        self,
        settings: Settings,
        rules: RuleBook,
        ai_client: AIClient,
        logger: JsonlLogger,
        product_knowledge: ProductKnowledgeBase | None = None,
    ) -> None:
        self.settings = settings
        self.rules = rules
        self.ai_client = ai_client
        self.logger = logger
        self.product_knowledge = product_knowledge or ProductKnowledgeBase(products={})
        self._current_product_id: str | None = None
        self._recent_customer_texts: list[str] = []

    def reply(self, platform: str, customer_text: str, product_id: str | None = None) -> ReplyResult:
        customer_text = _normalize_text(customer_text)
        effective_product_id = product_id or self._current_product_id
        self._remember(customer_text, effective_product_id)
        effective_product_id = self._current_product_id

        sensitive = self.rules.find_sensitive(customer_text)
        if sensitive:
            result = ReplyResult(
                action="handoff",
                reply_text="",
                reason=f"{sensitive.name}：命中关键词“{sensitive.keyword}”，{sensitive.reason}",
                source="sensitive_rule",
            )
            self._log(platform, customer_text, result)
            return result

        product_name = self.rules.product_name(effective_product_id)
        knowledge_answer = self.product_knowledge.answer(
            product_id=effective_product_id,
            product_name=product_name,
            customer_text=customer_text,
            recent_messages=self._recent_customer_texts,
        )
        if knowledge_answer:
            result = ReplyResult(
                action="reply",
                reply_text=knowledge_answer.reply,
                reason=f"命中产品知识库：{product_name} / {knowledge_answer.intent} / {knowledge_answer.field_path}",
                source="product_knowledge",
            )
            self._log(platform, customer_text, result)
            return result

        rule_match = self.rules.find_reply(customer_text, product_id=effective_product_id)
        if rule_match:
            result = ReplyResult(
                action="reply",
                reply_text=rule_match.reply,
                reason=(
                    f"命中产品：{rule_match.product_name} / " if rule_match.product_name else ""
                ) + f"命中规则：{rule_match.name} / 关键词：{rule_match.keyword}",
                source="rule",
            )
            self._log(platform, customer_text, result)
            return result

        recent_messages = "\n".join(f"- {text}" for text in self._recent_customer_texts[-5:])
        ai_input = (
            f"当前咨询产品：{product_name}\n最近客户消息：\n{recent_messages}\n本次客户消息：{customer_text}"
            if product_name
            else customer_text
        )
        ai_response = self.ai_client.generate(ai_input)
        if ai_response.available and ai_response.text:
            result = ReplyResult(
                action="reply",
                reply_text=ai_response.text,
                reason=ai_response.reason,
                source="ai",
            )
            self._log(platform, customer_text, result)
            return result

        result = ReplyResult(
            action="handoff",
            reply_text="",
            reason=f"规则未命中，{ai_response.reason}，建议人工处理",
            source="fallback",
        )
        self._log(platform, customer_text, result)
        return result

    def reset_conversation(self) -> None:
        self._current_product_id = None
        self._recent_customer_texts = []

    def _remember(self, customer_text: str, product_id: str | None) -> None:
        if product_id:
            self._current_product_id = product_id
        if customer_text and (not self._recent_customer_texts or self._recent_customer_texts[-1] != customer_text):
            self._recent_customer_texts.append(customer_text)
            self._recent_customer_texts = self._recent_customer_texts[-8:]

    def _log(self, platform: str, customer_text: str, result: ReplyResult) -> None:
        self.logger.write(
            "reply_decision",
            {
                "platform": platform,
                "customer_text": customer_text,
                "recent_customer_texts": self._recent_customer_texts[-5:],
                "current_product_id": self._current_product_id,
                "result": result,
            },
        )


def _normalize_text(text: str) -> str:
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())

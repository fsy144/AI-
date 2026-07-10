from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class ProductKnowledgeAnswer:
    intent: str
    reply: str
    field_path: str


@dataclass(frozen=True)
class ProductKnowledgeBase:
    products: dict[str, dict[str, Any]]

    @classmethod
    def from_yaml(cls, path: Path) -> "ProductKnowledgeBase":
        if not path.exists():
            return cls(products={})
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls(products=data.get("products", {}))

    def answer(
        self,
        product_id: str | None,
        product_name: str,
        customer_text: str,
        recent_messages: list[str] | None = None,
    ) -> ProductKnowledgeAnswer | None:
        if not product_id:
            return None

        product = self.products.get(product_id, {})
        if not product:
            return None

        intent = _detect_intent(customer_text, recent_messages or [])
        if not intent:
            return None

        value = _read_field(product, intent.field_path)
        if not value:
            return None

        name = product.get("name") or product_name or "这款产品"
        reply = intent.template.format(product_name=name, value=value)
        return ProductKnowledgeAnswer(intent=intent.name, reply=reply, field_path=intent.field_path)

    def context_summary(self, product_id: str | None, product_name: str = "") -> str:
        """Return a compact non-empty product knowledge summary for AI fallback."""
        if not product_id:
            return ""
        product = self.products.get(product_id, {})
        if not product:
            return ""

        name = product.get("name") or product_name
        lines = [f"产品名称：{name}"] if name else []
        fields = (
            ("规格/粒数", "specs.count"),
            ("含量/成分", "specs.content"),
            ("型号/款式", "specs.model"),
            ("食用方法", "usage.general"),
            ("适合人群", "suitable"),
            ("赠品活动", "gifts.default"),
            ("保质期/效期", "shelf_life.default"),
        )
        for label, field_path in fields:
            value = _read_field(product, field_path)
            if value:
                lines.append(f"{label}：{value}")
        return "\n".join(lines)


@dataclass(frozen=True)
class ProductIntent:
    name: str
    field_path: str
    keywords: tuple[str, ...]
    template: str


INTENTS = (
    ProductIntent(
        name="规格粒数",
        field_path="specs.count",
        keywords=("多少粒", "几粒", "一盒多少", "一瓶多少", "规格", "粒数", "多少颗", "几颗"),
        template="亲亲，{product_name}的规格是{value}哦~",
    ),
    ProductIntent(
        name="含量成分",
        field_path="specs.content",
        keywords=("含量", "成分", "一粒多少", "每粒", "浓度", "剂量"),
        template="亲亲，{product_name}的含量/成分信息是：{value}",
    ),
    ProductIntent(
        name="型号款式",
        field_path="specs.model",
        keywords=("型号", "款式", "哪款", "什么款", "版本", "类型"),
        template="亲亲，{product_name}的型号/款式是：{value}",
    ),
    ProductIntent(
        name="食用方法",
        field_path="usage.general",
        keywords=(
            "怎么吃",
            "咋吃",
            "怎么服用",
            "如何吃",
            "如何服用",
            "吃法",
            "服用",
            "用法",
            "一天几粒",
            "每天几粒",
            "能吃多久",
            "吃2粒的话需要分开吃吗",
            "忘么吃",
            "吃"
        ),
        template="亲亲，{product_name}的食用方法建议：{value}",
    ),
    ProductIntent(
        name="适合人群",
        field_path="suitable",
        keywords=("适合", "适用", "什么人", "多大", "年龄", "儿童能吃", "成人能吃"),
        template="亲亲，{product_name}的适合人群是：{value}",
    ),
    ProductIntent(
        name="赠品活动",
        field_path="gifts.default",
        keywords=("赠品", "送什么", "有送", "活动", "礼品"),
        template="亲亲，{product_name}的赠品/活动情况是：{value}",
    ),
    ProductIntent(
        name="保质期",
        field_path="shelf_life.default",
        keywords=("保质期", "有效期", "日期", "临期", "生产日期"),
        template="亲亲，{product_name}的效期情况是：{value}",
    ),
)


def _detect_intent(customer_text: str, recent_messages: list[str]) -> ProductIntent | None:
    compact = _compact_text(customer_text)
    inferred = _infer_loose_product_intent(compact)
    if inferred:
        return inferred

    for intent in INTENTS:
        if any(_compact_text(keyword) in compact for keyword in intent.keywords):
            return intent

    if not _looks_like_context_reference(customer_text):
        return None

    compact_with_context = _compact_text("\n".join([*recent_messages[-3:], customer_text]))
    inferred = _infer_loose_product_intent(compact_with_context)
    if inferred:
        return inferred

    for intent in INTENTS:
        if any(_compact_text(keyword) in compact_with_context for keyword in intent.keywords):
            return intent
    return None


def _read_field(data: dict[str, Any], field_path: str) -> str:
    current: Any = data
    for part in field_path.split("."):
        if not isinstance(current, dict):
            return ""
        current = current.get(part)
    if current is None:
        return ""
    if isinstance(current, list):
        return "；".join(str(item).strip() for item in current if str(item).strip())
    return str(current).strip()


def _compact_text(text: str) -> str:
    compact = "".join(str(text).lower().split())
    replacements = {
        "怪么吃": "怎么吃",
        "怿么吃": "怎么吃",
        "怎幺吃": "怎么吃",
        "怎麽吃": "怎么吃",
        "怎末吃": "怎么吃",
        "怎摸吃": "怎么吃",
        "咋么吃": "怎么吃",
        "咋吃": "怎么吃",
        "肿么吃": "怎么吃",
    }
    for wrong, right in replacements.items():
        compact = compact.replace(wrong, right)
    return compact


def _infer_loose_product_intent(compact_text: str) -> ProductIntent | None:
    """Handle short product-context questions and common OCR mistakes."""
    if not compact_text:
        return None

    usage_words = ("吃", "服", "用法", "食用")
    usage_question_words = ("怎么", "如何", "咋", "每天", "一天", "多久", "几粒", "几颗")
    if any(word in compact_text for word in usage_words) and any(word in compact_text for word in usage_question_words):
        return _intent_by_name("食用方法")

    count_words = ("多少粒", "几粒", "多少颗", "几颗", "一盒", "一瓶")
    if any(word in compact_text for word in count_words):
        return _intent_by_name("规格粒数")

    content_words = ("含量", "成分", "每粒", "浓度", "剂量")
    if any(word in compact_text for word in content_words):
        return _intent_by_name("含量成分")

    model_words = ("型号", "款式", "哪款", "什么款", "版本", "类型")
    if any(word in compact_text for word in model_words):
        return _intent_by_name("型号款式")

    return None


def _intent_by_name(name: str) -> ProductIntent | None:
    for intent in INTENTS:
        if intent.name == name:
            return intent
    return None


def _looks_like_context_reference(text: str) -> bool:
    compact = _compact_text(text)
    reference_words = ("这个", "这款", "上面", "刚才", "发给你", "我发的", "款式", "那个")
    return any(word in compact for word in reference_words)

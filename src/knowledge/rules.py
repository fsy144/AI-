from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
from pathlib import Path

import yaml


@dataclass(frozen=True)
class SensitiveMatch:
    name: str
    reason: str
    keyword: str


@dataclass(frozen=True)
class RuleMatch:
    name: str
    reply: str
    keyword: str
    product_name: str = ""


@dataclass(frozen=True)
class RuleBook:
    store: dict
    sensitive_rules: list[dict]
    reply_rules: list[dict]
    products: dict[str, dict]

    @classmethod
    def from_yaml(cls, path: Path) -> "RuleBook":
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        products = {}
        for product_id, product in data.get("products", {}).items():
            products[product_id] = {
                **product,
                "reply_rules": deepcopy(product.get("reply_rules", data.get("reply_rules", []))),
            }
        return cls(
            store=data.get("store", {}),
            sensitive_rules=data.get("sensitive_rules", []),
            reply_rules=data.get("reply_rules", []),
            products=products,
        )

    def find_sensitive(self, text: str) -> SensitiveMatch | None:
        compact = text.lower()
        for rule in self.sensitive_rules:
            for keyword in rule.get("keywords", []):
                if keyword.lower() in compact:
                    return SensitiveMatch(
                        name=rule["name"],
                        reason=rule["reason"],
                        keyword=keyword,
                    )
        return None

    def find_reply(self, text: str, product_id: str | None = None) -> RuleMatch | None:
        compact = text.lower()
        product = self.products.get(product_id or "", {})
        rules = product.get("reply_rules", self.reply_rules)
        for rule in rules:
            for keyword in rule.get("keywords", []):
                if keyword.lower() in compact:
                    reply = rule["reply"].replace("{product_name}", product.get("name", "该商品"))
                    return RuleMatch(
                        name=rule["name"],
                        reply=reply,
                        keyword=keyword,
                        product_name=product.get("name", ""),
                    )
        return None

    def product_name(self, product_id: str | None) -> str:
        return self.products.get(product_id or "", {}).get("name", "")

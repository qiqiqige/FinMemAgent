from __future__ import annotations

"""Budgeted, auditable evidence compression."""

import hashlib
from dataclasses import dataclass
from typing import Any, Iterable

from backend.app.memory.budget import estimate_tokens


def _normalize(raw: dict[str, Any]) -> dict[str, Any]:
    item = dict(raw)
    text = str(item.get("text", ""))
    item["text"] = text
    item["token_count"] = max(0, int(item.get("token_count", 0) or estimate_tokens(text)))
    item["fact_ids"] = sorted({str(value) for value in item.get("fact_ids", []) if str(value)})
    item["doc_id"] = str(item.get("doc_id", ""))
    item["evidence_id"] = str(item.get("evidence_id", ""))
    parent_value = item.get("parent_id")
    item["parent_id"] = str(parent_value) if parent_value else None
    table_value = item.get("table_id")
    item["table_id"] = str(table_value) if table_value else None
    item["kind"] = str(item.get("kind", "paragraph"))
    evidence_type = item.get("evidence_type") or item["kind"]
    item["evidence_type"] = str(evidence_type)
    item["support_score"] = max(0.0, min(1.0, float(item.get("support_score", 0.0))))
    item["content_hash"] = hashlib.sha1(" ".join(text.split()).encode("utf-8")).hexdigest()
    return item


@dataclass(frozen=True)
class CompressionResult:
    selected: list[dict[str, Any]]
    context: str
    token_used: int
    stats: dict[str, Any]


class ContextCompressor:
    """Greedy evidence selector with hard token accounting."""

    def __init__(
        self,
        *,
        table_atomic: bool = True,
        parent_backfill: bool = True,
        max_item_chars: int = 2400,
        max_items: int = 12,
        redundancy_penalty: float = 0.18,
    ) -> None:
        self.table_atomic = table_atomic
        self.parent_backfill = parent_backfill
        self.max_item_chars = max_item_chars
        self.max_items = max_items
        self.redundancy_penalty = max(0.0, redundancy_penalty)

    def _group_key(self, item: dict[str, Any]) -> str:
        if self.table_atomic and item.get("table_id"):
            return f"table:{item['doc_id']}:{item['table_id']}"
        return f"evidence:{item.get('evidence_id', '')}"

    @staticmethod
    def _aggregate(group: list[dict[str, Any]]) -> dict[str, Any]:
        if len(group) == 1:
            return group[0]
        first = dict(group[0])
        first["evidence_id"] = "+".join(str(item["evidence_id"]) for item in group)
        first["text"] = "\n".join(str(item["text"]) for item in group)
        first["token_count"] = sum(int(item["token_count"]) for item in group)
        first["fact_ids"] = sorted({fact for item in group for fact in item["fact_ids"]})
        first["support_score"] = min(float(item["support_score"]) for item in group)
        first["table_rows"] = [item["evidence_id"] for item in group]
        first["source_evidence_ids"] = [item["evidence_id"] for item in group]
        first["content_hash"] = hashlib.sha1(first["text"].encode("utf-8")).hexdigest()
        return first

    def _groups(self, items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            grouped.setdefault(self._group_key(item), []).append(item)
        return [self._aggregate(group) for group in grouped.values()]

    def _score(
        self,
        item: dict[str, Any],
        *,
        selected_docs: set[str],
        selected_facts: set[str],
        required_facts: set[str],
        selected_hashes: set[str],
    ) -> tuple[float, float]:
        facts = set(item["fact_ids"])
        new_facts = facts - selected_facts
        required_gain = len((facts & required_facts) - selected_facts)
        doc_gain = 1.0 if item["doc_id"] not in selected_docs else 0.0
        structure = 1.0 if item["kind"] in {"table", "formula"} else 0.0
        duplicate = 1.0 if item["content_hash"] in selected_hashes else 0.0
        token_cost = max(1, int(item["token_count"]))
        score = (
            0.40 * item["support_score"]
            + 0.24 * min(1.0, len(new_facts) / 3.0)
            + 0.18 * min(1.0, required_gain)
            + 0.10 * doc_gain
            + 0.10 * structure
            - self.redundancy_penalty * duplicate
        )
        # Cost is a tie-breaker. Required fact and structure coverage remain
        # visible in the primary score, so an atomic table is not crowded out
        # by a cheap but irrelevant snippet.
        return score, -float(token_cost)

    def pack(
        self,
        candidates: Iterable[dict[str, Any]],
        required_facts: set[str] | None,
        token_budget: int,
        max_items: int | None = None,
    ) -> CompressionResult:
        budget = max(0, int(token_budget))
        required = {str(value) for value in (required_facts or set())}
        raw = [_normalize(item) for item in candidates]
        deduped: list[dict[str, Any]] = []
        seen_keys: set[tuple[Any, ...]] = set()
        for item in raw:
            dedup_key = (item["content_hash"], item["doc_id"], tuple(item["fact_ids"]), item["table_id"])
            if (item["fact_ids"] or item["table_id"]) and dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            deduped.append(item)
        groups = self._groups(deduped)
        parent_lookup = {item["evidence_id"]: item for item in raw}
        selected: list[dict[str, Any]] = []
        selected_docs: set[str] = set()
        selected_facts: set[str] = set()
        selected_hashes: set[str] = set()
        seen_parents: set[str] = set()
        skipped_over_budget = 0
        parent_backfilled = 0
        spent = 0
        limit = max_items if max_items is not None else self.max_items

        while groups and len(selected) < max(0, limit):
            ranked = sorted(
                groups,
                key=lambda item: self._score(
                    item,
                    selected_docs=selected_docs,
                    selected_facts=selected_facts,
                    required_facts=required,
                    selected_hashes=selected_hashes,
                ),
                reverse=True,
            )
            chosen = ranked[0]
            groups.remove(chosen)
            amount = int(chosen["token_count"])
            if spent + amount > budget:
                skipped_over_budget += 1
                continue
            selected.append(chosen)
            spent += amount
            selected_docs.add(chosen["doc_id"])
            selected_facts.update(chosen["fact_ids"])
            selected_hashes.add(chosen["content_hash"])
            if chosen.get("parent_id"):
                seen_parents.add(str(chosen["parent_id"]))
            if required and required.issubset(selected_facts):
                break

        if self.parent_backfill:
            for parent_id in sorted(seen_parents):
                parent = parent_lookup.get(parent_id)
                if not parent or any(item["evidence_id"] == parent_id for item in selected):
                    continue
                amount = int(parent["token_count"])
                if spent + amount <= budget and len(selected) < max(0, limit):
                    selected.append(parent)
                    spent += amount
                    selected_docs.add(parent["doc_id"])
                    selected_facts.update(parent["fact_ids"])
                    parent_backfilled += 1

        context_parts: list[str] = []
        for item in selected:
            text = item["text"]
            if len(text) > self.max_item_chars:
                text = text[: self.max_item_chars] + "…"
            locator = f"doc={item['doc_id']} page={item.get('page', '')}"
            if item.get("table_id"):
                locator += f" table={item['table_id']}"
            context_parts.append(f"[{item['evidence_id']}] {locator}\n{text}")
        candidate_tokens = sum(int(item["token_count"]) for item in raw)
        stats: dict[str, Any] = {
            "candidate_items": len(raw),
            "candidate_groups": len(self._groups(deduped)),
            "candidate_tokens": candidate_tokens,
            "selected_items": len(selected),
            "selected_documents": len(selected_docs),
            "covered_facts": len(selected_facts),
            "required_facts": len(required),
            "token_used": spent,
            "token_budget": budget,
            "hard_budget_respected": spent <= budget,
            "compression_ratio": round(spent / max(1, candidate_tokens), 6),
            "skipped_over_budget": skipped_over_budget,
            "parent_backfilled": parent_backfilled,
            "duplicate_items_removed": len(raw) - len(deduped),
            "table_atomic": self.table_atomic,
        }
        return CompressionResult(selected=selected, context="\n\n".join(context_parts), token_used=spent, stats=stats)

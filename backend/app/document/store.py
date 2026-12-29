from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from backend.app.document.models import DocumentManifest, ParseResult


class DocumentStore:
    """Small local store used by development and tests.

    Production deployments can replace this class with object storage and
    PostgreSQL while retaining the same parsed-object contract.
    """

    def __init__(self, root: str | Path = "runtime/documents") -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.jsonl"

    def put(self, result: ParseResult) -> DocumentManifest:
        target = self.root / f"{result.manifest.doc_id}.json"
        target.write_text(result.model_dump_json(indent=2), encoding="utf-8")
        records = []
        if self.manifest_path.exists():
            records = [line for line in self.manifest_path.read_text(encoding="utf-8").splitlines() if line]
        records = [line for line in records if json.loads(line).get("doc_id") != result.manifest.doc_id]
        records.append(result.manifest.model_dump_json())
        self.manifest_path.write_text("\n".join(records) + "\n", encoding="utf-8")
        return result.manifest

    def get(self, doc_id: str) -> ParseResult | None:
        target = self.root / f"{doc_id}.json"
        if not target.exists():
            return None
        return ParseResult.model_validate_json(target.read_text(encoding="utf-8"))

    def manifests(self) -> list[DocumentManifest]:
        if not self.manifest_path.exists():
            return []
        return [DocumentManifest.model_validate_json(line) for line in self.manifest_path.read_text(encoding="utf-8").splitlines() if line]

    def chunks(self, doc_ids: Iterable[str] | None = None):
        allowed = set(doc_ids or [])
        for manifest in self.manifests():
            if allowed and manifest.doc_id not in allowed:
                continue
            result = self.get(manifest.doc_id)
            if result:
                yield from result.chunks

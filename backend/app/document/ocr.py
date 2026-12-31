"""Optional OCR adapters with a deterministic, provider-neutral contract."""
from __future__ import annotations

from typing import Any, Callable, Protocol, runtime_checkable

from .layout_schema import LayoutBlock, OCRPageResult, OCRWord


@runtime_checkable
class OCRAdapter(Protocol):
    engine: str
    version: str

    def extract_page(self, page: Any, *, page_number: int = 1, language: str = "chi_sim+eng", dpi: int = 150) -> OCRPageResult | dict[str, Any]: ...


class UnavailableOCRAdapter:
    engine = "unavailable"
    version = "0"

    def extract_page(self, page: Any, **kwargs: Any) -> OCRPageResult:
        raise RuntimeError("OCR adapter is not configured")


class CallableOCRAdapter:
    engine = "callable"
    version = "0"

    def __init__(self, callback: Callable[..., Any], *, engine: str = "callable", version: str = "0") -> None:
        self.callback = callback
        self.engine = engine
        self.version = version

    def extract_page(self, page: Any, **kwargs: Any) -> OCRPageResult | dict[str, Any]:
        return self.callback(page, **kwargs)


def coerce_ocr_result(value: Any, *, engine: str = "unknown", version: str = "unknown") -> OCRPageResult:
    if isinstance(value, OCRPageResult):
        return value
    if value is None:
        return OCRPageResult(engine=engine, version=version)
    if isinstance(value, str):
        return OCRPageResult(text=value, engine=engine, version=version)
    if not isinstance(value, dict):
        raise TypeError(f"unsupported OCR result type: {type(value).__name__}")
    blocks: list[LayoutBlock] = []
    words: list[OCRWord] = []
    raw_blocks = value.get("blocks") or []
    for index, item in enumerate(raw_blocks):
        if isinstance(item, str):
            text, bbox, confidence = item, None, None
        else:
            text = str(item.get("text", item.get("value", "")))
            bbox = item.get("bbox")
            confidence = item.get("confidence")
        blocks.append(LayoutBlock(block_id=f"ocr:block:{index}", kind="ocr_text", text=text, bbox=bbox, source="ocr", confidence=confidence))
    for index, item in enumerate(value.get("words") or []):
        if isinstance(item, str):
            words.append(OCRWord(text=item))
        else:
            words.append(OCRWord(text=str(item.get("text", item.get("value", ""))), bbox=item.get("bbox"), confidence=item.get("confidence")))
    text = str(value.get("text", ""))
    if not text and blocks:
        text = "\n".join(block.text for block in blocks if block.text)
    return OCRPageResult(text=text, blocks=blocks, words=words, confidence=value.get("confidence"), engine=str(value.get("engine", engine)), version=str(value.get("version", version)))

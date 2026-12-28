from __future__ import annotations

from typing import Any, Protocol

from api.schemas import Extraction


class ExtractionError(RuntimeError):
    pass


class Extractor(Protocol):
    model_name: str
    prompt_version: str

    def extract(self, message: str, context: dict[str, Any] | None = None) -> Extraction: ...

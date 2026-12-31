from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from bridge.events import clean

_PAYLOAD_KEYS = ("kind", "tool", "questions", "plan", "outside_sandbox")


def request_payload(data: dict[str, Any]) -> dict[str, Any]:
    return {key: data.get(key, None) for key in _PAYLOAD_KEYS}


def input_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(clean(canonical).encode("utf-8")).hexdigest()


@dataclass
class Request:
    request_id: str
    kind: str
    answer_by: str
    payload: dict[str, Any]
    input_hash: str
    open: bool = True
    card: str | None = None  # the card's one text (card_text.py), however big
    card_hash: str | None = None


class StaleAnswer(Exception):
    """Raised when answering an unknown, already-closed, or hash-mismatched request."""


class RequestBook:
    def __init__(self) -> None:
        self._requests: dict[str, Request] = {}

    def open(
        self,
        request_id: str,
        kind: str,
        answer_by: str,
        payload: dict[str, Any],
        card: str | None = None,
        card_hash: str | None = None,
    ) -> Request:
        self._requests.pop(request_id, None)  # one that is asked again is the newest, not where it was before
        req = Request(
            request_id=request_id,
            kind=kind,
            answer_by=answer_by,
            payload=payload,
            input_hash=input_hash(payload),
            open=True,
            card=card,
            card_hash=card_hash,
        )
        self._requests[request_id] = req
        return req

    def take(self, request_id: str, input_hash: str) -> Request:
        req = self._requests.get(request_id)
        if req is None or not req.open or req.input_hash != input_hash:
            raise StaleAnswer(f"Request {request_id!r} is no longer open or hash mismatch")
        req.open = False
        return req

    def close(self, request_id: str) -> Request | None:
        req = self._requests.get(request_id)
        if req is None or not req.open:
            return None
        req.open = False
        return req

    def open_requests(self) -> list[Request]:
        return [req for req in self._requests.values() if req.open]

    def close_all(self) -> list[Request]:
        opened = [req for req in self._requests.values() if req.open]
        for req in opened:
            req.open = False
        return opened

"""Request and response bodies of OpenAI calls as plain JSON, with media payloads left out."""

from __future__ import annotations

from typing import Any, Dict, FrozenSet

from dagnam_record._media import omit_media
from dagnam_record._recorder import to_plain

Body = Dict[str, Any]
TRANSPORT: FrozenSet[str] = frozenset(
    {"extra_headers", "extra_query", "extra_body", "timeout", "api_key"}
)


def request_body(kwargs: Dict[str, Any]) -> Body:
    """The call's JSON body parameters: its keyword arguments minus the transport ones."""
    return to_plain({key: value for key, value in kwargs.items() if key not in TRANSPORT})


def response_body(result: Any) -> Body:
    """A response as plain JSON with its media payloads replaced by their kind and size."""
    body = to_plain(result)
    if not isinstance(body, dict):
        raise ValueError("the response is not a model (a raw or streaming-response call)")
    return omit_media(body)

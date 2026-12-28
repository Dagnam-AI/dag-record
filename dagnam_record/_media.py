"""The one rule for pictures, sound, video and files in a body: none of their bytes is written.

A payload is replaced by ``{"type": "media_omitted", "kind": ..., "bytes": ...}``: what it was
and how big, and no digest (the hash of a known picture identifies it). It is found as a typed
content part in a list, as a ``data:`` URL anywhere but under ``text``, or as base64 in an object
that says it holds media. A data URL inside a longer string is text, and stays.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Optional, Tuple

OMITTED = "media_omitted"
_PART_KINDS = {
    "image_url": "image",
    "input_image": "image",
    "image": "image",
    "input_audio": "audio",
    "audio_url": "audio",
    "audio": "audio",
    "video_url": "video",
    "input_video": "video",
    "video": "video",
    "file": "file",
    "input_file": "file",
    "document": "file",
}
_MAX_INT_BITS = 4096


def marker(kind: str, size: int) -> Dict[str, Any]:
    """The stand-in for a payload of this kind and size."""
    return {"type": OMITTED, "kind": kind, "bytes": size}


def _part_kind(part: object) -> Optional[str]:
    """The kind of a typed media part, or ``None`` for anything else."""
    name = part.get("type") if isinstance(part, dict) else None
    return _PART_KINDS.get(name) if isinstance(name, str) else None


def _mime_kind(mime: str) -> str:
    top = mime.split("/", 1)[0].lower()
    return top if top in ("image", "audio", "video") else "file"


def _data_url_kind(value: str) -> Optional[str]:
    """The kind of a ``data:`` URL that carries media or base64, or ``None``."""
    if value[:5].lower() != "data:":
        return None
    head, comma, _ = value[5:256].partition(",")
    kind = _mime_kind(head)
    if not comma or (kind == "file" and not head.lower().endswith(";base64")):
        return None
    return kind


def _bare_base64(value: Dict[str, Any], key: str) -> Optional[Tuple[str, str]]:
    """``(field, kind)`` of the base64 media ``value`` (found under ``key``) holds with no URL."""
    name = value.get("type")
    if name == "image_generation_call":
        return "result", "image"
    if name == "output_audio" or key in ("audio", "input_audio"):
        return "data", "audio"
    mime = value.get("media_type") or value.get("mime_type") or value.get("mimeType")
    kind = _mime_kind(mime) if isinstance(mime, str) else "file"
    return ("data", kind) if name == "base64" or kind != "file" else None


def omit_media(value: Any, key: str = "") -> Any:
    """A copy of ``value`` (tuples become lists) without its media payloads.

    ``key`` is the name ``value`` is stored under. Raises ``ValueError`` for an integer no JSON
    reader can hold.
    """
    if isinstance(value, dict):
        field, kind = _bare_base64(value, key) or (None, "")
        return {
            name: marker(kind, len(item.encode("utf-8")))
            if name == field and isinstance(item, str)
            else omit_media(item, str(name))
            for name, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        items = []
        for item in value:
            kind = _part_kind(item)
            if kind is None:
                items.append(omit_media(item))
            else:
                size = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
                items.append(marker(kind, size))
        return items
    if isinstance(value, str) and key != "text":
        kind = _data_url_kind(value)
        if kind is not None:
            omitted = marker(kind, len(value.encode("utf-8")))
            # A message content or tool output is text or a list of parts, never an object.
            return [omitted] if key in ("content", "output") else omitted
    if isinstance(value, int) and value.bit_length() > _MAX_INT_BITS:
        raise ValueError("an integer in the body is too large for a JSON reader")
    return value


def has_media(value: object) -> bool:
    """Whether ``value`` holds a media part or the stand-in of an omitted payload."""
    if isinstance(value, dict):
        return value.get("type") == OMITTED or any(has_media(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_part_kind(item) is not None or has_media(item) for item in value)
    return False

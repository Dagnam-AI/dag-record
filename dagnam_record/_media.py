"""The one rule for pictures, sound, video and files in a body: none of their bytes is written.

A payload is replaced by ``{"type": "media_omitted", "kind": ..., "bytes": ...}``: what it was
and how big, and no digest (the hash of a known picture identifies it). It is found as a typed
content part in a list that carries a file, as a string that is a ``data:`` URL, or as bare
base64 in a field that says it holds media or a file. Inside a longer string only a base64
``data:`` URL is replaced, by ``<media_omitted:kind:bytes>``, and the words around it stay. A
string that spells a JSON object or array is searched by the same rule.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Match, Optional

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
# A part of one of these types is a file only when it carries one: a tool's own arguments may
# call a thing a "document" and hold nothing but words.
_PAYLOAD_KEYS = frozenset(
    {
        "audio",
        "audio_url",
        "base64",
        "data",
        "file",
        "file_data",
        "file_id",
        "file_url",
        "image",
        "image_url",
        "input_audio",
        "source",
        "url",
        "video",
        "video_url",
    }
)
_FILE_FIELDS = {"file_data": "file", "blob": "file", "b64_json": "image", "bytes": "file"}
_MAX_INT_BITS = 4096
_URL_CHAR = r"(?:[A-Za-z0-9+/_-]|\\/)"  # a payload character; JSON may escape the slash
_URL_RUN = r"[A-Za-z0-9+/_-]*(?:\\/[A-Za-z0-9+/_-]*)*={0,2}"
_NEW_LINE = r"(?:\r?\n|(?:\\r)?\\n)"  # a line break, or one still spelled out in JSON
_MIME = r"[\w.+-]{1,127}\\?/[\w.+-]{1,127}"
# A base64 data URL inside other text. The header may not run into another "data:", so no string
# is scanned twice over. A payload is at least 64 characters, so words about data URLs are not
# one. A wrapped payload goes on in full lines and one short last line that cannot be a word.
_DATA_URL = re.compile(
    rf"data:(?P<mime>{_MIME})?"
    r"(?:;(?:(?!data:)[^;,\s]){0,512}){0,8}?"
    rf";base64,(?={_URL_CHAR}{{64}}){_URL_RUN}"
    rf"(?:{_NEW_LINE}(?={_URL_CHAR}{{64}}){_URL_RUN})*"
    rf"(?:{_NEW_LINE}(?=[A-Za-z_-]*[0-9+/=]){_URL_CHAR}{{1,75}}={{0,2}}(?![\w+/= \t-]))?",
    re.IGNORECASE,
)
# The start of a string that is a data URL as a whole, whatever its payload looks like.
_URL_START = re.compile(
    rf"\s*(?P<scheme>data:)(?:(?P<mime>{_MIME})\s*[;,]|;base64,)", re.IGNORECASE
)
_BASE64 = re.compile(r"[A-Za-z0-9+/_-]{64,}={0,2}")
_LONG_RUN = re.compile(r"[A-Za-z0-9+/_%\\-]{64}")
_BREAKS = re.compile(r"\r|\n|\\r|\\n")  # line breaks, spelled out or not
_WORDS = re.compile(r"\s\S")
_NO_PAYLOAD = re.compile(r"\s|\.\.\.|…|<")  # what a quoted or cut short base64 payload holds
_STAND_IN = re.compile(
    r"<media_omitted:(?:image|audio|video|file):\d+>"
    r'|\\{0,8}"type\\{0,8}": \\{0,8}"media_omitted\\{0,8}", \\{0,8}"kind'
)


def marker(kind: str, size: int) -> Dict[str, Any]:
    """The stand-in for a payload of this kind and size."""
    return {"type": OMITTED, "kind": kind, "bytes": size}


def _part_kind(part: object) -> Optional[str]:
    """The kind of a typed media part that carries a file, or ``None`` for anything else."""
    name = part.get("type") if isinstance(part, dict) else None
    kind = _PART_KINDS.get(name) if isinstance(name, str) else None
    if kind is None or not isinstance(part, dict):
        return None
    # A document's "url" may only say where its words came from; one that is a data URL is
    # replaced where it stands.
    keys = _PAYLOAD_KEYS - {"url"} if kind == "file" else _PAYLOAD_KEYS
    source = part.get("source")  # a search result's "source" is only its name
    if not (isinstance(source, dict) or (isinstance(source, str) and source[:5] == "data:")):
        keys = keys - {"source"}
    carries = not keys.isdisjoint(part) or any(
        isinstance(item, str) and _is_base64(item) for item in part.values()
    )
    return kind if carries else None


def _mime_kind(mime: str) -> str:
    top = mime.split("/", 1)[0].lower()
    return top if top in ("image", "audio", "video") else "file"


def _is_base64(value: str) -> bool:
    joined = value.replace("\r", "").replace("\n", "").replace("\\/", "/")
    return _BASE64.fullmatch(joined) is not None


def _url_kind(url: Match[str]) -> str:
    return _mime_kind((url["mime"] or "").replace("\\", ""))


def _whole_url(value: str) -> Optional[str]:
    """The kind of the data URL ``value`` is from end to end, or ``None``.

    Not one: a well-formed URL with words after it (only its span is replaced), and words that
    start like a URL, with no comma or with a ``base64`` payload that is short and not base64.
    """
    start = _URL_START.match(value)
    if start is None:
        return None
    head, comma, payload = value[start.start("scheme") :].partition(",")
    if not comma:
        return None
    url = _DATA_URL.match(value, start.start("scheme"))
    if url is not None:
        rest = value[url.end() :]
        if not rest.startswith("%") and _WORDS.search(_BREAKS.sub(" ", rest)):
            return None
    elif "base64" in head.lower():
        joined = _BREAKS.sub("", payload)
        if _LONG_RUN.search(joined) is None and _NO_PAYLOAD.search(joined):
            return None
    return _url_kind(start)


def _omit_json(value: str) -> Optional[str]:
    """``value`` without the media of the JSON it spells, or ``None`` when that changes nothing."""
    if value.lstrip()[:1] not in ("{", "["):
        return None
    if "data:" not in value.lower() and _LONG_RUN.search(value) is None:
        return None  # nothing long enough to be a payload: not worth parsing
    try:
        parsed = json.loads(value)
        scrubbed = omit_media(parsed)
        if scrubbed == parsed:
            return None
        text = json.dumps(scrubbed, ensure_ascii=False)
    except (ValueError, RecursionError):  # not JSON after all, or too deep or odd to walk
        return None
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:  # an escaped lone surrogate must stay escaped
        return json.dumps(scrubbed)
    return text


def _url_stand_in(url: Match[str]) -> str:
    return f"<{OMITTED}:{_url_kind(url)}:{len(url[0].encode('utf-8'))}>"


def _field_kind(value: Dict[str, Any], key: str, name: str, item: str) -> Optional[str]:
    """The kind of the media ``value[name]`` is as bare base64, or ``None`` when it is not.

    ``key`` is the name ``value`` is stored under.
    """
    holder = value.get("type")
    if name == "result" and holder == "image_generation_call":
        return "image"
    if name == "data" and (holder == "output_audio" or key in ("audio", "input_audio")):
        return "audio"
    mime = value.get("media_type") or value.get("mime_type") or value.get("mimeType")
    mime = mime.lower() if isinstance(mime, str) else ""
    if name == "data" and holder == "base64":
        return _mime_kind(mime)
    says_file = name in _FILE_FIELDS or (
        name == "data" and mime != "" and not mime.startswith("text/")
    )
    if not says_file or not _is_base64(item):
        return None
    kind = _mime_kind(mime)
    return _FILE_FIELDS.get(name, "file") if kind == "file" else kind


def _omit_text(value: str, key: str) -> Any:
    if key == "images" and _is_base64(value):
        return marker("image", len(value))  # base64 is ASCII
    spelled = _omit_json(value)
    if spelled is not None:
        return spelled
    kind = None if key == "text" else _whole_url(value)
    if kind is None:
        return _DATA_URL.sub(_url_stand_in, value)
    omitted = marker(kind, len(value.encode("utf-8")))
    # A message content, a tool output or a system prompt is text or a list of parts, never an
    # object; a request's string ``input`` is one user turn, and stays one.
    if key == "input":
        return [{"role": "user", "content": [omitted]}]
    return [omitted] if key in ("content", "output", "system", "instructions") else omitted


def omit_media(value: Any, key: str = "") -> Any:
    """A copy of ``value`` (tuples become lists) without its media payloads.

    ``key`` is the name ``value`` is stored under. Raises ``ValueError`` for an integer no JSON
    reader can hold.
    """
    if isinstance(value, dict):
        copy: Dict[Any, Any] = {}
        for name, item in value.items():
            kind = _field_kind(value, key, str(name), item) if isinstance(item, str) else None
            if kind is not None:
                copy[name] = marker(kind, len(item.encode("utf-8")))
            else:  # a tool call's ``input`` is its argument, not a request's turns
                tool_input = name == "input" and "type" in value
                copy[name] = omit_media(item, "" if tool_input else str(name))
        return copy
    if isinstance(value, (list, tuple)):
        items = []
        for item in value:
            kind = _part_kind(item)
            if kind is None:
                items.append(omit_media(item, "images" if key == "images" else ""))
            else:
                size = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
                items.append(marker(kind, size))
        return items
    if isinstance(value, str):
        return _omit_text(value, key)
    if isinstance(value, int) and value.bit_length() > _MAX_INT_BITS:
        raise ValueError("an integer in the body is too large for a JSON reader")
    return value


def has_media(value: object) -> bool:
    """Whether ``value`` holds a media part or the stand-in of an omitted payload."""
    if isinstance(value, str):
        return _STAND_IN.search(value) is not None
    if isinstance(value, dict):
        return value.get("type") == OMITTED or any(has_media(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_part_kind(item) is not None or has_media(item) for item in value)
    return False

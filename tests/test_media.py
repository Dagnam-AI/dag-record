"""No picture, sound or video payload reaches a trace file, in any place a call can carry one."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

from _anthropic_bodies import MODEL as CLAUDE, PATH as MESSAGES_PATH, message_body
from _media_payloads import B64, MARK, PDF, PICTURE, RAW, SOUND, VIDEO
from _mock_server import Reply
from _openai_bodies import CHAT_PATH, MODEL, RESPONSES_PATH, chat_body, response_body
import pytest

import dagnam_record
from dagnam_record._envelope import build_line
from dagnam_record._media import omit_media


def source(media_type: str) -> Dict[str, Any]:
    return {"type": "base64", "media_type": media_type, "data": B64}


def user(*parts: Any) -> List[Any]:
    return [{"role": "user", "content": list(parts)}]


CHAT: List[Any] = [
    user({"type": "image_url", "image_url": {"url": PICTURE}}),
    user({"type": "input_audio", "input_audio": {"data": B64, "format": "wav"}}),
    user({"type": "video_url", "video_url": {"url": VIDEO}}),
    user({"type": "audio_url", "audio_url": {"url": SOUND}}),
    user({"type": "file", "file": {"filename": "a.pdf", "file_data": PDF}}),
    [{"role": "assistant", "content": None, "audio": {"id": "a1", "data": B64}}],
    [{"role": "tool", "tool_call_id": "c1", "content": PICTURE}],
    [{"role": "tool", "tool_call_id": "c1", "content": json.dumps({"shot": PICTURE})}],
    user({"type": "text", "text": "Look: ![a](" + PICTURE + ")"}),
    [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "see", "arguments": json.dumps({"shot": PICTURE})},
                }
            ],
        }
    ],
]
RESPONSES: List[Any] = [
    user({"type": "input_image", "image_url": PICTURE}),
    user({"type": "input_video", "video_url": VIDEO}),
    [
        {
            "type": "computer_call_output",
            "call_id": "c1",
            "output": {"type": "computer_screenshot", "image_url": PICTURE},
        }
    ],
    [{"type": "function_call_output", "call_id": "c1", "output": PICTURE}],
    [{"type": "function_call_output", "call_id": "c1", "output": json.dumps([PICTURE])}],
    [{"type": "image_generation_call", "id": "ig", "status": "completed", "result": B64}],
]
ANTHROPIC: List[Any] = [
    user({"type": "image", "source": source("image/png")}),
    user({"type": "document", "source": source("application/pdf")}),
    user(
        {
            "type": "web_fetch_tool_result",
            "tool_use_id": "t1",
            "content": {
                "type": "web_fetch_result",
                "url": "https://example.com/a.pdf",
                "content": {"type": "document", "source": source("application/pdf")},
            },
        }
    ),
]


def clean(raw: str) -> None:
    """The line holds neither the payload nor a digest of it."""
    assert MARK not in raw
    for name in ("md5", "sha1", "sha256"):
        for payload in (RAW, B64.encode("ascii"), PICTURE.encode("ascii")):
            digest = hashlib.new(name, payload)
            assert digest.hexdigest() not in raw
            assert base64.b64encode(digest.digest()).decode("ascii") not in raw
    assert "media_omitted" in raw


@pytest.mark.parametrize("messages", CHAT)
def test_a_recorded_call_holds_no_media_bytes_chat_completions(rig: Any, messages: Any) -> None:
    rig.server.on(CHAT_PATH, Reply(body=chat_body()))
    with rig.client() as client:
        client.chat.completions.create(model=MODEL, messages=messages)
    (raw,) = rig.raw()
    clean(raw)
    assert json.loads(raw)["norm"]["has_media"] is True
    assert MARK in json.dumps(rig.server.seen[0].body)  # the server got the real thing


@pytest.mark.parametrize("items", RESPONSES)
def test_a_recorded_call_holds_no_media_bytes_responses(rig: Any, items: Any) -> None:
    rig.server.on(RESPONSES_PATH, Reply(body=response_body()))
    with rig.client() as client:
        client.responses.create(model=MODEL, input=items)
    (raw,) = rig.raw()
    clean(raw)
    assert json.loads(raw)["norm"]["has_media"] is True


@pytest.mark.parametrize("messages", ANTHROPIC)
def test_a_recorded_call_holds_no_media_bytes_messages(arig: Any, messages: Any) -> None:
    arig.server.on(MESSAGES_PATH, Reply(body=message_body()))
    with arig.anthropic() as client:
        client.messages.create(model=CLAUDE, max_tokens=8, messages=messages)
    (raw,) = arig.raw()
    clean(raw)
    assert json.loads(raw)["norm"]["has_media"] is True


@pytest.mark.usefixtures("fresh_state")
def test_a_recorded_call_holds_no_media_bytes_record_call(tmp_path: Path) -> None:
    gemini = {"inlineData": {"mimeType": "video/mp4", "data": B64}}
    dagnam_record.install(dir=str(tmp_path / "t"))
    dagnam_record.record_call(
        provider="other",
        endpoint="custom",
        request={"contents": [gemini], "images": [PICTURE], "blob": RAW},
        response={"choices": [{"message": {"images": [PICTURE]}}], "clip": source("audio/wav")},
    )
    dagnam_record.uninstall()
    (path,) = (tmp_path / "t").glob("*.jsonl")
    clean(path.read_text(encoding="utf-8"))


@pytest.mark.usefixtures("fresh_state")
def test_a_redactor_never_reads_media_in_either_body(tmp_path: Path) -> None:
    seen: List[str] = []

    def redact(text: str) -> str:
        seen.append(text)
        return text

    dagnam_record.install(dir=str(tmp_path / "t"), redact=redact)
    dagnam_record.record_call(provider="other", request={"a": PICTURE}, response={"b": PICTURE})
    dagnam_record.uninstall()
    assert len(seen) == 2
    assert MARK not in "".join(seen)


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ({"type": "image_url", "image_url": {"url": PICTURE}}, "image"),
        ({"type": "input_image", "file_id": "f"}, "image"),
        ({"type": "input_audio", "input_audio": {"data": B64}}, "audio"),
        ({"type": "video_url", "video_url": {"url": VIDEO}}, "video"),
        ({"type": "file", "file": {"file_data": PDF}}, "file"),
    ],
)
def test_the_stand_in_says_the_kind_and_the_size(value: Dict[str, Any], kind: str) -> None:
    (marker,) = omit_media([value])
    size = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
    assert marker == {"type": "media_omitted", "kind": kind, "bytes": size}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({"url": PICTURE}, {"url": {"type": "media_omitted", "kind": "image"}}),
        ({"url": PDF}, {"url": {"type": "media_omitted", "kind": "file"}}),
        (
            {"url": "DATA:Audio/WAV;BASE64," + B64},
            {"url": {"type": "media_omitted", "kind": "audio"}},
        ),
    ],
)
def test_a_data_url_anywhere_is_replaced(value: Any, expected: Any) -> None:
    size = len(value["url"].encode("utf-8"))
    expected["url"]["bytes"] = size
    assert omit_media(value) == expected


def test_a_string_content_that_is_a_picture_stays_a_list_of_parts() -> None:
    size = len(PICTURE)
    marker = {"type": "media_omitted", "kind": "image", "bytes": size}
    assert omit_media({"content": PICTURE, "output": PICTURE}) == {
        "content": [marker],
        "output": [marker],
    }


def test_text_parts_are_untouched() -> None:
    request = {
        "messages": [
            {"role": "user", "content": "data: 1,2,3"},
            {"role": "user", "content": "See data:image/png;base64,AAAA in the docs."},
        ],
        "tools": [{"input_schema": {"properties": {"data": {"type": "string"}}}}],
        "source": {"type": "text", "media_type": "text/plain", "data": "plain words"},
        "anyOf": [{"type": ["string", "null"]}],
    }
    assert omit_media(request) == request
    line = build_line(
        provider="openai", endpoint="chat.completions", request=request, response={}, latency_ms=1
    )
    assert json.loads(line)["norm"]["has_media"] is False


def test_the_size_of_a_payload_is_counted_in_utf8_bytes() -> None:
    assert omit_media({"url": "data:a/b;name=é;base64," + B64})["url"]["bytes"] == len(B64) + 24

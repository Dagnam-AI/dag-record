"""No picture, sound or video payload reaches a trace file, in any place a call can carry one."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Dict, List

from _anthropic_bodies import MODEL as CLAUDE, PATH as MESSAGES_PATH, message_body
from _mock_server import Reply
from _openai_bodies import CHAT_PATH, MODEL, RESPONSES_PATH, chat_body, response_body
import pytest

import dagnam_record
from dagnam_record._envelope import build_line
from dagnam_record._media import omit_media

RAW = b"payload " * 64
B64 = base64.b64encode(RAW).decode("ascii")
MARK = B64[:40]
PICTURE = "data:image/png;base64," + B64
SOUND = "data:audio/wav;base64," + B64
VIDEO = "data:video/mp4;base64," + B64
PDF = "data:application/pdf;base64," + B64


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
        "url": "data:text/plain,hello",
        "anyOf": [{"type": ["string", "null"]}],
    }
    assert omit_media(request) == request
    line = build_line(
        provider="openai", endpoint="chat.completions", request=request, response={}, latency_ms=1
    )
    assert json.loads(line)["norm"]["has_media"] is False


def test_the_size_of_a_payload_is_counted_in_utf8_bytes() -> None:
    assert omit_media({"url": "data:a/b;name=é;base64," + B64})["url"]["bytes"] == len(B64) + 24


def token(kind: str, span: str) -> str:
    return f"<media_omitted:{kind}:{len(span.encode('utf-8'))}>"


ESCAPED = PICTURE.replace("/", "\\/")
WRAPPED = "data:image/png;base64," + B64[:76] + "\r\n" + B64[76:152] + "\n" + B64[152:]
LONG_HEADER = "data:image/png;name=" + "a" * 300 + ";base64," + B64


@pytest.mark.parametrize(
    ("before", "url", "after"),
    [
        ('{"shot": "', PICTURE, '", "ok": true}'),
        ('{"shot": "', ESCAPED, '"}'),
        ("See ![a](", PICTURE, ") and say"),
        (" ", PICTURE, ""),
        ("", PICTURE, " is my picture"),
        ("<img src='", LONG_HEADER, "'>"),
        ("", WRAPPED, "\n"),
        ("data:image/png;base64,short then ", "data:;base64," + B64, "."),
    ],
)
@pytest.mark.parametrize("key", ["text", "arguments", "output", "content"])
def test_a_data_url_inside_a_longer_string_is_replaced_where_it_stands(
    key: str, before: str, url: str, after: str
) -> None:
    kind = "file" if url.startswith("data:;") else "image"
    assert omit_media({key: before + url + after}) == {key: before + token(kind, url) + after}


def test_a_text_part_that_is_one_data_url_stays_text() -> None:
    assert omit_media({"text": PICTURE}) == {"text": token("image", PICTURE)}


def test_an_in_string_stand_in_marks_the_call() -> None:
    request = {"messages": [{"role": "user", "content": "Look " + PICTURE}]}
    line = build_line(
        provider="openai", endpoint="chat.completions", request=request, response={}, latency_ms=1
    )
    assert MARK not in line
    assert json.loads(line)["norm"]["has_media"] is True


@pytest.mark.parametrize(
    "text",
    [
        "data:;" * 200_000 + ";base64,",
        "data:" * 200_000,
        "data:a/b;" + ";" * 500_000,
        ";base64," * 100_000,
        ("data:;" + "p" * 500) * 2_000 + ";base64,",
    ],
    ids=["headers", "prefixes", "semicolons", "markers", "long-params"],
)
def test_a_hostile_string_is_read_in_linear_time(text: str) -> None:
    started = time.perf_counter()
    assert omit_media({"text": text}) == {"text": text}
    assert time.perf_counter() - started < 2.0


@pytest.mark.parametrize(
    "text",
    [
        "data:image/png URLs break in my app, why?",
        "data:image/png;base64, what does this prefix mean?",
        "data:image/png;base64,<your bytes here>",
        "data:image/png;base64,iVBORw0KGgo= is how a PNG starts",
        "data:image/svg+xml,<svg/>",
        "metadata:" + B64,
    ],
)
def test_ordinary_words_about_data_urls_are_kept(text: str) -> None:
    for key in ("url", "content", "text"):
        assert omit_media({key: text}) == {key: text}


def raw_base64(kind: str) -> Dict[str, Any]:
    return {"type": "media_omitted", "kind": kind, "bytes": len(B64)}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (
            {"doc": {"type": "input_file", "filename": "a.pdf", "file_data": B64}},
            {"doc": {"type": "input_file", "filename": "a.pdf", "file_data": raw_base64("file")}},
        ),
        (
            {"inlineData": {"mimeType": "application/pdf", "data": B64}},
            {"inlineData": {"mimeType": "application/pdf", "data": raw_base64("file")}},
        ),
        (
            {"resource": {"mimeType": "image/png", "blob": B64}},
            {"resource": {"mimeType": "image/png", "blob": raw_base64("image")}},
        ),
        ({"blob": B64}, {"blob": raw_base64("file")}),
        ({"b64_json": B64}, {"b64_json": raw_base64("image")}),
        ({"images": [B64, "a.png"]}, {"images": [raw_base64("image"), "a.png"]}),
        ({"images": B64}, {"images": raw_base64("image")}),
        ({"source": {"bytes": B64}}, {"source": {"bytes": raw_base64("file")}}),
    ],
)
def test_bare_base64_in_a_field_that_holds_a_file_is_replaced(value: Any, expected: Any) -> None:
    assert omit_media(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        {
            "bytes": "these are plain words about bytes, long enough to pass any length test there is"
        },
        {"blob": "QUJD"},
        {"b64_json": None, "bytes": 12},
        {"images": ["https://example.com/a/very/long/path/to/the/picture/that/is/not/base64.png"]},
        {"mimeType": "text/plain", "data": B64},
        {"mimeType": "application/json", "data": '{"a": "' + B64 + '"}'},
        {"data": B64},
        {"digest": B64},
    ],
)
def test_other_strings_are_kept(value: Any) -> None:
    assert omit_media(value) == value


def test_a_typed_item_that_holds_no_file_is_kept() -> None:
    items = [
        {"type": "document", "title": "Q3 report", "text": "Sales rose."},
        {"type": "file", "path": "notes.txt"},
        {"type": "image", "caption": "a chart, described"},
    ]
    request = {
        "messages": [
            {
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "id": "t", "name": "save", "input": {"items": items}}
                ],
            }
        ]
    }
    assert omit_media(request) == request
    line = build_line(
        provider="anthropic", endpoint="messages", request=request, response={}, latency_ms=1
    )
    assert json.loads(line)["norm"]["has_media"] is False


@pytest.mark.parametrize(
    ("provider", "endpoint", "request_body", "messages"),
    [
        ("openai", "responses", {"input": PICTURE}, [{"role": "user", "content": ""}]),
        (
            "openai",
            "responses",
            {"instructions": PICTURE, "input": "Hi"},
            [{"role": "user", "content": "Hi"}],
        ),
        (
            "anthropic",
            "messages",
            {"system": PICTURE, "messages": [{"role": "user", "content": "Hi"}]},
            [{"role": "user", "content": "Hi"}],
        ),
    ],
)
def test_a_string_field_that_is_a_picture_keeps_the_turns(
    provider: str, endpoint: str, request_body: Any, messages: Any
) -> None:
    line = json.loads(
        build_line(
            provider=provider,
            endpoint=endpoint,
            request=request_body,
            response={},
            latency_ms=1,
        )
    )
    assert line["norm"]["messages"] == messages
    assert line["norm"]["has_media"] is True
    for field in ("instructions", "system"):
        if field in request_body:
            assert line["request"][field] == [
                {"type": "media_omitted", "kind": "image", "bytes": len(PICTURE)}
            ]


def test_a_tool_call_input_that_is_a_picture_stays_an_input() -> None:
    call = {"type": "custom_tool_call", "call_id": "c", "name": "see", "input": PICTURE}
    assert omit_media([call]) == [
        dict(call, input={"type": "media_omitted", "kind": "image", "bytes": len(PICTURE)})
    ]


def test_a_typed_item_with_its_file_under_an_unknown_name_is_still_replaced() -> None:
    (item,) = omit_media([{"type": "image", "image_base64": B64}])
    assert (item["type"], item["kind"]) == ("media_omitted", "image")

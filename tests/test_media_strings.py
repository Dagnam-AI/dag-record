"""Media spelled inside a string: a data URL, a base64 field, or JSON that holds either."""

from __future__ import annotations

import json
import time
from typing import Any, Dict

from _media_payloads import B64, MARK, PDF, PICTURE
import pytest

from dagnam_record._envelope import build_line
from dagnam_record._media import omit_media


def token(kind: str, span: str) -> str:
    return f"<media_omitted:{kind}:{len(span.encode('utf-8'))}>"


ESCAPED = PICTURE.replace("/", "\\/")
WRAPPED = "data:image/png;base64," + B64[:76] + "\r\n" + B64[76:152] + "\n" + B64[152:]
LONG_HEADER = "data:image/png;name=" + "a" * 300 + ";base64," + B64
SHORT_TAIL = "data:image/png;base64," + B64[:76] + "\n" + B64[76:152] + "\n" + B64[152:172]


@pytest.mark.parametrize(
    ("before", "url", "after"),
    [
        ('result: {"shot": "', PICTURE, '", "ok": true}'),
        ('result: {"shot": "', ESCAPED, '"}'),
        ("See ![a](", PICTURE, ") and say"),
        ("", PICTURE, " is my picture"),
        ("", PICTURE, "\nInternationalization"),
        ("", PICTURE, "\n\nDescribe it"),
        ("see ", PICTURE, "\\n\\nDescribe it"),
        ("see ", PICTURE, "\nThanks"),
        ("<img src='", LONG_HEADER, "'>"),
        ("x ", WRAPPED, "\\n"),
        ("x ", SHORT_TAIL, "\nThanks"),
        ("data: then ", "data:;base64," + B64, "."),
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


@pytest.mark.parametrize("text", ["data:image/png URLs break in my app, why?", "metadata:" + B64])
def test_ordinary_words_about_data_urls_are_kept(text: str) -> None:
    for key in ("url", "content", "text"):
        assert omit_media({key: text}) == {key: text}


@pytest.mark.parametrize(
    "text",
    [
        "data:image/png;base64, what does this prefix mean?",
        "data:image/png;base64,<your bytes here>",
        "data:image/svg+xml,<svg/>",
    ],
)
def test_a_text_part_quoting_a_prefix_is_kept(text: str) -> None:
    assert omit_media({"text": text}) == {"text": text}


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        ("data:image/png; base64," + B64, "image"),
        ("data:application/pdf;name=my file.pdf;base64," + B64, "file"),
        ("data:image/png;base64," + B64[:80] + "%2B" + B64[80:], "image"),
        ("data:image/png;base64," + B64[:40] + "\n" + B64[40:], "image"),
        ("data:image/svg+xml;utf8,<svg xmlns='x' width='9'><path d='M0 0'/></svg>", "image"),
        ("data:image/svg+xml,<svg/>", "image"),
        ("data:text/plain,hello", "file"),
        ("data:;base64,QUJD", "file"),
        (" " + PICTURE, "image"),
        (PICTURE + "\n", "image"),
    ],
)
def test_a_string_that_is_a_data_url_is_replaced_however_it_is_written(url: str, kind: str) -> None:
    size = len(url.encode("utf-8"))
    assert omit_media({"url": url}) == {
        "url": {"type": "media_omitted", "kind": kind, "bytes": size}
    }


@pytest.mark.parametrize(
    "value",
    [
        [{"type": "image", "data": B64, "mimeType": "image/png"}],
        {"shot": PICTURE},
        {"content": [{"type": "text", "text": json.dumps({"blob": B64})}]},
        {"result": {"b64_json": B64}},
        {"shot": "data:image/svg+xml,<svg/>"},
    ],
)
@pytest.mark.parametrize("key", ["content", "output", "arguments", "text"])
def test_media_inside_json_text_is_replaced(key: str, value: Any) -> None:
    written = omit_media({key: json.dumps(value)})[key]
    assert MARK not in written
    assert "<svg/>" not in written
    assert "media_omitted" in json.dumps(json.loads(written))
    request = {"messages": [{"role": "tool", "content": written}]}
    line = build_line(
        provider="openai", endpoint="chat.completions", request=request, response={}, latency_ms=1
    )
    assert json.loads(line)["norm"]["has_media"] is True


def test_json_text_keeps_the_words_beside_a_payload() -> None:
    written = omit_media({"output": json.dumps({"q": PICTURE + "\n\nDescribe é"})})["output"]
    assert json.loads(written) == {"q": token("image", PICTURE) + "\n\nDescribe é"}
    assert "é" in written


@pytest.mark.parametrize(
    "text",
    [
        '{"a":1,   "b": "' + B64 + '"}',
        '[ "' + B64 + '" ]',
        '{"blob": "' + B64 + '"',
        "[" * 100_000 + '"' + B64 + '"' + "]" * 100_000,
        "[" * 900 + '"' + B64 + '"' + "]" * 900,
        '{"n": ' + "9" * 5000 + ', "digest": "' + B64 + '"}',
        '{"v": NaN, "digest": "' + B64 + '"}',
        "{not json " + B64,
    ],
    ids=["spacing", "array", "unclosed", "too-deep", "deep", "huge-int", "nan", "not-json"],
)
def test_json_text_with_nothing_to_replace_is_kept_byte_for_byte(text: str) -> None:
    assert omit_media({"arguments": text}) == {"arguments": text}


def test_json_text_with_a_lone_surrogate_stays_writable() -> None:
    written = omit_media({"output": '{"s": "\\ud800", "blob": "' + B64 + '"}'})["output"]
    assert MARK not in written
    written.encode("utf-8")


@pytest.mark.parametrize("kind", ["document", "file"])
def test_a_document_with_a_url_keeps_its_words(kind: str) -> None:
    item = {"type": kind, "url": "https://example.com/a", "body": "Sales rose."}
    assert omit_media([item]) == [item]
    (with_file,) = omit_media([dict(item, url=PDF)])
    assert with_file == dict(item, url={"type": "media_omitted", "kind": "file", "bytes": len(PDF)})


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


@pytest.mark.parametrize(
    "text",
    [
        "data:image/png;base64,iVBORw0KGgo... why does the browser reject this string?",
        "data:image/png;base64,iVBORw0KGgo…",
        "data:image/png;base64,iVBORw0KGgo= is how a PNG starts",
        "data:image/png;base64, what does this prefix mean?",
        "data:image/png;base64,<your bytes here>",
        "data:image/png;base64 URLs break in my app",
    ],
)
@pytest.mark.parametrize("key", ["content", "url", "output"])
def test_prose_that_starts_with_a_data_prefix_stays_text(key: str, text: str) -> None:
    assert omit_media({key: text}) == {key: text}


@pytest.mark.parametrize("after", [", describe this picture", ". What is it?", "? Tell me"])
def test_words_after_a_data_url_are_kept_whatever_joins_them(after: str) -> None:
    assert omit_media({"content": PICTURE + after}) == {"content": token("image", PICTURE) + after}


def test_a_payload_wrapped_in_short_lines_is_still_replaced() -> None:
    url = "data:image/png;base64," + "\n".join(B64[at : at + 60] for at in range(0, len(B64), 60))
    marker = {"type": "media_omitted", "kind": "image", "bytes": len(url)}
    assert omit_media({"url": url}) == {"url": marker}


def test_a_search_result_that_names_its_source_keeps_its_words() -> None:
    found = {
        "type": "document",
        "source": "handbook.pdf",
        "text": "Refunds take 5 days.",
        "link": "https://example.com/" + "a" * 80,
    }
    written = json.dumps([found])
    assert omit_media({"content": written}) == {"content": written}
    assert omit_media([found]) == [found]
    (from_url,) = omit_media([dict(found, source=PDF)])
    assert from_url["type"] == "media_omitted"

"""Lossless navigation and routing of frozen gate input.

Pure planning over an assembled capture: the Codex byte-range index, the
Antigravity delivery route and the bounded private pages that locate optional
evidence. No source reads or publication.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import PurePath, PurePosixPath
from typing import Any, Literal

CODEX_INLINE_LIMIT = 1_048_576
# Reserve the same number of ASCII characters and bytes for every launch.
# The random attempt directory never participates in logical input identity.
OPTIONAL_ROOT = "run-local-reports".ljust(1024)
# agy delivers at most 192,000 bytes of its wrapped message (a 15-byte header,
# the content and a trailer of about 400 bytes). Content up to this many UTF-8
# bytes is sent inline with margin to spare; larger captures (or content agy
# would alter inline) are delivered as whole-readable chunks with no hard
# upper ceiling.
ANTIGRAVITY_INLINE_LIMIT = 160_000
ANTIGRAVITY_CEILING: int | None = None
# One agy read_file call returns at most 800 lines or 46,080 rendered bytes,
# each line rendered behind an "N: " prefix. A chunk of at most 36,864 raw
# bytes and 600 lines renders to at most 36,864 + 600 * len("999999: ") =
# 41,664 bytes, so it is returned whole even with six-digit line numbers.
_CHUNK_BYTES = 36_864
_CHUNK_LINES = 600
# agy counts lines at LF. A private piece is also read by tools that split
# decoded text at every str.splitlines boundary, so it is bounded by all of
# them, written here as UTF-8 bytes. A window without any boundary but LF is
# counted at LF alone.
_LINE_BREAKS = re.compile(rb"\r\n|[\n\r\x0b\x0c\x1c-\x1e]|\xc2\x85|\xe2\x80[\xa8\xa9]")
_OTHER_BREAKS = re.compile(rb"[\r\x0b\x0c\x1c-\x1e]|\xc2\x85|\xe2\x80[\xa8\xa9]")
# agy strips code points in Unicode categories Cf, Co and Cn, and every Cc
# control except these, before the model sees inline content.
_STRIPPED_CATEGORIES = frozenset({"Cf", "Co", "Cn"})
_KEPT_CONTROLS = frozenset("\t\n\v\f\r\x85")
# agy wraps inline content in these tags; inline text that opens or closes
# one could be read as agy's own framing.
_WRAPPER_TAG = re.compile(r"</?(?:USER_REQUEST|CONTEXT_SUMMARY)", re.IGNORECASE)
_RANGE_BYTES = 32_768
# The root page of an attempt's private inputs. Every other page and piece is
# reached from it through ordered ranges.
PRIVATE_INDEX = "index.json"
# The kind of every private file that only locates other files: a page, a
# report locator, or a piece of a collection that indexes report bodies.
INDEX_KIND = "index"
# Collections whose values describe other private files rather than evidence.
_METADATA_COLLECTIONS = frozenset({"reports"})
# Bump when the page layout or the digest framing changes, so a different
# delivery of the same logical inputs never reuses an earlier call.
_PRIVATE_DOMAIN = b"heddle.private-inputs/v1"
# A range names its first and last value only when every value of a sorted
# collection serializes within this many bytes, so no page copies a long path.
_LABEL_BYTES = 256
_PAGE_OPEN = b'{"ranges":[\n'
_PAGE_CLOSE = b"\n]}\n"
_BEGIN_DIFF = b"\n===== BEGIN AUTHORITATIVE DIFF =====\n"
_END_DIFF = b"\n===== END AUTHORITATIVE DIFF ====="
_HEADERS = re.compile(rb"^diff --git [^\n]*", re.MULTILINE)
_READ_ORDER = (
    "context",
    "implementation",
    "tests",
    "guidance",
    "unclassified",
    "evidence",
)
NAVIGATION_POLICY = (
    "Codex captured-input navigation/v1 (operator-generated): read the complete "
    "frozen input using its byte-range index. Read instructions/context first, "
    "then implementation/configuration changes, tests and delivered guidance, "
    "before documentary evidence. The index's read_order is a permutation of "
    "all ranges, not a scope filter. Read every range completely in bounded "
    "chunks; retain the full scope and account for historical evidence too. "
    "Hashing or listing bytes is not model-visible reading. A truncated tool "
    "response is not complete coverage: continue the unread range. Unknown "
    "framing uses complete source-order navigation without claiming file "
    "classification. Do not substitute a fresh Git diff, modify captured input "
    "or treat unread evidence as assessed. Report any remaining coverage gap."
)


def navigation_index(text: str, diff_text: str) -> bytes:
    """Derive a complete UTF-8 partition and a presentation-only permutation.

    The milestone renderer currently puts the authoritative diff last. Select
    only that exact terminal framing with the frozen diff's header sequence;
    earlier embedded examples cannot become a substitute authoritative region.
    Unknown framing remains wholly readable through source-order ranges.
    """
    captured = text.encode("utf-8")
    sections = _sections(captured, diff_text.encode("utf-8"))
    ranges = []
    for start, stop, kind, path in sections:
        while start < stop:
            end = min(start + _RANGE_BYTES, stop)
            # Each range can be decoded independently, including long lines.
            while end < stop and captured[end] & 0xC0 == 0x80:
                end -= 1
            ranges.append({"start": start, "end": end, "kind": kind, "path": path})
            start = end
    order = sorted(
        range(len(ranges)),
        key=lambda index: _READ_ORDER.index(str(ranges[index]["kind"])),
    )
    return (
        json.dumps(
            {
                "schema": "heddle.codex-input-navigation/v1",
                "bytes": len(captured),
                "sha256": hashlib.sha256(captured).hexdigest(),
                "classification": "terminal-authoritative-diff"
                if len(sections) > 1
                else "source-order-fallback",
                "ranges": ranges,
                "read_order": order,
            },
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("ascii")


def optional_report_locator(number: int) -> str:
    """The one-based manifest order determines every filename, never report data."""
    return f"report-{number}.json"


def optional_report_files(number: int, raw: bytes) -> Iterator[tuple[str, bytes]]:
    """Expose one report in independently readable pieces plus its own index.

    The locator lists the ordered pieces with their digests. A locator beyond
    the page limits is itself paged: it becomes the root of ``report_pieces``
    ranges over the same pieces, so every file stays within both limits.
    """
    for name, data, _ in private_report_files(number, raw):
        yield name, data


def private_report_files(number: int, raw: bytes) -> Iterator[tuple[str, bytes, str]]:
    """``optional_report_files`` with each file's kind: ``reports`` for a piece
    of the report body and ``INDEX_KIND`` for its locator and locator pages."""
    pieces = []
    for part, chunk in enumerate(_chunk_plan(raw, unicode_lines=True), start=1):
        name = f"report-{number}-{part}.txt"
        pieces.append({"path": name, "sha256": chunk.sha256})
        yield name, raw[chunk.start : chunk.end], "reports"
    locator = optional_report_locator(number)
    index = json.dumps({"pieces": pieces}, separators=(",", ":")).encode("ascii")
    if _fits(index):
        yield locator, index, INDEX_KIND
        return
    rows = [
        _row(
            collection="report_pieces",
            first=ordinal,
            last=ordinal,
            path=piece["path"],
            kind="piece",
            sha256=piece["sha256"],
        )
        for ordinal, piece in enumerate(pieces, start=1)
    ]
    pages: list[tuple[str, bytes, str]] = []
    root = _root_page({"report_pieces": rows}, f"report-{number}-index", pages)
    yield from ((name, data, INDEX_KIND) for name, data, _ in pages)
    yield locator, root, INDEX_KIND


def private_input_pages(
    collections: Iterable[tuple[str, Sequence[Any]]],
) -> tuple[tuple[str, bytes, str, str], ...]:
    """Plan bounded pages for ordered collections of JSON values.

    The root page, ``PRIVATE_INDEX``, comes first. Its ordered ``ranges`` cover
    each nonempty collection: ``first`` and ``last`` are one-based inclusive
    ordinals and ``path`` names a ``piece`` of values or a ``page`` of narrower
    ranges. Joining a collection's pieces in order yields one JSON value per
    line. A value too long for one piece spans consecutive pieces of its own.
    A sorted collection of short strings also labels each range with its
    ``lower`` and ``upper`` value for lookup by name. Every file stays within
    the chunk byte and line limits. Nothing is planned for empty collections.

    Each file carries its kind and then its label. A piece of values takes
    its collection's name as kind, and a page, or a piece of a collection
    describing other private files, is ``INDEX_KIND``. The label is the
    collection a piece or page serves, and ``INDEX_KIND`` for the root.
    """
    files: list[tuple[str, bytes, str]] = []
    pieces: dict[str, str] = {}
    tops: dict[str, list[_Row]] = {}
    for collection, values in collections:
        if not values:
            continue
        tops[collection] = _value_pieces(collection, values, files)
        kind = INDEX_KIND if collection in _METADATA_COLLECTIONS else collection
        pieces.update((str(row["path"]), kind) for row, _ in tops[collection])
    if not tops:
        return ()
    root = _root_page(tops, "index", files)
    return (
        (PRIVATE_INDEX, root, INDEX_KIND, INDEX_KIND),
        *(
            (name, data, pieces.get(name, INDEX_KIND), label)
            for name, data, label in files
        ),
    )


def private_input_digest(items: Iterable[tuple[str, str, bytes]]) -> str:
    """Bind the ordered logical name, kind and bytes of every private input.

    Each field is length-prefixed, so no boundary is ambiguous. A temporary
    location never takes part.
    """
    digest = hashlib.sha256(_PRIVATE_DOMAIN)
    for name, kind, data in items:
        for value in (name.encode("utf-8"), kind.encode("utf-8"), data):
            digest.update(len(value).to_bytes(8, "big") + value)
    return digest.hexdigest()


def diff_paths(diff_text: str) -> tuple[str, ...]:
    """The new-side path of every Git header whose quoting is unambiguous."""
    paths = (
        _header_path(match.group().decode("utf-8"))
        for match in _HEADERS.finditer(diff_text.encode("utf-8"))
    )
    return tuple(path for path in paths if path is not None)


_Row = tuple[Mapping[str, Any], bytes]


def _row(**fields: Any) -> _Row:
    return fields, _line(fields)


def _line(value: Any) -> bytes:
    # ASCII escaping keeps one value on one line for every reader.
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def _page(rows: Sequence[_Row]) -> bytes:
    return _PAGE_OPEN + b",\n".join(line for _, line in rows) + _PAGE_CLOSE


def _fits(data: bytes) -> bool:
    lines = data.count(b"\n") + (not data.endswith(b"\n"))
    return len(data) <= _CHUNK_BYTES and lines <= _CHUNK_LINES


def _value_pieces(
    collection: str, values: Sequence[Any], files: list[tuple[str, bytes, str]]
) -> list[_Row]:
    """Pack one serialized value per line into pieces, returning their ranges."""
    encoded = [_line(value) for value in values]
    labelled = (
        all(isinstance(value, str) for value in values)
        and all(len(line) <= _LABEL_BYTES for line in encoded)
        and all(left <= right for left, right in pairwise(values))
    )
    lines = [line + b"\n" for line in encoded]
    spans: list[tuple[int, int, bytes]] = []
    first = size = 0
    for index, line in enumerate(lines):
        if index > first and (
            size + len(line) > _CHUNK_BYTES or index - first == _CHUNK_LINES
        ):
            spans.append((first, index - 1, b"".join(lines[first:index])))
            first, size = index, 0
        if len(line) > _CHUNK_BYTES:
            spans.extend(
                (index, index, line[chunk.start : chunk.end])
                for chunk in _chunk_plan(line, unicode_lines=True)
            )
            first, size = index + 1, 0
            continue
        size += len(line)
    if first < len(lines):
        spans.append((first, len(lines) - 1, b"".join(lines[first:])))
    rows = []
    for number, (start, end, data) in enumerate(spans, start=1):
        name = f"{collection}-{number}.txt"
        files.append((name, data, collection))
        labels = {"lower": values[start], "upper": values[end]} if labelled else {}
        rows.append(
            _row(
                collection=collection,
                first=start + 1,
                last=end + 1,
                path=name,
                kind="piece",
                **labels,
            )
        )
    return rows


def _root_page(
    collections: Mapping[str, list[_Row]],
    prefix: str,
    files: list[tuple[str, bytes, str]],
) -> bytes:
    """The page holding every collection's top ranges, deepening the longest
    collection by one level of pages until the root fits."""
    tops = dict(collections)
    levels = dict.fromkeys(tops, 0)
    while not _fits(root := _page([row for rows in tops.values() for row in rows])):
        collection = max(tops, key=lambda name: len(tops[name]))
        if len(tops[collection]) == 1:
            raise ValueError(f"a {collection} range exceeds the page limits")
        levels[collection] += 1
        tops[collection] = _group(
            tops[collection], f"{prefix}-{collection}-{levels[collection]}", files
        )
    return root


def _group(
    rows: list[_Row], prefix: str, files: list[tuple[str, bytes, str]]
) -> list[_Row]:
    """Pack consecutive ranges into pages, returning one range per page.

    Each page is labelled with the collection its ranges cover.
    """
    parents: list[_Row] = []
    start = 0
    while start < len(rows):
        size = len(_PAGE_OPEN) + len(rows[start][1]) + len(_PAGE_CLOSE)
        end = start + 1
        while end < len(rows):
            grown = size + 2 + len(rows[end][1])
            if grown > _CHUNK_BYTES or end - start + 3 > _CHUNK_LINES:
                break
            size, end = grown, end + 1
        name = f"{prefix}-{len(parents) + 1}.json"
        head, tail = rows[start][0], rows[end - 1][0]
        files.append((name, _page(rows[start:end]), str(head["collection"])))
        labels = (
            {"lower": head["lower"], "upper": tail["upper"]} if "lower" in head else {}
        )
        parents.append(
            _row(
                collection=head["collection"],
                first=head["first"],
                last=tail["last"],
                path=name,
                kind="page",
                **labels,
            )
        )
        start = end
    return parents


def bind_optional_root(
    text: str, offset: int, directory: PurePath, checkout: PurePath
) -> str:
    """Bind only the reserved JSON span, keeping character and byte counts."""
    reserved = json.dumps(OPTIONAL_ROOT)
    if not text.startswith(reserved, offset):
        raise ValueError("the prepared report directory binding is missing")
    # Keep ordinary paths absolute. A checkout or a custom plans root can
    # expand far beyond the reservation under ASCII JSON escaping. The last
    # form contains only reviews/<generated attempt>/reports.
    workspace = directory.parents[2]
    for base, label in (
        (None, ""),
        (checkout, "Resolve root from the checkout root containing .heddle.yaml."),
        (
            workspace,
            "Resolve root from this feature's workspace containing state.yaml.",
        ),
    ):
        if base is not None and not directory.is_relative_to(base):
            continue
        path = directory if base is None else directory.relative_to(base)
        # Escape agy's framing characters even in a checkout directory name.
        root = json.dumps(str(path), ensure_ascii=True).replace("<", r"\u003c")
        if label:
            root += ', "root_base": ' + json.dumps(label)
        if len(root) <= len(reserved):
            return (
                text[:offset]
                + root.ljust(len(reserved))
                + text[offset + len(reserved) :]
            )
    raise ValueError("the generated report locator exceeds the reserved space")


def _sections(captured: bytes, diff: bytes) -> list[tuple[int, int, str, str | None]]:
    fallback: list[tuple[int, int, str, str | None]] = [
        (0, len(captured), "context", None)
    ]
    marker = captured.rfind(_BEGIN_DIFF)
    if marker < 0 or not captured.endswith(_END_DIFF):
        return fallback
    start, end = marker + len(_BEGIN_DIFF), len(captured) - len(_END_DIFF)
    body = captured[start:end]
    headers = list(_HEADERS.finditer(body))
    expected = [match.group() for match in _HEADERS.finditer(diff)]
    if (
        not headers
        or headers[0].start() != 0
        or [match.group() for match in headers] != expected
    ):
        return fallback
    sections: list[tuple[int, int, str, str | None]] = [(0, start, "context", None)]
    for index, header in enumerate(headers):
        stop = headers[index + 1].start() if index + 1 < len(headers) else len(body)
        path = _header_path(header.group().decode("utf-8"))
        sections.append((start + header.start(), start + stop, _kind(path), path))
    # The closing delimiter is context, not an unaccounted trailing byte slice.
    sections.append((end, len(captured), "context", None))
    return sections


def _header_path(header: str) -> str | None:
    """Label unambiguous Git paths; exotic C/octal quoting stays unclassified."""
    body = header.removeprefix("diff --git ").rstrip("\r")
    if body.startswith('"'):
        try:
            decoder = json.JSONDecoder()
            left, consumed = decoder.raw_decode(body)
            right, consumed_right = decoder.raw_decode(body[consumed:].lstrip())
            if body[consumed:].lstrip()[consumed_right:].strip():
                return None
        except ValueError:
            return None
    elif body.startswith("a/") and body.count(" b/") == 1:
        left, right = body.split(" b/", 1)
        right = "b/" + right
    else:
        return None
    if (
        not isinstance(left, str)
        or not isinstance(right, str)
        or not left.startswith("a/")
        or not right.startswith("b/")
    ):
        return None
    return right[2:]


def _kind(path: str | None) -> str:
    if path is None:
        return "unclassified"
    parts = PurePosixPath(path).parts
    if parts and parts[0] == "docs" and "evidence" in parts:
        return "evidence"
    if any(part in {"test", "tests", "__tests__"} for part in parts):
        return "tests"
    if (parts and parts[0] == "docs") or PurePosixPath(path).suffix in {
        ".md",
        ".rst",
        ".txt",
    }:
        return "guidance"
    return "implementation"


@dataclass(frozen=True)
class CaptureChunk:
    """One chunk of a chunked capture: a half-open UTF-8 byte range and the
    SHA-256 of exactly those bytes."""

    start: int
    end: int
    sha256: str


@dataclass(frozen=True)
class CaptureRoute:
    """How an assembled Antigravity capture is delivered, decided once.

    ``size`` is the capture's UTF-8 byte count and ``ceiling`` is None when
    chunked delivery has no hard upper cap. Only a ``chunked`` route has
    chunks; they partition the capture in order, each starting and ending on
    a character boundary.
    """

    kind: Literal["inline", "chunked", "refused"]
    size: int
    ceiling: int | None = None
    chunks: tuple[CaptureChunk, ...] = ()


def route_antigravity_capture(capture: str) -> CaptureRoute:
    """Route one assembled capture: inline or whole-readable chunks.

    Captures within ``ANTIGRAVITY_INLINE_LIMIT`` that agy delivers verbatim go
    inline. Larger captures—and content agy would alter inline (a stripped
    code point or a wrapper tag)—are delivered as bounded chunks with no hard
    size ceiling, because ``read_file`` returns file bytes unaltered.
    """
    raw = capture.encode("utf-8")
    size = len(raw)
    if size <= ANTIGRAVITY_INLINE_LIMIT and not _altered_inline(capture):
        return CaptureRoute("inline", size, ANTIGRAVITY_CEILING)
    return CaptureRoute("chunked", size, ANTIGRAVITY_CEILING, _chunk_plan(raw))


def _altered_inline(capture: str) -> bool:
    if _WRAPPER_TAG.search(capture):
        return True
    for char in set(capture):
        category = unicodedata.category(char)
        if category in _STRIPPED_CATEGORIES or (
            category == "Cc" and char not in _KEPT_CONTROLS
        ):
            return True
    return False


def _chunk_plan(raw: bytes, *, unicode_lines: bool = False) -> tuple[CaptureChunk, ...]:
    """Partition UTF-8 bytes into chunks of at most the chunk limits.

    Lines end at LF, or with ``unicode_lines`` at every str.splitlines boundary.
    """
    chunks = []
    start = 0
    while start < len(raw):
        end = _chunk_end(raw, start, unicode_lines=unicode_lines)
        chunks.append(
            CaptureChunk(start, end, hashlib.sha256(raw[start:end]).hexdigest())
        )
        start = end
    return tuple(chunks)


def _chunk_end(raw: bytes, start: int, *, unicode_lines: bool) -> int:
    """The end of the chunk starting at ``start``, within both read limits.

    Lines are counted at LF by bytes operations, without a per-line loop. With
    ``unicode_lines``, only text holding another boundary where it could move
    the end is counted line by line at every boundary.
    """
    limit = min(start + _CHUNK_BYTES, len(raw))
    # The remainder after the last line the line limit allows, if any.
    rest = raw[start:limit].split(b"\n", _CHUNK_LINES)
    full = len(rest) > _CHUNK_LINES
    if unicode_lines and _OTHER_BREAKS.search(
        raw, start, limit - len(rest[-1]) if full else limit
    ):
        return _unicode_chunk_end(raw, start, limit)
    if full:
        # The line limit comes first: end after the last line it allows.
        return limit - len(rest[-1])
    if limit == len(raw):
        return limit
    # End after the last whole line in the window. A line longer than a
    # chunk is cut at a character boundary instead.
    last = raw.rfind(b"\n", start, limit)
    return last + 1 if last >= 0 else _character_start(raw, limit)


def _unicode_chunk_end(raw: bytes, start: int, limit: int) -> int:
    """``_chunk_end`` counting a line at every str.splitlines boundary."""
    last = -1
    for count, match in enumerate(_LINE_BREAKS.finditer(raw, start, limit), start=1):
        last = match.end()
        if count == _CHUNK_LINES:
            return last
    if limit == len(raw):
        return limit
    return last if last >= 0 else _character_start(raw, limit)


def _character_start(raw: bytes, end: int) -> int:
    """The nearest UTF-8 character boundary at or before ``end``."""
    while raw[end] & 0xC0 == 0x80:
        end -= 1
    return end

"""Independent, read-only consumer for the agreed private page format.

Usable with a virtual file mapping, an observed directory, or the provider
double outside the installed wheel. Only the chosen branches are opened.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def manifest(text: str) -> dict:
    marker = "===== BEGIN GATE RUNTIME MANIFEST =====\n"
    _, found, rest = text.partition(marker)
    assert found, "FAIL missing gate runtime manifest"
    data, end = json.JSONDecoder().raw_decode(rest)
    assert rest[end:].startswith("\n===== END GATE RUNTIME MANIFEST =====")
    return data


HISTORY_MARKERS = tuple(
    f"===== BEGIN {name} =====\n"
    for name in (
        "DISPOSITION RERUN LEDGER",
        "ADJUDICATED DECISION GROUND",
        "COMPACT REVIEW HISTORY",
    )
)


def history_marker(text):
    """Assigned history begins with JSON. First rounds and flat reruns do not."""
    return next((marker for marker in HISTORY_MARKERS if marker + "{" in text), None)


def compact_history(text):
    marker = history_marker(text)
    assert marker, "FAIL missing prior review history and verification targets"
    return json.JSONDecoder().raw_decode(text.split(marker, 1)[1])[0]


def private_root(text: str, checkout: Path, workspace: Path) -> Path | None:
    data = manifest(text)
    assert "private_inputs" in data, "FAIL missing private input declaration"
    ref = data["private_inputs"]
    if ref is None:
        return None
    root = Path(ref["root"])
    base = ref.get("root_base")
    if base:
        assert not root.is_absolute()
        if "checkout root" in base:
            root = checkout / root
        else:
            assert "feature's workspace" in base
            root = workspace / root
    assert root.is_absolute() and root.resolve(strict=True) == root
    assert root.is_relative_to(workspace.resolve() / "reviews")
    return root


def read_private(files, path):
    assert (
        isinstance(path, str)
        and Path(path).name == path
        and path not in {"", ".", ".."}
    )
    if isinstance(files, Path):
        source = files / path
        assert not source.is_symlink() and source.is_file()
        body = source.read_bytes()
    else:
        body = files[path]
    assert len(body) <= 36_864 and len(body.decode("utf-8").splitlines()) <= 600
    return body


def ranges(files, index, collection, *, ordinal=None, name=None):
    """Return matching leaf descriptors without expanding other ranges."""
    assert ordinal is None or name is None
    leaves = []
    visited = set()

    def descend(path):
        assert path not in visited, f"FAIL repeated page {path}"
        visited.add(path)
        page = json.loads(read_private(files, path))
        for row in page["ranges"]:
            if row["collection"] != collection:
                continue
            assert 0 < row["first"] <= row["last"]
            if ordinal is not None and not row["first"] <= ordinal <= row["last"]:
                continue
            if name is not None and not row["lower"] <= name <= row["upper"]:
                continue
            if row["kind"] == "page":
                descend(row["path"])
            else:
                assert row["kind"] == "piece"
                leaves.append(row)

    descend(index)
    return leaves


def items(files, index, collection, *, ordinal=None, name=None):
    leaves = ranges(files, index, collection, ordinal=ordinal, name=name)
    if not leaves:
        return []
    raw = b"".join(read_private(files, row["path"]) for row in leaves)
    assert raw.endswith(b"\n")
    rows = [json.loads(line) for line in raw[:-1].split(b"\n")]
    assert len(rows) == leaves[-1]["last"] - leaves[0]["first"] + 1
    if ordinal is not None:
        return [rows[ordinal - leaves[0]["first"]]]
    if name is not None:
        return [row for row in rows if row == name]
    return rows


def report_parts(files, entry):
    directory = json.loads(read_private(files, entry["locator"]))
    if "pieces" in directory:
        return [piece["path"] for piece in directory["pieces"]]
    return [row["path"] for row in ranges(files, entry["locator"], "report_pieces")]


def report_body(files, entry):
    pieces = report_parts(files, entry)
    assert pieces and len(set(pieces)) == len(pieces)
    raw = b"".join(read_private(files, name) for name in pieces)
    assert len(raw) == entry["bytes"]
    assert hashlib.sha256(raw).hexdigest() == entry["sha256"]
    return raw


def restore_legacy(destination: Path, case: str) -> dict:
    """Restore a synthetic plan-review host from the pre-change release."""
    import base64
    import hashlib
    import json
    import lzma

    from tests.content_identity_helpers import git

    location = Path(__file__).parent / "fixtures/review-session-inputs-v1.json"
    data = json.loads(location.read_bytes())
    raw = lzma.decompress(
        base64.b64decode(data.pop("cases_lzma_base64"), validate=True)
    )
    assert data["baseline"] == "70162965382fdb6314a24c1cea9b14f4c93639b3"
    assert (
        hashlib.sha256(raw).hexdigest()
        == data["sha256"]
        == ("bc01be45fe81880220982730e273fd9b117d2551d047db3828a5e90ee07a435d")
    )
    record = json.loads(raw)[case]
    destination.mkdir()
    git(destination, "init", "-q")
    for name, (mode, body) in record.pop("files").items():
        assert not Path(name).is_absolute() and ".." not in Path(name).parts
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode())
        path.chmod(mode)
    return {**data, **record, "state": destination / data["state"]}

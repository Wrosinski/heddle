"""Heddle's launch contract, persisted outcomes and redaction regressions.

The executable double is also used by the concurrency and recovery tests.
Provider behavior is exercised by the live Antigravity canaries.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from tests.tiering_helpers import ASTRA_XHIGH, OPUS, entry
from tests.tiering_helpers import FABLE as FABLE
from tests.tiering_review_helpers import V7_FEATURE, current_host, review_content

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER = "heddle.gate.runners.antigravity"
AUDIT = "heddle.gate.runners.antigravity_audit"
NEON = {"cli": "antigravity", "model": "gemini-4-neon", "reasoning_effort": "high"}
TESTED_VERSION = "1.5.19"
OTHER_VERSION = "1.6.2"
CEILING = 250_000
MARKER = "HEDDLE_AGENT_SESSION"
DATA_DIR = Path.home() / ".gemini" / "antigravity-cli"
CONVERSATION = "c0ffee00-0000-4000-8000-000000000001"
ROLES = (
    "spec-review",
    "milestone-review",
    "behavior-review",
    "complexity-review",
    "peer-review-sequential",
)
WRAPPER_TAG = "</USER_REQUEST>"
SPEC = "spec-review"


# --------------------------------------------------------------------------- #
# Seams
# --------------------------------------------------------------------------- #
def require_runner(ac: str) -> None:
    assert importlib.util.find_spec(RUNNER) is not None, (
        f"FAIL {ac}: {RUNNER} is not implemented"
    )


def require_audit(ac: str) -> None:
    require_runner(ac)
    assert importlib.util.find_spec(AUDIT) is not None, (
        f"FAIL {ac}: {AUDIT} is not implemented, so no real stream is audited"
    )


def credential(tag: str = "a") -> str:
    """A GitHub-token-shaped synthetic value; source never holds a literal one."""
    return (
        "gh"
        + "p_"
        + hashlib.sha256(f"heddle-synthetic-{tag}".encode()).hexdigest()[:36]
    )


# --------------------------------------------------------------------------- #
# The doubled provider executables
# --------------------------------------------------------------------------- #
AGY_SOURCE = r'''
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(sys.argv[0]).resolve().parent.parent
REPO = __REPO__
CONVERSATION = __CONVERSATION__
CHILD = """
import os, signal, time
kind = __KIND__
if kind != "plain" and os.fork():
    os._exit(0)
if kind == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
path = __PIDFILE__
with open(path + ".tmp", "w") as handle:
    handle.write(str(os.getpid()))
os.replace(path + ".tmp", path)
time.sleep(30)
"""


def load(name, default):
    path = ROOT / name
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def append(name, row):
    with open(ROOT / name, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")


def start_time(pid):
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
        return int(text.rsplit(")", 1)[1].split()[19])
    except (OSError, IndexError, ValueError):
        return None


def emit(value):
    line = value if isinstance(value, str) else json.dumps(value)
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


SCENARIO = load("scenario.json", {})
argv = sys.argv[1:]
if argv == ["--version"]:
    version = SCENARIO.get("version", "1.5.19")
    append("versions.jsonl", {"pid": os.getpid(), "version": version})
    if version is None:
        sys.stderr.write("agy: version information is unavailable\n")
        sys.exit(2)
    print(version)
    sys.exit(0)


def flag(name):
    if name not in argv:
        return None
    index = argv.index(name)
    return argv[index + 1] if index + 1 < len(argv) else None


MODEL = flag("--model")
CWD = os.getcwd()
GEMINI = os.path.join(os.path.expanduser("~"), ".gemini")
raw = sys.stdin.buffer.read()
events, stdin_errors = [], []
for line in raw.splitlines():
    if line.strip():
        try:
            events.append(json.loads(line))
        except ValueError as error:
            stdin_errors.append(str(error))
texts = [
    event["message"]["content"]
    for event in events
    if isinstance(event, dict)
    and event.get("event") == "user"
    and isinstance(event.get("message"), dict)
    and isinstance(event["message"].get("content"), str)
]
wrapped = [15 + len(text.encode("utf-8")) + 400 for text in texts]
PATHLIKE = re.compile(r"[\w.@+~/-]*/[\w.@+~/-]+")
observed = {}
# Each absolute path token opened exactly as written (no normalization), as a
# reviewer's read_file call would, mapped to the real file it reached then.
opened = {}


def open_as_written(token):
    if not os.path.isabs(token) or token in opened:
        return
    if os.path.abspath(token).startswith(GEMINI):
        return
    try:
        real = os.path.realpath(token)
        if real.startswith(GEMINI) or not os.path.isfile(token):
            return
        with open(token, "rb") as handle:
            handle.read(1)
    except OSError:
        return
    opened[token] = real


def visit(text, base, depth):
    for token in PATHLIKE.findall(text):
        open_as_written(token.rstrip(".,:;"))
        token = os.path.expanduser(token.rstrip(".,:;"))
        options = [token] if os.path.isabs(token) else [
            os.path.join(CWD, token),
            os.path.join(base, token),
        ]
        for option in options:
            absolute = os.path.abspath(option)
            # Never touch agy's own data directory.
            if absolute.startswith(GEMINI):
                continue
            absolute = os.path.realpath(absolute)
            if absolute in observed or not os.path.isfile(absolute):
                continue
            if os.path.getsize(absolute) > 4_000_000:
                continue
            with open(absolute, "rb") as handle:
                data = handle.read()
            observed[absolute] = data
            if depth < 2:
                text = data.decode("utf-8", "replace")
                visit(text, os.path.dirname(absolute), depth + 1)


for text in texts:
    visit(text, CWD, 1)
digests = {path: hashlib.sha256(data).hexdigest() for path, data in observed.items()}
index_path, chunks = None, []
for path, data in observed.items():
    text = data.decode("utf-8", "replace")
    found, taken = [], {}
    for other, digest in sorted(digests.items()):
        if other == path or digest not in text:
            continue
        # Byte-identical files share a digest: each takes its own occurrence,
        # so identical chunks keep their places in the index's order.
        at = text.find(digest, taken.get(digest, -1) + 1)
        taken[digest] = at = at if at >= 0 else text.find(digest)
        found.append((at, other))
    found.sort()
    if len(found) > len(chunks):
        index_path, chunks = path, [other for _, other in found]
schema_path = flag("--json-schema")
schema_text = None
if schema_path and os.path.isfile(schema_path):
    with open(schema_path, encoding="utf-8") as handle:
        schema_text = handle.read()
try:
    ROLE = json.loads(schema_text)["properties"]["role"]["enum"][0]
except (TypeError, ValueError, KeyError, IndexError):
    ROLE = None
baseline = set(load("baseline-env.json", []))
append(
    "launches.jsonl",
    {
        "pid": os.getpid(),
        "ppid": os.getppid(),
        "start": start_time(os.getpid()),
        "argv": argv,
        "cwd": CWD,
        "marker": os.environ.get("HEDDLE_AGENT_SESSION"),
        "env": {
            name: hashlib.sha256(value.encode("utf-8", "surrogateescape")).hexdigest()
            for name, value in os.environ.items()
            if name not in baseline
        },
        "role": ROLE,
        "stdin": base64.b64encode(raw).decode("ascii"),
        "stdin_errors": stdin_errors,
        "events": [event.get("event") for event in events if isinstance(event, dict)],
        "contents": texts,
        "wrapped": wrapped,
        "refused": any(size > 192_000 for size in wrapped),
        "files": {
            path: base64.b64encode(data).decode("ascii")
            for path, data in observed.items()
        },
        "index": index_path,
        "chunks": chunks,
        "opened": opened,
        "schema": schema_text,
    },
)
if any(size > 192_000 for size in wrapped):
    emit("error: the user message exceeds 192000 bytes")
    sys.exit(1)

reviews = SCENARIO.get("reviews", {})
plan = SCENARIO.get("roles", {}).get(ROLE) or SCENARIO.get("ops", [])
exit_code = 0
step_index = 0


def expand(value):
    if value == "$MODEL":
        return MODEL
    if value == "$CWD":
        return CWD
    if value == "$REVIEW":
        return reviews.get(ROLE)
    if isinstance(value, dict):
        return {key: expand(item) for key, item in value.items()}
    if isinstance(value, list):
        return [expand(item) for item in value]
    return value


def step(update):
    global step_index
    body = {"conversation_id": CONVERSATION, "step_index": step_index, "state": "DONE"}
    body.update(update)
    step_index += 1
    emit({"event": "step_update", "step_update": body})


def tool(name, parameters, output=None, **extra):
    info = {"name": name, "parameters": parameters}
    if output is not None:
        info["output"] = output
    step({"step_type": "tool", "tool_name": name, "tool_info": info, **extra})


def spawn(kind):
    pidfile = str(ROOT / f"child-{os.getpid()}-{kind}-{time.monotonic_ns()}.pid")
    code = (
        CHILD.replace("__KIND__", repr(kind)).replace("__PIDFILE__", repr(pidfile))
    )
    subprocess.Popen(
        [sys.executable, "-c", code],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=kind != "plain",
        close_fds=True,
    )
    deadline = time.monotonic() + 10
    while not os.path.exists(pidfile):
        if time.monotonic() > deadline:
            raise SystemExit("a tokened child did not start")
        time.sleep(0.005)
    with open(pidfile) as handle:
        pid = int(handle.read())
    append(
        "children.jsonl",
        {
            "launch": os.getpid(),
            "role": ROLE,
            "kind": kind,
            "pid": pid,
            "start": start_time(pid),
        },
    )


def attempt(spec):
    environment = dict(os.environ)
    environment["PYTHONPATH"] = REPO
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(
        [sys.executable, "-m", "heddle", *spec["argv"]],
        cwd=spec["copy"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    try:
        code = json.loads(done.stdout)["error"]["code"]
    except (ValueError, KeyError, TypeError):
        code = None
    append(
        "attempts.jsonl",
        {
            "launch": os.getpid(),
            "argv": spec["argv"],
            "exit": done.returncode,
            "code": code,
            "marker": os.environ.get("HEDDLE_AGENT_SESSION"),
        },
    )
    output = (
        "Created At: 2026-01-01T00:00:00Z\nCompleted At: 2026-01-01T00:00:01Z\n"
        f"Command exited with code {done.returncode}.\n\nCommand output:\n"
        + (done.stdout + done.stderr).replace("\n", "\r\n")
    )
    tool(
        "run_command",
        {"CommandLine": "heddle " + " ".join(spec["argv"]), "Cwd": spec["copy"]},
        output,
    )


for op in plan:
    name = next(iter(op)) if isinstance(op, dict) and len(op) == 1 else None
    if name is None or not name.startswith("$"):
        emit(expand(op))
        continue
    value = op[name]
    if name == "$step":
        step(expand(value))
    elif name == "$tool":
        tool(
            value["name"],
            expand(value["parameters"]),
            expand(value.get("output")),
            **expand(value.get("extra", {})),
        )
    elif name == "$read_chunks":
        targets = {"all": chunks, "all-but-last": chunks[:-1]}.get(value, [])
        for path in targets:
            data = observed[path]
            lines = data.count(b"\n") + (0 if data.endswith(b"\n") else 1)
            tool("read_file", {"Path": path}, f"{lines} lines, {len(data)} bytes")
    elif name == "$raw":
        emit(value)
    elif name == "$oversize":
        filler = "x" * (1 << 20)
        for _ in range(value // (1 << 20) + 1):
            emit(filler)
    elif name == "$children":
        for kind in value:
            spawn(kind)
    elif name == "$hold":
        append("holding.jsonl", {"launch": os.getpid(), "role": ROLE})
        deadline = time.monotonic() + 60
        while not (ROOT / value).exists() and time.monotonic() < deadline:
            time.sleep(0.01)
    elif name == "$heddle":
        attempt(value)
    elif name == "$alter_chunk":
        # Change one ASCII letter's case in a delivered chunk after it was read.
        target = chunks[value]
        os.chmod(target, os.stat(target).st_mode | 0o200)
        with open(target, "rb") as handle:
            data = bytearray(handle.read())
        position = next(i for i, byte in enumerate(data) if 97 <= byte <= 122)
        data[position] -= 32
        with open(target, "wb") as handle:
            handle.write(bytes(data))
        append("altered.jsonl", {"launch": os.getpid(), "chunk": value, "path": target})
    elif name == "$alter_schema":
        # Append a newline to the launch's schema file while the run goes on.
        os.chmod(schema_path, os.stat(schema_path).st_mode | 0o200)
        with open(schema_path, "ab") as handle:
            handle.write(b"\n")
        append("altered.jsonl", {"launch": os.getpid(), "schema": schema_path})
    elif name == "$write":
        target = Path(CWD, value["path"])
        text = target.read_text(encoding="utf-8")
        assert text.count(value["old"]) == 1, "double: the write target is ambiguous"
        target.write_text(text.replace(value["old"], value["new"]), encoding="utf-8")
        append("writes.jsonl", {"launch": os.getpid(), "path": str(target)})
        parameters = {
            "TargetFile": str(target),
            "TargetContent": value["old"],
            "ReplacementContent": value["new"],
            "AllowMultiple": False,
        }
        tool("replace_file_content", parameters, "Edited 1 occurrence.")
    elif name == "$exit":
        exit_code = value
    elif name == "$result":
        body = {
            "conversation_id": CONVERSATION,
            "status": "SUCCESS",
            "response": "",
            "duration_seconds": 1.0,
            "num_turns": 1,
            "usage": {
                "input_tokens": 1000,
                "output_tokens": 200,
                "thinking_tokens": 100,
                "cache_read_tokens": 0,
                "total_tokens": 1300,
            },
        }
        body.update(expand(value))
        emit({"event": "result", "result": body})
sys.exit(exit_code)
'''

CLAUDE_SOURCE = r"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(sys.argv[0]).resolve().parent.parent
argv = sys.argv[1:]
input_bytes = len(sys.stdin.buffer.read())
try:
    schema = json.loads(argv[argv.index("--json-schema") + 1])
    role = schema["properties"]["role"]["enum"][0]
except (ValueError, KeyError, IndexError, TypeError):
    role = "spec-review"
with open(ROOT / "claude.jsonl", "a", encoding="utf-8") as handle:
    call = {"pid": os.getpid(), "role": role, "input_bytes": input_bytes}
    handle.write(json.dumps(call) + "\n")
review = json.loads((ROOT / "reviews.json").read_text(encoding="utf-8"))[role]
print(json.dumps({
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "structured_output": review,
}))
"""


@dataclass
class Agy:
    """The doubled ``agy`` (and a Claude sibling) with its observation logs."""

    root: Path
    reviews: dict

    def scenario(
        self,
        ops: list | None = None,
        *,
        roles: dict[str, list] | None = None,
        version: str | None = TESTED_VERSION,
        reviews: dict | None = None,
    ) -> None:
        value = {
            "ops": clean_stream() if ops is None else ops,
            "roles": roles or {},
            "version": version,
            "reviews": reviews or self.reviews,
        }
        (self.root / "scenario.json").write_text(json.dumps(value), encoding="utf-8")

    def rows(self, name: str) -> list[dict]:
        path = self.root / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines() if line]

    def launches(self) -> list[dict]:
        return self.rows("launches.jsonl")

    def claude_calls(self) -> list[dict]:
        return self.rows("claude.jsonl")

    def children(self) -> list[dict]:
        return self.rows("children.jsonl")

    def release(self, name: str = "release") -> None:
        (self.root / name).touch()

    def prepared(self) -> list[dict]:
        return self.rows("prepared.jsonl")

    def wait_for(self, name: str, count: int = 1, timeout: float = 20.0) -> list[dict]:
        deadline = time.monotonic() + timeout
        while len(self.rows(name)) < count:
            assert time.monotonic() < deadline, f"fixture: {name} never reached {count}"
            time.sleep(0.01)
        return self.rows(name)


def _executable(path: Path, source: str) -> None:
    path.write_text(f"#!{sys.executable}\n{source}", encoding="utf-8")
    path.chmod(0o755)


def fast_gate_args(monkeypatch, *, timeout: float = 20, inactivity: float = 20) -> None:
    """Short monitor polling for every gate the run builds (fork workers inherit)."""
    from heddle.gate import cli

    original = cli.GateArgs

    def fast(*args, **kwargs):
        value = original(*args, **kwargs)
        value.poll_seconds = 0.02
        value.term_grace_seconds = 0.2
        value.timeout_seconds = timeout
        value.inactivity_timeout_seconds = inactivity
        return value

    monkeypatch.setattr(cli, "GateArgs", fast)


def frozen_route(prepared) -> dict | None:
    """The frozen route preparation sets, as plain data (fork-safe).

    The only reader of the route seam: ``PreparedGateRun.antigravity_route``
    with ``.kind``, ``.size``, ``.ceiling`` and ``.chunks`` (each ``.start``,
    ``.end``, ``.sha256``), so a rename is one edit here.
    """
    route = getattr(prepared, "antigravity_route", None)
    if route is None:
        return None
    return {
        "kind": route.kind,
        "size": route.size,
        "ceiling": route.ceiling,
        "chunks": [[chunk.start, chunk.end, chunk.sha256] for chunk in route.chunks],
    }


def observe_prepared(monkeypatch, root: Path) -> None:
    """Record each prepared run's frozen capture at the engine seam, fork-safe."""
    from heddle.gate import entry as gate_entry

    original = gate_entry.run_gate_for_runtime

    def observed(gate_type, context, **kwargs):
        prepared = context.prepared_run
        contract = prepared.output_contract
        row = {
            "gate": gate_type.name,
            "cli": prepared.invocation.exec_config.cli,
            "slot": prepared.reviewer_slot,
            "assignment": prepared.assignment_id,
            "execution": {
                "cli": prepared.invocation.exec_config.cli,
                "model": prepared.invocation.exec_config.model,
                "reasoning_effort": prepared.invocation.exec_config.reasoning_effort,
            },
            "input_hash": prepared.input_hash,
            "review_basis_hash": prepared.review_basis_hash,
            "capture": prepared.transport.stdin,
            "system": prepared.transport.system,
            "route": frozen_route(prepared),
            "schema": contract.schema_json if contract is not None else None,
        }
        with (root / "prepared.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
        return original(gate_type, context, **kwargs)

    monkeypatch.setattr(gate_entry, "run_gate_for_runtime", observed)


REAPER = ("heddle.io.process", "reap_token")


def observe_reaping(monkeypatch, root: Path) -> None:
    """Record the SHA-256 of every token handed to the reaper, never the token.

    The reaper is the plan's ``reap_token(token)`` in ``heddle.io.process``
    (named in ``REAPER``, the only reference). Modules that imported it by
    name are patched too. Absent today, so nothing is recorded yet.
    """
    import importlib

    module_name, attribute = REAPER
    module = importlib.import_module(module_name)
    original = getattr(module, attribute, None)
    if original is None:
        return

    def observed(token, *args, **kwargs):
        value = token.decode() if isinstance(token, bytes) else str(token)
        digest = hashlib.sha256(value.encode("utf-8", "surrogateescape")).hexdigest()
        with (root / "reaps.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"pid": os.getpid(), "sha256": digest}) + "\n")
        return original(token, *args, **kwargs)

    for name, loaded in list(sys.modules.items()):
        if name.startswith("heddle") and getattr(loaded, attribute, None) is original:
            monkeypatch.setattr(loaded, attribute, observed)


def install_agy(tmp_path: Path, monkeypatch, **gate_args) -> Agy:
    """Put the doubled ``agy`` and ``claude`` first on PATH; record the baseline env."""
    root = tmp_path / "agy-double"
    (root / "bin").mkdir(parents=True)
    source = AGY_SOURCE.replace("__REPO__", repr(str(REPO_ROOT))).replace(
        "__CONVERSATION__", repr(CONVERSATION)
    )
    _executable(root / "bin" / "agy", source)
    _executable(root / "bin" / "claude", CLAUDE_SOURCE)
    reviews = {role: review_content(role) for role in ROLES}
    (root / "reviews.json").write_text(json.dumps(reviews), encoding="utf-8")
    monkeypatch.setenv("PATH", f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv(MARKER, raising=False)
    monkeypatch.delenv("AGY_CLI_AUTO_COMPACT_OVERRIDE", raising=False)
    (root / "baseline-env.json").write_text(json.dumps(sorted(os.environ)))
    fast_gate_args(monkeypatch, **gate_args)
    observe_prepared(monkeypatch, root)
    observe_reaping(monkeypatch, root)
    agy = Agy(root, reviews)
    agy.scenario()
    return agy


# --------------------------------------------------------------------------- #
# Synthetic streams
# --------------------------------------------------------------------------- #
TOOLS = [
    "read_file",
    "grep_search",
    "find_by_name",
    "list_dir",
    "run_command",
    "send_command_input",
    "manage_task",
]
ABSENT = object()
READ_ALL = {"$read_chunks": "all"}
READ_ALL_BUT_LAST = {"$read_chunks": "all-but-last"}


def init_event(model: object = "$MODEL") -> dict:
    body = {
        "model": model,
        "cwd": "$CWD",
        "tools": TOOLS,
        "permission_mode": "always-proceed",
    }
    if model is ABSENT:
        body.pop("model")
    return {"event": "init", "conversation_id": CONVERSATION, "init": body}


def result_event(**fields) -> dict:
    body: dict = {"structured_output": "$REVIEW", "response": "Review complete."}
    body.update(fields)
    return {
        "$result": {key: value for key, value in body.items() if value is not ABSENT}
    }


def tool_step(name: str, parameters: dict, output: str | None = None, **extra) -> dict:
    spec: dict = {"name": name, "parameters": parameters}
    if output is not None:
        spec["output"] = output
    if extra:
        spec["extra"] = extra
    return {"$tool": spec}


def clean_stream(*middle, result: dict | None = None, head=None, reads=READ_ALL):
    return [
        *(head if head is not None else [init_event()]),
        {"$step": {"step_type": "user_input"}},
        reads,
        *middle,
        {"$step": {"step_type": "finish"}},
        result if result is not None else result_event(),
    ]


def shell_output(text: str, code: int = 0) -> str:
    return (
        "Created At: 2026-01-01T00:00:00Z\nCompleted At: 2026-01-01T00:00:01Z\n"
        f"Command exited with code {code}.\n\nCommand output:\n"
        + text.replace("\n", "\r\n")
    )


# --------------------------------------------------------------------------- #
# Hosts and runs
# --------------------------------------------------------------------------- #
def spec_host(tmp_path, monkeypatch, *, secondary=None, prompt: str | None = None):
    """A spec-review host whose primary slot is the Antigravity reviewer."""
    host, state_path = current_host(
        tmp_path,
        monkeypatch,
        stage="spec-review",
        overrides={"spec-review": entry(SPEC, primary=NEON, secondary=secondary)},
    )
    if prompt is not None:
        write_prompt(host, prompt)
    return host, state_path


def write_prompt(host: Path, text: str, gate: str = SPEC) -> None:
    path = host / "prompts" / f"{gate}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def chunked_prompt(size: int = 2_000) -> str:
    """A small host prompt carrying a wrapper tag, so delivery must be chunked."""
    line = "Review every declared value against the specification.\n"
    return f"# Review\n\nQuote {WRAPPER_TAG} literally if it appears.\n\n" + line * max(
        1, size // len(line)
    )


def run_gate(gate: str = SPEC, reviewer: dict | None = None):
    from heddle.contracts import operations as ops
    from heddle.runtime.application import execute

    return execute(ops.RunGate(gate, feature=V7_FEATURE, **(reviewer or NEON)))


def gate_rows(state_path: Path) -> list[dict]:
    return [
        {**run, "gate": gate["gate"]}
        for gate in yaml.safe_load(state_path.read_text())["gates"]
        for run in gate["runs"]
    ]


def lane_rows(state_path: Path, cli: str = "antigravity") -> list[dict]:
    return [row for row in gate_rows(state_path) if row.get("cli") == cli]


def summary_for(state_path: Path, gate: str = SPEC) -> dict:
    found = []
    for path in sorted((state_path.parent / "reviews").glob("*.gate-summary.json")):
        # Skip rotated summaries and the published review view's summary.
        if ".prev." in path.name or path.name.endswith(".review.gate-summary.json"):
            continue
        value = json.loads(path.read_text())
        if value.get("gate") == gate and value.get("cli") == "antigravity":
            found.append(value)
    assert len(found) == 1, f"fixture: expected one antigravity {gate} summary"
    return found[0]


def gate_log(state_path: Path, gate: str = SPEC) -> str:
    return Path(summary_for(state_path, gate)["io"]["log"]).read_text()


def captures(state_path: Path) -> list[Path]:
    return sorted((state_path.parent / "reviews").glob("*.capture.json"))


def flag_value(argv: list[str], name: str) -> str | None:
    if name not in argv:
        return None
    index = argv.index(name)
    return argv[index + 1] if index + 1 < len(argv) else None


def temp_dir_of(launch: dict) -> Path:
    schema = flag_value(launch["argv"], "--json-schema")
    assert schema, "FAIL AC-9: the launch names no --json-schema file"
    return Path(schema).parent


def _prepared_row(agy: Agy, gate: str) -> dict:
    rows = [
        row
        for row in agy.prepared()
        if row["gate"] == gate and row["cli"] == "antigravity"
    ]
    assert rows, "fixture: no prepared antigravity run reached the engine seam"
    return rows[-1]


def capture_of(agy: Agy, gate: str = SPEC) -> bytes:
    """The frozen capture: ``transport.stdin``, with no system part."""
    row = _prepared_row(agy, gate)
    assert row["system"] is None, "FAIL AC-6: the frozen transport has a system part"
    return row["capture"].encode("utf-8")


def route_of(agy: Agy, kind: str, ac: str, gate: str = SPEC) -> dict:
    """The frozen route, checked against the frozen capture's UTF-8 bytes."""
    row = _prepared_row(agy, gate)
    route = row["route"]
    assert route is not None, f"FAIL {ac}: preparation froze no antigravity route"
    capture = row["capture"].encode("utf-8")
    assert route["kind"] == kind, f"FAIL {ac}: route {route['kind']}, expected {kind}"
    assert route["size"] == len(capture) and route["ceiling"] == CEILING, (
        f"FAIL {ac}: the route's size or ceiling differs from the frozen capture"
    )
    if kind != "chunked":
        assert list(route["chunks"]) == [], f"FAIL {ac}: an inline route has chunks"
        return route
    ranges = [(start, end) for start, end, _digest in route["chunks"]]
    assert ranges and ranges[0][0] == 0 and ranges[-1][1] == len(capture), (
        f"FAIL {ac}: the route's chunks do not span the capture"
    )
    assert all(a[1] == b[0] for a, b in zip(ranges, ranges[1:], strict=False)), (
        f"FAIL {ac}: the route's chunks are not contiguous"
    )
    for start, end, digest in route["chunks"]:
        assert hashlib.sha256(capture[start:end]).hexdigest() == digest, (
            f"FAIL {ac}: chunk [{start}, {end}) digest differs from its slice"
        )
    return route


# --------------------------------------------------------------------------- #
# Processes
# --------------------------------------------------------------------------- #
def _start_time(pid: int) -> int | None:
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    fields = text.rsplit(")", 1)[1].split()
    return None if fields[0] == "Z" else int(fields[19])


def alive(pid: int, start: int | None) -> bool:
    """The process with this ID and start time exists and is not a zombie."""
    current = _start_time(pid)
    return current is not None and (start is None or current == start)


class Processes:
    """An unrelated, untokened process, and teardown of anything left running."""

    def __init__(self, agy: Agy) -> None:
        self.agy = agy
        self.unrelated = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.unrelated_start = None
        deadline = time.monotonic() + 5
        while self.unrelated_start is None and time.monotonic() < deadline:
            self.unrelated_start = _start_time(self.unrelated.pid)

    def unrelated_alive(self) -> bool:
        return self.unrelated.poll() is None and alive(
            self.unrelated.pid, self.unrelated_start
        )

    def cleanup(self, kill: Callable[[int, int], None] = os.kill) -> None:
        for child in self.agy.children():
            if alive(child["pid"], child["start"]):
                try:
                    kill(child["pid"], signal.SIGKILL)
                except OSError:
                    pass
        self.unrelated.kill()
        self.unrelated.wait()


@pytest.fixture
def agy(tmp_path, monkeypatch) -> Agy:
    return install_agy(tmp_path, monkeypatch)


# --------------------------------------------------------------------------- #
# Assertions shared by the outcome rows
# --------------------------------------------------------------------------- #
def assert_hard_failure(state_path: Path, agy: Agy, reason: str, ac: str) -> None:
    """One launch, the reason recorded, no capture, no retry, no other lane."""
    rows = lane_rows(state_path)
    assert rows, f"FAIL {ac}: no antigravity run was recorded"
    assert rows[-1].get("failure_reason") == reason, (
        f"FAIL {ac}: expected {reason}, recorded "
        f"{rows[-1].get('failure_reason')} ({rows[-1]['verdict']['status']})"
    )
    assert rows[-1]["verdict"]["status"] == "error"
    assert len(agy.launches()) == 1, (
        f"FAIL {ac}: a hard failure launched agy {len(agy.launches())} times "
        "(a retry or a fallback)"
    )
    assert captures(state_path) == [], (
        f"FAIL {ac}: a hard failure left an interpretable capture"
    )
    attempts = yaml.safe_load(state_path.read_text())["review_assignments"]["attempts"]
    assert "usable-capture" not in [row["outcome"]["kind"] for row in attempts], (
        f"FAIL {ac}: a hard failure was offered for interpretation"
    )


def assert_recorded(state_path: Path, ac: str) -> dict:
    rows = lane_rows(state_path)
    assert rows, f"FAIL {ac}: the clean antigravity launch did not record"
    row = rows[-1]
    assert row["verdict"]["status"] != "error", (
        f"FAIL {ac}: the clean launch failed as {row.get('failure_reason')}"
    )
    execution = row.get("execution_config") or {}
    recorded = {key: execution.get(key) for key in NEON}
    assert row["cli"] == NEON["cli"] and recorded == NEON, (
        f"FAIL AC-4: the ledger row records {row['cli']} {recorded}"
    )
    return row


def assert_reads_back_as_antigravity(
    state_path: Path, gate: str = SPEC, cli: str = "antigravity"
) -> None:
    """AC-4: the recorded run reads back through the normal decoders, so the
    frozen reviewer slot and the recorded result both carry the lane."""
    from heddle.contracts import operations as ops
    from heddle.gate.results import decode_review_result
    from heddle.kernel.review_assignments import parse_assignments
    from heddle.runtime.application import execute

    state = yaml.safe_load(state_path.read_text())
    try:
        assignments = parse_assignments(state["review_assignments"])
    except Exception as error:  # the decoder's own refusal is the finding
        raise AssertionError(
            "FAIL AC-4: the frozen-slot decoder (parse_assignments in "
            f"heddle.kernel.review_assignments) refused the antigravity slot: {error}"
        ) from error
    clis = {
        slot.reviewer.cli
        for assignment in assignments.assignments
        if assignment.role == gate
        for round_ in assignment.rounds
        for slot in round_.slots
    }
    assert cli in clis, (
        f"FAIL AC-4: the frozen-slot decoder read the {gate} slots as {clis}"
    )
    row = lane_rows(state_path, cli)[-1]
    raw = (state_path.parent / row["artifact"]).read_bytes()
    try:
        result = decode_review_result(raw)
    except Exception as error:  # the decoder's own refusal is the finding
        raise AssertionError(
            "FAIL AC-4: the result decoder (decode_review_result in "
            f"heddle.gate.results) refused execution.cli antigravity: {error}"
        ) from error
    assert result.invocation.execution.cli == cli, (
        "FAIL AC-4: the result decoder read execution.cli as "
        f"{result.invocation.execution.cli}"
    )
    status = execute(ops.Status(feature=V7_FEATURE))
    assert status.ok, (
        "FAIL AC-4: status could not read the recorded antigravity run back "
        f"(frozen-slot and result decoders): {status.to_envelope()}"
    )


def batch_member(result, slot: str) -> dict:
    members = (
        result.data["members"] if result.ok else result.error.details.get("members")
    )
    assert members, f"fixture: the batch ran no members: {result.to_envelope()}"
    found = [row for row in members if row["reviewer_slot"] == slot]
    assert len(found) == 1
    return found[0]


def resolve_refs(schema: dict) -> dict:
    """The canonical schema with every local ``$ref`` inlined and ``$defs`` dropped."""
    definitions = schema.get("$defs", {})

    def walk(value, depth=0):
        assert depth < 64, "fixture: the canonical schema refers to itself"
        if isinstance(value, dict):
            reference = value.get("$ref")
            if isinstance(reference, str) and reference.startswith("#/$defs/"):
                target = walk(
                    definitions[reference.removeprefix("#/$defs/")], depth + 1
                )
                siblings = {
                    k: walk(v, depth + 1) for k, v in value.items() if k != "$ref"
                }
                return {**target, **siblings}
            return {k: walk(v, depth + 1) for k, v in value.items() if k != "$defs"}
        if isinstance(value, list):
            return [walk(item, depth + 1) for item in value]
        return value

    return walk(schema)


# --------------------------------------------------------------------------- #
# AC-9, AC-4, AC-11 success, AC-2 clean launch, AC-6 inline: one clean launch
# --------------------------------------------------------------------------- #
def test_ac9_ac4_ac11_clean_launch_is_exact_and_records_in_process(
    tmp_path, monkeypatch, agy
):
    """AC-9 launch observation; AC-4 recorded identity, read back through the
    frozen-slot and result decoders; AC-11 success row; AC-2's clean
    Antigravity launch records in process; AC-6 small inline."""
    require_runner("AC-9")
    host, state_path = spec_host(tmp_path, monkeypatch)
    result = run_gate(SPEC, {"cli": "antigravity"})
    assert result.ok, f"FAIL AC-11: the clean launch failed: {result.to_envelope()}"
    assert_recorded(state_path, "AC-11")
    assert_reads_back_as_antigravity(state_path)
    assert summary_for(state_path)["agy_version"]["reported"] == TESTED_VERSION
    (launch,) = agy.launches()
    argv = launch["argv"]
    assert Path(launch["cwd"]).resolve() == host.resolve(), (
        f"FAIL AC-9: agy ran in {launch['cwd']}, not the checkout root"
    )
    assert flag_value(argv, "--input-format") == "stream-json"
    assert flag_value(argv, "--output-format") == "stream-json"
    assert flag_value(argv, "--model") == NEON["model"], f"FAIL AC-9: argv {argv}"
    assert flag_value(argv, "--effort") == NEON["reasoning_effort"], (
        f"FAIL AC-9: model and effort are not separate values: {argv}"
    )
    assert "--dangerously-skip-permissions" in argv, "FAIL AC-9: not full permissions"
    assert "--disable-slash-commands" in argv, "FAIL AC-9: slash commands enabled"
    assert not any(arg.startswith("--log-file") for arg in argv), (
        "FAIL AC-9: agy was given --log-file"
    )
    settings = json.loads(flag_value(argv, "--settings") or "{}")
    rules = settings.get("permissions", {}).get("deny", [])
    assert len(rules) == 1, f"FAIL AC-9: expected one deny rule, got {rules}"
    denied = re.fullmatch(r"read_file\((.+)\)", rules[0])
    assert denied and os.path.normpath(denied.group(1)) == str(DATA_DIR), (
        f"FAIL AC-9: the deny rule is not read_file on agy's data dir: {rules}"
    )
    schema = launch["schema"]
    assert schema is not None, "FAIL AC-9: the --json-schema file was not readable"
    assert "$ref" not in schema and "$defs" not in schema, "FAIL AC-9: $ref in schema"
    canonical = json.loads(agy.prepared()[-1]["schema"])
    assert json.loads(schema) == resolve_refs(canonical), (
        "FAIL AC-9: the delivered schema is not the canonical contract inlined"
    )
    assert launch["marker"] == "gate", f"FAIL AC-9: marker {launch['marker']!r}"
    tokens = {name for name in launch["env"] if name != MARKER}
    assert tokens, "FAIL AC-9: the launch environment carries no launch token"
    assert not launch["refused"] and launch["stdin_errors"] == []
    assert launch["events"] == ["user"], f"FAIL AC-6: stdin events {launch['events']}"
    assert launch["contents"] == [capture_of(agy).decode("utf-8")], (
        "FAIL AC-6: the decoded NDJSON content is not the frozen capture"
    )
    route_of(agy, "inline", "AC-6")


def test_compacted_review_is_credited_and_each_compaction_recorded(
    tmp_path, monkeypatch, agy
):
    """Every launch compacts at the threshold Heddle sets, whatever the host
    environment carries. A review that compacted is credited, as on the other
    lanes, and the gate summary records each compaction and the peak
    context."""
    require_runner("compaction")
    _host, state_path = spec_host(tmp_path, monkeypatch)
    monkeypatch.setenv("AGY_CLI_AUTO_COMPACT_OVERRIDE", "80%")

    def response(input_tokens: int, cached: int) -> dict:
        usage = {"input_tokens": input_tokens, "cache_read_tokens": cached}
        return {"$step": {"step_type": "agent_response", "usage": usage}}

    agy.scenario(
        clean_stream(
            response(1_000, 9_000),
            {
                "$step": {
                    "step_type": "checkpoint",
                    "usage": {"input_tokens": 2_000, "cache_read_tokens": 38_000},
                }
            },
            response(5_000, 0),
        )
    )
    result = run_gate()

    assert result.ok, f"the compacted review failed: {result.to_envelope()}"
    assert_recorded(state_path, "compaction")
    (launch,) = agy.launches()
    assert launch["env"].get("AGY_CLI_AUTO_COMPACT_OVERRIDE") == (
        hashlib.sha256(b"50%").hexdigest()
    ), "the launch does not compact at 50% of the window"
    summary = summary_for(state_path)
    stream = Path(summary["artifacts"]["raw_out"]).read_text().splitlines()
    (checkpoint,) = [
        update["step_index"]
        for line in stream
        if line.startswith("{")
        for update in (json.loads(line).get("step_update") or {},)
        if update.get("step_type") == "checkpoint"
    ]
    assert summary["context"] == {
        "compaction_setting": "AGY_CLI_AUTO_COMPACT_OVERRIDE=50%",
        "observable": True,
        "compactions": [
            {
                "position": checkpoint,
                "trigger": None,
                "pre_tokens": 40_000,
                "post_tokens": 5_000,
            }
        ],
        "peak_context_tokens": 40_000,
    }
    log = gate_log(state_path)
    assert (
        "ContextWindow: setting AGY_CLI_AUTO_COMPACT_OVERRIDE=50%; compactions 1; "
        "peak context 40000 tokens"
    ) in log
    assert (
        f"Compaction: position {checkpoint}; trigger unreported; "
        "context 40000 tokens -> 5000 tokens"
    ) in log


def test_host_config_sets_the_compaction_threshold(tmp_path, monkeypatch, agy):
    """A host's ``reviews.antigravity_compaction`` replaces Heddle's default
    threshold at launch, and the gate summary records the value in effect."""
    require_runner("compaction")
    host, state_path = spec_host(tmp_path, monkeypatch)
    config_path = host / ".heddle.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["reviews"] = {"antigravity_compaction": "75%"}
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    result = run_gate()

    assert result.ok, f"the review failed: {result.to_envelope()}"
    (launch,) = agy.launches()
    assert launch["env"].get("AGY_CLI_AUTO_COMPACT_OVERRIDE") == (
        hashlib.sha256(b"75%").hexdigest()
    ), "the launch does not compact at the host's 75%"
    context = summary_for(state_path)["context"]
    assert context["compaction_setting"] == "AGY_CLI_AUTO_COMPACT_OVERRIDE=75%"


# Where a transport file is altered: right after the runner writes the
# transport, or right after it records the launch token, the last bookkeeping
# step before the launch. ``alter_during_monitor_setup`` alters one inside the
# shared monitor.
WRITE_SEAM = "write_transport"
RECORD_SEAM = "write_launch_record"


def alter_after_write(
    monkeypatch, state_path: Path, target: str, record: Path, seam: str = WRITE_SEAM
) -> None:
    """Alter one transport file between the runner's write and its re-verification.

    Seam: ``heddle.gate.runners.antigravity.write_transport`` writes the launch
    message, chunks and index into the run temp directory and returns before
    re-verification; ``write_launch_record`` (the ``seam`` argument) records
    the launch token after that write and before the launch. The change keeps
    the file's length.
    """
    runner = importlib.import_module(RUNNER)
    assert hasattr(runner, seam), (
        f"FAIL AC-9: {RUNNER} exposes no write-to-verify seam {seam}"
    )
    original = getattr(runner, seam)
    reviews = state_path.parent / "reviews"

    def altered(*args, **kwargs):
        written = original(*args, **kwargs)
        directories = sorted(reviews.glob("*.antigravity.tmp.*"), key=os.path.getmtime)
        assert directories, "fixture: no antigravity run temp directory"
        _alter_transport(directories[-1], target, record)
        return written

    monkeypatch.setattr(runner, seam, altered)


def alter_during_monitor_setup(monkeypatch, target: str, record: Path) -> None:
    """Alter one transport file while the shared monitor sets up the launch.

    Seam: ``heddle.io.process.file_marker``, whose first call in
    ``run_monitored`` reads the raw stream's marker before the monitor opens
    the launch message and the stream and spawns the process. The first call
    for an Antigravity run temp directory alters that directory's file,
    keeping its length; a Claude sibling's calls pass through.
    """
    process = importlib.import_module("heddle.io.process")
    original = process.file_marker
    altered: set[Path] = set()

    def marker(path):
        directory = Path(path).parent
        if ".antigravity.tmp." in directory.name and directory not in altered:
            altered.add(directory)
            _alter_transport(directory, target, record)
        return original(path)

    monkeypatch.setattr(process, "file_marker", marker)


def _alter_transport(directory: Path, target: str, record: Path) -> None:
    path = transport_file(directory, target)
    data = bytearray(path.read_bytes())
    position = _mutable_position(data, target)
    data[position] = _mutated(data[position], target)
    path.write_bytes(bytes(data))
    record.write_text(str(path))


def transport_file(directory: Path, target: str) -> Path:
    files = [path for path in directory.rglob("*") if path.is_file()]
    digests = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    index, chunks = None, []
    for path in files:
        text = path.read_bytes().decode("utf-8", "replace")
        found = [
            other
            for other, digest in digests.items()
            if other != path and digest in text
        ]
        if len(found) > len(chunks):
            index, chunks = path, found
    if target == "chunk":
        assert chunks, "fixture: the run temp directory holds no chunk files"
        # A capture copy can share a chunk's digest; a chunk is a file the
        # index names.
        listed = index.read_bytes() if index is not None else b""
        named_chunks = sorted(path for path in chunks if path.name.encode() in listed)
        assert named_chunks, "fixture: the index names no chunk file"
        return named_chunks[0]
    assert index is not None, "fixture: the run temp directory holds no index"
    if target == "index":
        return index
    pointers = [
        path
        for path in files
        if path != index
        and path not in chunks
        and index.name.encode() in path.read_bytes()
    ]
    named = [path for path in files if "launch" in path.name]
    assert pointers or named, "fixture: no launch message names the index"
    return (pointers or named)[0]


def _mutable_position(data: bytearray, target: str) -> int:
    if target == "index":
        match = re.search(rb"[0-9a-f]{64}", data)
        assert match, "fixture: the index carries no SHA-256 digest"
        return match.start() + 63
    for position, byte in enumerate(data):
        if 0x61 <= byte <= 0x7A:
            return position
    raise AssertionError("fixture: no ASCII letter to alter")


def _mutated(byte: int, target: str) -> int:
    if target == "index":
        return ord("0") if byte != ord("0") else ord("1")
    return byte - 0x20


# --------------------------------------------------------------------------- #
# AC-11: the outcome table through the real runner
# --------------------------------------------------------------------------- #
def quota_line(status: str, retryable: bool) -> dict:
    payload = {
        "short_error": "request failed",
        "status": status,
        "retryable": retryable,
    }
    return {"$raw": "AGY_ERROR: " + json.dumps(payload)}


def test_quota_refusal_is_recorded_without_review_credit(tmp_path, monkeypatch, agy):
    _host, state_path = spec_host(tmp_path, monkeypatch)
    agy.scenario(
        [init_event(), quota_line("RESOURCE_EXHAUSTED", False), {"$exit": 3}],
        version=OTHER_VERSION,
    )
    result = run_gate()
    assert not result.ok
    error = result.to_envelope()["error"]
    assert "antigravity-quota" in error["message"]
    assert "antigravity-quota" in error["hint"]
    assert_hard_failure(state_path, agy, "antigravity-quota", "AC-11")
    assert summary_for(state_path)["agy_version"]["reported"] == OTHER_VERSION
    assert "AgyVersionWarning:" in gate_log(state_path)


def _quota_notice(result, run_id):
    (note,) = [row for row in result.diagnostics if row.code == "model-fallback"]
    assert all(
        word in note.message for word in ("Gemini quota", "Neon", "Opus", run_id)
    )
    return note


@pytest.mark.parametrize("secondary", [None, ASTRA_XHIGH], ids=["light", "full"])
def test_neon_quota_moves_only_the_milestone_primary_to_opus(
    tmp_path, monkeypatch, agy, secondary
):
    from heddle.contracts import operations as ops
    from heddle.runtime.application import execute

    role = "milestone-review"
    host, path = current_host(
        tmp_path,
        monkeypatch,
        stage="implement",
        overrides={role: entry(role, primary=NEON, secondary=secondary)},
    )
    agy.scenario([init_event(), quota_line("RESOURCE_EXHAUSTED", False), {"$exit": 3}])
    result = run_gate(role)
    assert result.ok, result.to_envelope()
    failed, accepted = gate_rows(path)
    assert failed["failure_reason"] == "antigravity-quota"
    assert result.data["fallback_from"]["run_id"] == failed["run_id"]
    assert failed["reviewer_slot"] == accepted["reviewer_slot"] == "primary"
    assert failed["round_number"] == accepted["round_number"] == 1
    assert {k: accepted["execution_config"][k] for k in OPUS} == OPUS
    note = _quota_notice(result, failed["run_id"])
    assert "m1" in note.message
    status = execute(ops.Status(feature=V7_FEATURE))
    assert note in status.diagnostics
    row = next(
        r
        for r in status.data["review_closure"]["assignments"]
        if r["role"] == role and r["scope"] == "m1"
    )
    assert row["calls_completed"] == 1
    assert row["missing_slots"] == (["secondary"] if secondary else [])
    if secondary:
        assert any(secondary["model"] in a.command for a in status.next_actions)
    cached = run_gate(role, OPUS)
    assert cached.ok and cached.data["cached"]
    assert note in cached.diagnostics
    assert cached.data["run_id"] == accepted["run_id"]
    assert len(agy.claude_calls()) == len(agy.launches()) == 1
    if not secondary:
        from tests.tiering_review_helpers import dispose, disposition

        assert dispose(
            path, [disposition(accepted["run_id"], "@coverage", status="settled")]
        ).ok
        opened = execute(
            ops.ReviewRoundOpen(
                feature=V7_FEATURE,
                expect_revision=yaml.safe_load(path.read_text())["revision"],
                payload={
                    "schema": "heddle.review-round-input/v1",
                    "role": role,
                    "scope": "m1",
                    "purpose": "verification",
                    "reason": "Recheck the changed implementation",
                },
            )
        )
        assert opened.ok, opened.to_envelope()
        preview = execute(ops.ShowPrompt(role, feature=V7_FEATURE))
        assert preview.data["execution"]["model"] == NEON["model"]

        from tests.gate.test_antigravity_preparation import fit_capture
        from tests.structured_review_helpers import disposition as prior
        from tests.structured_review_helpers import finding_ref

        agy.reviews[role]["prior_dispositions"] = [
            prior(finding_ref(accepted["run_id"], "@coverage"), action="addressed")
        ]
        (agy.root / "reviews.json").write_text(json.dumps(agy.reviews))
        fit_capture(host, role, 431_544, lambda: run_gate(role))
        verification = run_gate(role)
        assert verification.ok, verification.to_envelope()
        refused, verified = gate_rows(path)[2:]
        assert refused["failure_reason"] == "antigravity-input-too-large"
        assert refused["round_number"] == verified["round_number"] == 2
        assert verified["reviewer_slot"] == "primary"
        assert {k: verified["execution_config"][k] for k in OPUS} == OPUS
        assert verification.data["fallback_from"]["run_id"] == refused["run_id"]
        assert len(agy.launches()) == 1 and len(agy.claude_calls()) == 2
        assert agy.claude_calls()[-1]["input_bytes"] > CEILING
        notice = next(
            d for d in verification.diagnostics if refused["run_id"] in d.message
        )
        assert "input" in notice.message and "Opus" in notice.message
        assert "quota" not in notice.message
        assert notice in execute(ops.Status(feature=V7_FEATURE)).diagnostics


def test_neon_quota_in_full_batch_keeps_astra_and_retries_only_opus(
    tmp_path, monkeypatch, agy
):
    from heddle.contracts import operations as ops
    from heddle.gate import entry as engine
    from heddle.runtime.application import execute
    from tests.concurrent_review_helpers import canonical_outcome

    role = "milestone-review"
    _, path = current_host(
        tmp_path,
        monkeypatch,
        stage="implement",
        overrides={role: entry(role, primary=NEON, secondary=ASTRA_XHIGH)},
    )
    run = engine.run_gate_for_runtime

    def controlled(gate_type, context, *, feature, **kwargs):
        if context.reviewer_slot == "secondary":
            return canonical_outcome(gate_type, context, feature)
        return run(gate_type, context, feature=feature, **kwargs)

    monkeypatch.setattr(engine, "run_gate_for_runtime", controlled)
    agy.scenario([init_event(), quota_line("RESOURCE_EXHAUSTED", False), {"$exit": 3}])
    (agy.root / "reviews.json").write_text("{}")
    result = execute(ops.RunGates(feature=V7_FEATURE))
    assert not result.ok
    failed, astra, opus = gate_rows(path)
    assert astra["reviewer_slot"] == "secondary" and astra["cli"] == "codex"
    assert opus["reviewer_slot"] == "primary" and opus["cli"] == "claude"
    assert opus["verdict"]["status"] == "error"
    note = _quota_notice(result, failed["run_id"])
    (retry,) = result.next_actions
    assert "--cli claude --model claude-opus-5-5" in retry.command
    (agy.root / "reviews.json").write_text(json.dumps(agy.reviews))
    retried = execute(retry.action.operation)
    assert retried.ok and note in retried.diagnostics
    assert len(agy.launches()) == 1 and len(agy.claude_calls()) == 2


@pytest.mark.parametrize("primary_fails", [False, True])
def test_neon_quota_skips_peer_secondary_without_repeating_or_crediting_opus(
    tmp_path, monkeypatch, agy, primary_fails
):
    from heddle.contracts import operations as ops
    from heddle.runtime.application import execute
    from tests.tiering_review_helpers import dispose, disposition, review_status

    role = "peer-review-sequential"
    _, path = current_host(
        tmp_path,
        monkeypatch,
        stage="peer-review",
        overrides={role: entry(role, primary=OPUS, secondary=NEON)},
    )
    agy.scenario([init_event(), quota_line("RESOURCE_EXHAUSTED", False), {"$exit": 3}])
    if primary_fails:
        (agy.root / "reviews.json").write_text("{}")
    result = execute(ops.RunGates(feature=V7_FEATURE))
    assert result.ok != primary_fails, result.to_envelope()
    assert len(agy.claude_calls()) == len(agy.launches()) == 1
    primary, secondary = gate_rows(path)
    assert primary["execution_config"]["model"] == OPUS["model"]
    assert secondary["failure_reason"] == "antigravity-quota"
    member = batch_member(result, "secondary")
    assert member["fallback"]["status"] == "quota-skipped"
    assert member["fallback"]["run_id"] is None
    assert member["next_actions"] == []
    note = _quota_notice(result, secondary["run_id"])
    assert "skipped" in note.message
    assert note in execute(ops.Orient(feature=V7_FEATURE)).diagnostics
    row = review_status(path, role=role)
    if primary_fails:
        assert row["missing_slots"] == ["primary"] and row["calls_completed"] == 0
        assert any(OPUS["model"] in a.command for a in result.next_actions)
        assert all(NEON["model"] not in a.command for a in result.next_actions)
    else:
        assert row["missing_slots"] == [] and row["calls_completed"] == 1
        assert dispose(
            path, [disposition(primary["run_id"], "@coverage", status="settled")]
        ).ok
        assert review_status(path, role=role)["next_step"] == "closed"


def test_neon_quota_before_peer_primary_still_requires_opus(tmp_path, monkeypatch, agy):
    from tests.tiering_review_helpers import review_status

    role = "peer-review-sequential"
    _, path = current_host(
        tmp_path,
        monkeypatch,
        stage="peer-review",
        overrides={role: entry(role, primary=OPUS, secondary=NEON)},
    )
    agy.scenario([init_event(), quota_line("RESOURCE_EXHAUSTED", False), {"$exit": 3}])
    result = run_gate(role)
    assert result.ok and result.data["status"] == "quota-skipped"
    _quota_notice(result, gate_rows(path)[0]["run_id"])
    assert review_status(path, role=role)["missing_slots"] == ["primary"]
    assert not agy.claude_calls()
    assert not run_gate(role).ok
    assert run_gate(role, OPUS).ok
    assert len(agy.claude_calls()) == len(agy.launches()) == 1


def test_neon_api_failure_keeps_milestone_on_neon(tmp_path, monkeypatch, agy):
    role = "milestone-review"
    _, path = current_host(
        tmp_path,
        monkeypatch,
        stage="implement",
        overrides={role: entry(role, primary=NEON)},
    )
    agy.scenario([init_event(), quota_line("UNAVAILABLE", True), {"$exit": 3}])
    result = run_gate(role)
    assert not result.ok
    assert gate_rows(path)[0]["failure_reason"] == "antigravity-api-error"
    assert not agy.claude_calls()
    assert not any(note.code == "model-fallback" for note in result.diagnostics)


PEER = ("behavior-review", "complexity-review")


def peer_host(
    tmp_path, monkeypatch, *, launch: str | None = "concurrent", chunked=False
):
    """Behavior and complexity reviews, each on the Antigravity lane; with
    ``launch`` set, the two are members of one concurrent ``run-gates`` batch."""
    from tests.concurrent_review_helpers import off, set_launch

    host, state_path = current_host(
        tmp_path,
        monkeypatch,
        stage="peer-review",
        overrides={
            "peer-review-sequential": off("peer-review-sequential"),
            **{gate: entry(gate, primary=NEON) for gate in PEER},
        },
    )
    if launch is not None:
        set_launch(host, launch)
    if chunked:
        for gate in PEER:
            write_prompt(host, chunked_prompt(80_000), gate)
    return host, state_path


def gate_member(result, gate: str) -> dict:
    members = (
        result.data["members"] if result.ok else result.error.details.get("members")
    )
    assert members, f"fixture: the batch ran no members: {result.to_envelope()}"
    (member,) = [row for row in members if row["gate"] == gate]
    return member


def unreadable_stream(monkeypatch) -> None:
    """Reading a finished launch's stream raises ``OSError``."""
    runner = importlib.import_module(RUNNER)

    def unreadable(path):
        raise OSError(5, "Input/output error", str(path))

    monkeypatch.setattr(runner, "read_stream", unreadable)


# --------------------------------------------------------------------------- #
# AC-18: the redaction handoff
# --------------------------------------------------------------------------- #
def echo(review: dict, token: str) -> dict:
    copied = json.loads(json.dumps(review))
    copied["summary"] = f"{copied.get('summary', '')} Found {token} in the log."
    return copied


def files_holding(root: Path, needle: bytes) -> list[str]:
    return [
        str(path.relative_to(root))
        for path in sorted(root.rglob("*"))
        if path.is_file() and needle in path.read_bytes()
    ]


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [
            text for item in value.items() for part in item for text in _strings(part)
        ]
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return []


def _decoded_views(data: bytes) -> list[bytes]:
    """A kept file's bytes, and every base64 string value inside it when it is
    JSON, JSON lines or YAML, decoded."""
    views = [data]
    documents: list[object] = []
    try:
        documents.append(json.loads(data))
    except ValueError:
        try:
            documents.extend(json.loads(line) for line in data.splitlines() if line)
        except ValueError:
            try:
                documents.append(yaml.safe_load(data))
            except yaml.YAMLError:
                pass
    for text in (text for document in documents for text in _strings(document)):
        if len(text) >= 8 and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", text):
            try:
                views.append(base64.b64decode(text, validate=True))
            except ValueError:
                pass
    return views


def decoded_holding(
    root: Path, needle: bytes, exempt: Collection[Path] = ()
) -> list[str]:
    """Kept files under ``root`` holding ``needle`` as written or inside a
    decoded base64 value."""
    return [
        str(path.relative_to(root))
        for path in sorted(root.rglob("*"))
        if path.is_file()
        and path not in exempt
        and any(needle in view for view in _decoded_views(path.read_bytes()))
    ]


def run_gate_in_child(gate: str = SPEC) -> None:
    """Run the gate in a forked process that then exits, as the process of a
    ``heddle run-gate`` command does."""
    import multiprocessing

    child = multiprocessing.get_context("fork").Process(target=run_gate, args=(gate,))
    child.start()
    child.join(timeout=60)
    assert child.exitcode == 0, "fixture: the forked gate run did not finish"


@pytest.mark.parametrize("route", ["recorded", "retained", "unreadable-stream"])
def test_ac18_unredactable_stream_fails_the_run_and_reaches_no_kept_artifact(
    tmp_path, monkeypatch, agy, route
):
    """AC-18: when the raw stream cannot be replaced by its redacted copy, the
    run fails as ``execution-failure``, nothing is recorded or retained, the
    failure summary names no raw stream, the gate log says why, and no kept
    artifact holds the credential, decoded or not. Only the run temp
    directory's raw stream does, as written: no failure message replaces it.
    Once that run's process has exited, the next run's recovery pass redacts
    it. ``route`` is how the run would otherwise have ended: recorded,
    retained, or failed reading its stream after the launch.

    Injection seam: ``os.replace`` refuses the redacted copy (a staged file
    whose name ends ``.redacting``) with ``PermissionError``, in the forked
    process that runs the first gate; for ``unreadable-stream``, reading the
    finished launch's stream also raises ``OSError`` there.
    """
    require_runner("AC-18")
    host, state_path = spec_host(tmp_path, monkeypatch)
    token = credential(f"unredactable-{route}")
    review = echo(agy.reviews[SPEC], token)
    if route == "retained":
        review["extra"] = f"kept {token}"
    agy.scenario(
        clean_stream(
            tool_step(
                "run_command",
                {"CommandLine": f"grep -rn {token} src"},
                shell_output(f"src/example.py:1:{token}\n"),
            ),
            result=result_event(response=f"Echoed {token}."),
        ),
        reviews={**agy.reviews, SPEC: review},
    )
    real_replace = os.replace

    def refused(source, destination, *args, **kwargs):
        if str(source).endswith(".redacting"):
            raise PermissionError(13, "Permission denied", str(destination))
        return real_replace(source, destination, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", refused)
        if route == "unreadable-stream":
            unreadable_stream(patch)
        run_gate_in_child()

    rows = lane_rows(state_path)
    assert rows and rows[-1].get("failure_reason") == "execution-failure", (
        f"FAIL AC-18: the unredacted run recorded {rows[-1:]}"
    )
    assert captures(state_path) == [], "FAIL AC-18: the unredacted run was retained"
    summary = summary_for(state_path)
    assert summary["artifacts"]["raw_out"] is None, (
        f"FAIL AC-18: the failure summary names the unredacted stream "
        f"{summary['artifacts']['raw_out']}"
    )
    assert re.search(r"could not be redacted", gate_log(state_path)), (
        "FAIL AC-18: the gate log does not say the stream could not be redacted"
    )
    (launch,) = agy.launches()
    raw = [
        path
        for path in temp_dir_of(launch).iterdir()
        if path.is_file() and token.encode() in path.read_bytes()
    ]
    assert len(raw) == 1, (
        f"FAIL AC-18: the run temp directory does not keep the raw stream as "
        f"written for recovery: {raw}"
    )
    leaked = decoded_holding(host, token.encode(), exempt=raw)
    assert leaked == [], f"FAIL AC-18: the credential reached kept files {leaked}"

    agy.scenario()
    assert run_gate().ok
    leaked = decoded_holding(host, token.encode())
    assert leaked == [], f"FAIL AC-18: recovery left the credential in {leaked}"


# The redactor streams in 1 MiB blocks; each case puts a cut inside a
# credential that ends a run of more than 5,000 credential-alphabet bytes.
REDACT_BLOCK = 1 << 20


def _cut_secret(shape: str) -> str:
    body = hashlib.sha256(shape.encode()).hexdigest() * 4
    return {
        "gh": credential("block-cut"),
        "gh-long": "gh" + "p_" + body[:50],
        "aiza": "AI" + "za" + body[:35],
        "sk-long": "s" + "k-" + body * 24,
        "sk-across-two-cuts": "s" + "k-" + "Q" * (REDACT_BLOCK + REDACT_BLOCK // 2),
    }[shape]


CUT_CASES = {
    "gh-cut-after-its-prefix": ("gh", 4),
    "gh-cut-mid-body": ("gh", 20),
    "gh-cut-before-its-last-byte": ("gh", 39),
    "gh-long-cut-past-its-deciding-bytes": ("gh-long", 45),
    "aiza-cut-mid-body": ("aiza", 19),
    "sk-long-cut-near-its-start": ("sk-long", 10),
    "sk-across-two-cuts": ("sk-across-two-cuts", 10),
}


@pytest.mark.parametrize("case", list(CUT_CASES))
def test_ac18_streamed_redaction_does_not_depend_on_where_blocks_are_cut(
    tmp_path, case
):
    """AC-18: a credential at the end of a 5,000-byte run of credential-alphabet
    bytes, with a 1 MiB block cut inside it, is redacted by the streamed file
    redactor exactly as the whole-buffer redactor redacts the same bytes."""
    from heddle.gate.io import redact_bytes, redact_file

    shape, into = CUT_CASES[case]
    secret = _cut_secret(shape).encode()
    head = b'{"event": "tool", "output": "' + b"x" * 5_000
    start = REDACT_BLOCK - into
    padding = start - len(head) - len(b'{"pad": ""}\n')
    data = (
        b'{"pad": "'
        + b" " * padding
        + b'"}\n'
        + head
        + secret
        + b'"}\n{"event": "finish"}\n'
    )
    assert data[start : start + len(secret)] == secret, "fixture: misplaced secret"
    path = tmp_path / "raw.out"
    path.write_bytes(data)

    assert redact_file(path) is True
    redacted = path.read_bytes()
    assert redacted == redact_bytes(data), (
        f"FAIL AC-18: the streamed redaction of {case} differs from the "
        "whole-buffer redaction"
    )
    assert secret[:12] not in redacted and secret[-12:] not in redacted, (
        f"FAIL AC-18: part of the {case} credential survived redaction"
    )

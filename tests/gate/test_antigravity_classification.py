"""Translate synthetic provider output into the failure reason Heddle publishes."""

import pytest

from heddle.gate.runners.antigravity import classify_outcome, read_stream
from heddle.gate.types import FailureReason
from heddle.io.process import MonitorResult, Termination

MODEL = "gemini-4-neon"
INIT = '{"event":"init","init":{"model":"gemini-4-neon"}}'
SUCCESS = '{"event":"result","result":{"status":"SUCCESS","structured_output":{}}}'
QUOTA = 'AGY_ERROR: {"status":"RESOURCE_EXHAUSTED"}'


@pytest.mark.parametrize(
    ("lines", "exit_code", "expected"),
    [
        ([INIT, "notice: reviewer started", SUCCESS], 0, None),
        (
            [INIT, '{"event":"result","result":{"finished_reason":"print_timeout"}}'],
            0,
            "timeout",
        ),
        ([INIT, QUOTA], 3, "antigravity-quota"),
        ([INIT, 'AGY_ERROR: {"status":"UNAVAILABLE"}'], 3, "antigravity-api-error"),
        (["error: invalid model selection"], 1, "unsupported-model"),
        (
            ['{"event":"init","init":{"model":"another-model"}}', QUOTA],
            3,
            "model-substituted",
        ),
        ([INIT, SUCCESS], 1, "exit"),
        ([INIT, "{invalid", SUCCESS], 0, "transport-error"),
        ([INIT, SUCCESS, SUCCESS], 0, "transport-error"),
        (['{"event":"init","init":{"model":" "}}', SUCCESS], 0, "transport-error"),
        (
            [INIT, '{"event":"result","result":{"status":"ERROR"}}'],
            0,
            "execution-failure",
        ),
        ([INIT, '{"event":"result","result":{"status":"SUCCESS"}}'], 0, "empty-output"),
        (
            [
                INIT,
                '{"event":"result","result":{"denied_actions":["read_file"]}}',
                QUOTA,
            ],
            3,
            "out-of-scope-access",
        ),
    ],
    ids=[
        "success",
        "print-timeout",
        "quota",
        "api-error",
        "model-refused",
        "substitution-before-quota",
        "exit",
        "malformed",
        "duplicate-result",
        "missing-model",
        "failed-result",
        "no-output",
        "denial-before-quota",
    ],
)
def test_stream_outcome(tmp_path, lines, exit_code, expected):
    path = tmp_path / "output"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monitor = MonitorResult(exit_code, Termination.COMPLETED, True, 0, "", [])
    outcome = classify_outcome(monitor, read_stream(path), model=MODEL)
    assert (outcome.reason.value if outcome else None) == expected


@pytest.mark.parametrize(
    ("termination", "violations", "uncovered", "intact", "expected"),
    [
        (Termination.INACTIVITY, (), False, True, "inactivity-timeout"),
        (
            Termination.TIMEOUT,
            (FailureReason.ANTIGRAVITY_UNAPPROVED_TOOL,),
            False,
            True,
            "antigravity-unapproved-tool",
        ),
        (Termination.COMPLETED, (), True, True, "antigravity-incomplete-coverage"),
        (Termination.COMPLETED, (), False, False, "antigravity-incomplete-coverage"),
    ],
    ids=["inactivity", "audit-before-timeout", "unread-chunk", "changed-transport"],
)
def test_monitor_and_audit_can_withhold_credit(
    tmp_path, termination, violations, uncovered, intact, expected
):
    path = tmp_path / "output"
    path.write_text(f"{INIT}\n{SUCCESS}\n", encoding="utf-8")
    monitor = MonitorResult(0, termination, True, 1, "", [])
    outcome = classify_outcome(
        monitor,
        read_stream(path),
        model=MODEL,
        violations=violations,
        uncovered=uncovered,
        transport_intact=intact,
    )
    assert outcome is not None and outcome.reason.value == expected

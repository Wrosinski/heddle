from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import asdict, replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, BinaryIO, cast

from heddle.contracts.gate_execution import VALID_OVERRIDE_AXES
from heddle.contracts.review_assignments import ArtifactRef

# The runtime reaches baseline availability and the re-point through this seam.
from heddle.gate.diff import BASELINE_UNAVAILABLE as BASELINE_UNAVAILABLE
from heddle.gate.diff import REPOINT_COMMAND as REPOINT_COMMAND
from heddle.gate.diff import REPOINT_REMEDY as REPOINT_REMEDY
from heddle.gate.diff import RepointTargetError as RepointTargetError
from heddle.gate.diff import UnavailableBaseline as UnavailableBaseline
from heddle.gate.diff import repoint_target as repoint_target
from heddle.gate.diff import (
    unavailable_feature_baseline as unavailable_feature_baseline,
)
from heddle.gate.results import (
    ReviewResult,
    bind_review_result,
    decode_review_invocation,
    decode_review_result,
    serialize_review_result,
    strict_json,
)

# The runtime compares a publication with the binding its launch's preparation
# gives through this seam.
from heddle.gate.results import bind_review_invocation as bind_review_invocation
from heddle.gate.types import (
    DiffResult,
    FailureReason,
    FindingsInfo,
    GateCanonicalReview,
    GateContext,
    GateEngineFailure,
    GateExecutionConfig,
    GateOutcome,
    GateSummary,
    GateType,
    GateUsableReviewCapture,
    PreparedGateRun,
    ResolvedGateInvocation,
    ResolvedGatePrompt,
    ReviewBasis,
    failure_category,
)
from heddle.kernel.project_config import KernelError

if TYPE_CHECKING:
    from heddle.contracts.review_assignments import RetainedReview, ReviewAssignment
    from heddle.gate.results import ReviewInvocation as ReviewInvocation
    from heddle.gate.retained import CapturedReview as CapturedReview
    from heddle.kernel.model import FeatureSnapshot
    from heddle.kernel.project_config import ProjectConfig
    from heddle.kernel.source_manifest import ObservedPath, SourceEvidence
    from heddle.kernel.state import GateRun

MAX_GATE_ARTIFACT_BYTES = 8 * 1024 * 1024


def artifact_identity(text: str) -> str:
    """Return SHA-256 over the exact UTF-8 bytes recorded for an artifact."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _recovery_entries(workspace: Path, *, attempt: Path | None = None) -> list[Path]:
    """Only a missing initial reviews directory means there is no work to recover."""
    directory = workspace / "reviews" if attempt is None else attempt
    try:
        try:
            mode = directory.lstat().st_mode
        except FileNotFoundError:
            if attempt is None:
                return []
            raise
        if not stat.S_ISDIR(mode):
            raise NotADirectoryError("expected a directory with no symlink")
        # Path.glob suppresses scan errors. Finish enumeration before using
        # any candidate so a partial listing cannot authorize another launch.
        with os.scandir(directory) as entries:
            return sorted(directory / entry.name for entry in entries)
    except OSError as error:
        relative = directory.relative_to(workspace).as_posix()
        raise KernelError(
            code="workspace-invalid",
            message=f"cannot scan {relative} for unrecorded reviews: {error}",
            hint=f"restore read and traversal access to directory {relative} and retry",
        ) from error


def unrecorded_review_captures(
    workspace: Path,
    *,
    recorded_paths: set[str],
    feature: str,
    gate: str,
    cli: str | None,
    rejected_sha256: set[str] | frozenset[str] = frozenset(),
) -> tuple[GateOutcome, ...]:
    """Discover completed receipts after publication/ledger interruption.

    Never reconstruct a receipt from logs or staging files. Every candidate is
    contained, fully decoded and content-address checked before returning it.
    """
    from heddle.gate.retained import MAX_CAPTURE_BYTES, decode_capture

    outcomes = []
    for path in _recovery_entries(workspace):
        if not path.name.endswith(".capture.json"):
            continue
        relative = path.relative_to(workspace).as_posix()
        if relative in recorded_paths:
            continue
        relative, text = read_contained_utf8_artifact(
            workspace, relative_path=relative, maximum=MAX_CAPTURE_BYTES
        )
        digest = artifact_identity(text)
        if not path.name.endswith(f".{digest}.capture.json"):
            raise _artifact_error("unrecorded capture filename differs from its bytes")
        if digest in rejected_sha256:
            continue  # Renaming a rejected response cannot restore its authority.
        capture = decode_capture(text.encode("utf-8"))
        invocation = capture.invocation
        if invocation.feature != feature or invocation.gate != gate:
            continue
        if cli is not None and invocation.execution.cli != cli:
            continue
        outcomes.append(
            GateUsableReviewCapture(
                capture=capture,
                artifact=ArtifactRef(relative, digest, "capture"),
                structure_warnings=capture.warnings,
            )
        )
    return tuple(outcomes)


def _published_attempt(
    workspace: Path, directory: Path, invocation: ReviewInvocation, publication: object
) -> bool:
    """Distinguish a crash after the create-only link from an incomplete attempt.

    The ordinary publication scanners alone decide whether to reuse the result.
    """
    from heddle.gate.retained import MAX_CAPTURE_BYTES, decode_capture

    if not isinstance(publication, dict):
        return False
    kind, digest = publication.get("kind"), publication.get("sha256")
    if (
        kind not in ("capture", "review")
        or not isinstance(digest, str)
        or not re.fullmatch("[0-9a-f]{64}", digest)
    ):
        return False
    stem = directory.name.partition(".tmp.")[0]
    path = directory.parent / f"{stem}.{digest}.{kind}.json"
    try:
        info = path.lstat()
        if (info.st_dev, info.st_ino) != (
            publication.get("device"),
            publication.get("inode"),
        ):
            return False
        _, text = read_contained_utf8_artifact(
            workspace,
            produced_path=path,
            maximum=MAX_CAPTURE_BYTES if kind == "capture" else MAX_GATE_ARTIFACT_BYTES,
        )
        if artifact_identity(text) != digest:
            return False
        decode = decode_capture if kind == "capture" else decode_review_result
        return decode(text.encode()).invocation == invocation
    except (OSError, KernelError, ValueError):
        return False


def _review_attempt_markers(
    workspace: Path,
    *,
    feature: str,
    gate: str,
    scope: str,
    cli: str,
    recorded_paths: set[str],
) -> Iterator[tuple[Path, ReviewInvocation, dict[str, Any]]]:
    """Read unrecorded launch markers without consuming recovery evidence."""
    from heddle.gate.io import REPORTS_PENDING, gate_output_basename

    # Other roles are running under independent locks and may clear their
    # markers concurrently. Only inspect the role this caller locked.
    basename = gate_output_basename(gate, None if scope == "feature" else scope, cli)
    for directory in _recovery_entries(workspace):
        if not directory.name.startswith(f"{basename}.tmp."):
            continue
        marker = directory / REPORTS_PENDING
        relative = marker.relative_to(workspace).as_posix()
        if relative in recorded_paths:
            continue
        if marker not in _recovery_entries(workspace, attempt=directory):
            continue
        _, text = read_contained_utf8_artifact(workspace, relative_path=relative)
        try:
            binding = strict_json(text.encode())
            if not isinstance(binding.get("invocation"), dict):
                raise ValueError("missing launch invocation")
            invocation = decode_review_invocation(binding["invocation"])
        except ValueError as error:
            raise _artifact_error(
                f"invalid report attempt {relative}: {error}"
            ) from error
        if (
            invocation.feature == feature
            and invocation.gate == gate
            and invocation.scope == scope
            and invocation.execution.cli == cli
        ):
            yield marker, invocation, binding


def pending_review_attempt(
    workspace: Path,
    *,
    feature: str,
    assignment: ReviewAssignment,
    recorded_paths: set[str],
) -> tuple[Path, ReviewInvocation] | None:
    """Find a launch awaiting recovery in this assignment's frozen round."""
    frozen = assignment.rounds[-1]
    for slot in frozen.slots:
        for marker, invocation, binding in _review_attempt_markers(
            workspace,
            feature=feature,
            gate=assignment.role,
            scope=assignment.scope,
            cli=slot.reviewer.cli,
            recorded_paths=recorded_paths,
        ):
            if (
                invocation.assignment_id == assignment.id
                and invocation.round_number == frozen.number
                and invocation.reviewer_slot == slot.name
                and not _published_attempt(
                    workspace, marker.parent, invocation, binding.get("publication")
                )
            ):
                return marker.parent, invocation
    return None


def unverified_review_failure(
    workspace: Path, *, prepared: PreparedGateRun, recorded_paths: set[str]
) -> GateEngineFailure | None:
    """Under the gate lock, recover a crashed attempt only as a failed run.

    The marker identifies an attempt without a known durable publication.
    Indexing it with the responses makes the next retry independent of them.
    Never check regenerated copies on behalf of an earlier launch.
    """
    from heddle.gate.io import (
        REPORTS_DIR,
        discard_optional_reports,
        redact_text,
        temporary_artifacts,
        unredacted_stream,
    )
    from heddle.kernel.source_manifest import decode_source_evidence

    for marker, invocation, binding in _review_attempt_markers(
        workspace,
        feature=prepared.feature,
        gate=prepared.gate,
        scope=prepared.scope,
        cli=prepared.invocation.exec_config.cli,
        recorded_paths=recorded_paths,
    ):
        directory = marker.parent
        if _published_attempt(
            workspace, directory, invocation, binding.get("publication")
        ):
            # Private files that cleanup left behind keep the marker until a
            # recovery records both with the publication.
            if not os.path.lexists(directory / REPORTS_DIR):
                with suppress(OSError):
                    marker.unlink()
            continue
        if (
            invocation.assignment_id != prepared.assignment_id
            or invocation.round_number != prepared.round_number
            or invocation.reviewer_slot != prepared.reviewer_slot
        ):
            continue
        axes = binding.get("overridden_axes")
        manifest = binding.get("basis_manifest")
        if (
            not isinstance(axes, list)
            or not all(
                isinstance(axis, str) and axis in VALID_OVERRIDE_AXES for axis in axes
            )
            or not isinstance(manifest, str)
        ):
            relative = marker.relative_to(workspace).as_posix()
            raise _artifact_error(f"invalid report attempt launch evidence: {relative}")
        basis = decode_source_evidence(manifest.encode())
        scratch = temporary_artifacts(directory)
        if unredacted_stream(scratch["raw_out"]):
            del scratch["raw_out"]
        warnings: list[str] = []
        try:
            discard_optional_reports(directory)
        except OSError as error:
            warnings.append(
                f"Could not discard private reports for {directory.name}: "
                f"{redact_text(str(error))}."
            )
        reports = _remaining_report_artifacts(workspace, directory, warnings)
        paths = (marker, *scratch.values())
        artifacts = _inventory_artifacts(
            workspace, [(path, "temporary") for path in paths]
        )
        return GateEngineFailure(
            gate_exit=1,
            reason=(
                "execution-failure: cannot establish completion and optional report "
                f"integrity for interrupted attempt {directory.name}. Inspect the "
                "preserved attempt and retry from verified inputs."
                + "".join(f" {warning}" for warning in warnings)
            ),
            rerun_recommended=None,
            structure_warnings=(),
            artifacts=(*artifacts, *reports),
            interrupted_invocation=invocation,
            interrupted_basis_manifest=basis,
            interrupted_explicit_axes=frozenset(axes),
        )
    return None


def _attempt_slot(invocation: ReviewInvocation) -> tuple[object, ...]:
    """The slot-round and lane an attempt was launched for."""
    return (
        invocation.feature,
        invocation.gate,
        invocation.scope,
        invocation.assignment_id,
        invocation.round_number,
        invocation.reviewer_slot,
        invocation.execution.cli,
    )


def attempt_cleanup_inventory(
    workspace: Path,
    launch: ReviewInvocation,
    *,
    recorded_paths: set[str],
    adopted: GateOutcome | None = None,
) -> tuple[tuple[ArtifactRef, ...], tuple[str, ...]]:
    """The private files that published attempts of ``launch``'s slot-round
    left behind, with notes naming each attempt directory.

    An attempt counts only when its unrecorded marker binds a create-only
    publication of that slot-round: the same kind, digest, device, inode and
    launch invocation, read back from the publication itself. An unreadable
    marker, a replaced publication or an attempt that published nothing binds
    nothing here. This binding never depends on whether any caller can use the
    publication, and the files are inventoried as found, never compared with
    current sources.

    Only the attempt that published ``adopted`` gives artifacts, to be
    recorded with that review, its marker hashed from the bytes that bound it.
    They are described by ``private_remnant_notes`` with that outcome. A
    second claimant adopts nothing. Every other bound attempt is described
    with each remaining file and its digest. Those stay unrecorded, unchanged
    and uncredited.
    """
    from heddle.gate.io import REPORTS_DIR, REPORTS_PENDING, gate_output_basename

    output = (
        None if adopted is None else adopted.review_result or adopted.retained_review
    )
    kind = "capture" if adopted is None or adopted.review_result is None else "review"
    publication = "" if adopted is None else Path(adopted.artifact_relpath).name
    stem = gate_output_basename(
        launch.gate,
        None if launch.scope == "feature" else launch.scope,
        launch.execution.cli,
    )
    claimants: list[tuple[Path, ArtifactRef]] = []
    others: list[tuple[Path, ArtifactRef, str]] = []
    try:
        entries = _recovery_entries(workspace)
    except KernelError as error:
        return (), (error.message,)
    for directory in entries:
        if not directory.name.startswith(f"{stem}.tmp."):
            continue
        marker = directory / REPORTS_PENDING
        relative = marker.relative_to(workspace).as_posix()
        if relative in recorded_paths:
            continue
        try:
            if marker not in _recovery_entries(workspace, attempt=directory):
                continue
            relative, text = read_contained_utf8_artifact(
                workspace, relative_path=relative
            )
            binding = strict_json(text.encode())
            invocation = decode_review_invocation(binding["invocation"])
        except (KernelError, OSError, ValueError, KeyError, TypeError):
            continue  # Such a marker binds nothing.
        recorded = binding.get("publication")
        if (
            _attempt_slot(invocation) != _attempt_slot(launch)
            or not isinstance(recorded, dict)
            or not _published_attempt(workspace, directory, invocation, recorded)
        ):
            continue
        kept = ArtifactRef(
            relative,
            artifact_identity(text),
            "temporary",
            mode=_artifact_mode_for_workspace(workspace, relative),
        )
        if (
            output is not None
            and adopted is not None
            and invocation == output.invocation
            and recorded.get("kind") == kind
            and recorded.get("sha256") == adopted.artifact_sha256
        ):
            claimants.append((directory, kept))
        elif os.path.lexists(directory / REPORTS_DIR):
            name = f"{stem}.{recorded['sha256']}.{recorded['kind']}.json"
            others.append((directory, kept, name))
    artifacts: tuple[ArtifactRef, ...] = ()
    notes: list[str] = []
    if len(claimants) > 1:
        names = ", ".join(directory.name for directory, _ in claimants)
        notes.append(
            f"Attempts {names} each claim publication {publication}, so none of "
            "their private files are adopted. Inspect them before removing them."
        )
    elif claimants and os.path.lexists(claimants[0][0] / REPORTS_DIR):
        # Otherwise cleanup finished, so the marker is retired as usual. The
        # adopted files travel with the outcome, which names them itself.
        ((directory, kept),) = claimants
        warnings: list[str] = []
        artifacts = (*_remaining_report_artifacts(workspace, directory, warnings), kept)
        notes.extend(warnings)
    for directory, kept, name in others:
        warnings = []
        reports = _remaining_report_artifacts(workspace, directory, warnings)
        files = "; ".join(
            f"{ref.path} (sha256 {ref.sha256})" for ref in (*reports, kept)
        )
        notes.extend(
            (
                f"Private input cleanup did not finish for attempt "
                f"{directory.name}, which published {name}. This launch does not "
                "use that review, so the attempt's remaining private files and "
                f"launch marker stay unrecorded and unchanged: {files}. Inspect "
                "them before removing them.",
                *warnings,
            )
        )
    return artifacts, tuple(notes)


def private_remnant_notes(artifacts: Iterable[ArtifactRef]) -> tuple[str, ...]:
    """Describe each attempt's remaining private files and launch marker from
    an outcome's own validated inventory, so a response names every one of
    them whether or not recording that outcome succeeds.

    Only an attempt whose private files remain is described. A launch marker
    alone is retired as usual once its outcome is recorded.
    """
    from heddle.gate.io import REPORTS_DIR, REPORTS_PENDING

    remaining: dict[PurePosixPath, list[ArtifactRef]] = {}
    markers: dict[PurePosixPath, ArtifactRef] = {}
    for ref in artifacts:
        path = PurePosixPath(ref.path)
        if ref.role != "temporary":
            continue
        if path.parent.name == REPORTS_DIR:
            remaining.setdefault(path.parent.parent, []).append(ref)
        elif path.name == REPORTS_PENDING:
            markers[path.parent] = ref
    notes: list[str] = []
    for directory, files in remaining.items():
        marker = markers.get(directory)
        listed = "; ".join(
            f"{ref.path} (sha256 {ref.sha256})"
            for ref in (*files, *(() if marker is None else (marker,)))
        )
        kept = "private files" if marker is None else "private files and launch marker"
        notes.append(
            f"Private input cleanup did not finish for attempt {directory.name}. "
            f"Its remaining {kept}: {listed}. Inspect them before removing them."
        )
    return tuple(notes)


def unrecorded_review_results(
    workspace: Path,
    *,
    recorded_paths: set[str],
    feature: str,
    gate: str,
    cli: str | None,
    rejected_sha256: set[str] | frozenset[str] = frozenset(),
) -> tuple[GateOutcome, ...]:
    """Discover canonical completions whose state publication was interrupted."""
    from heddle.gate.validation import validate_review_content

    outcomes = []
    for path in _recovery_entries(workspace):
        if not path.name.endswith(".review.json"):
            continue
        relative = path.relative_to(workspace).as_posix()
        if relative in recorded_paths:
            continue
        relative, text = read_contained_utf8_artifact(workspace, relative_path=relative)
        digest = artifact_identity(text)
        if not path.name.endswith(f".{digest}.review.json"):
            raise _artifact_error(
                "unrecorded canonical review filename differs from its bytes"
            )
        if digest in rejected_sha256:
            continue
        result = decode_review_result(text.encode("utf-8"))
        invocation = result.invocation
        if invocation.feature != feature or invocation.gate != gate:
            continue
        if cli is not None and invocation.execution.cli != cli:
            continue
        validate_review_content(
            result.content, version=invocation.output_contract_version
        )
        projection = machine_projection_from_result(result)
        outcomes.append(
            GateCanonicalReview(
                result=result,
                artifact=ArtifactRef(relative, digest, "canonical"),
                structure_warnings=tuple(projection["structure_warnings"]),
            )
        )
    return tuple(outcomes)


def read_retained_capture(workspace: Path, retained: RetainedReview) -> CapturedReview:
    """Contained receipt readback, including complete byte and invocation bindings."""
    from heddle.gate.retained import MAX_CAPTURE_BYTES, decode_capture

    _, text = read_contained_utf8_artifact(
        workspace, relative_path=retained.artifact, maximum=MAX_CAPTURE_BYTES
    )
    if artifact_identity(text) != retained.artifact_sha256:
        raise _artifact_error(
            "retained response bytes differ from the recorded capture"
        )
    capture = decode_capture(text.encode("utf-8"))
    invocation = capture.invocation
    if (
        (invocation.assignment_id, invocation.round_number, invocation.reviewer_slot)
        != (retained.assignment_id, retained.round_number, retained.reviewer_slot)
        or invocation.input_hash != retained.input_hash
        or invocation.review_basis_hash != retained.review_basis_hash
        or capture.warnings != retained.warnings
    ):
        raise _artifact_error("retained response invocation or warning binding differs")
    return capture


def read_recorded_review(
    workspace: Path, run: GateRun, *, feature: str, gate: str, scope: str
) -> ReviewResult:
    """Contained readback of one recorded canonical review, against its event.

    The bytes must carry the digest the event records, and the content and its
    invocation must match the event's bindings, as for every recorded source.
    """
    _, text = read_contained_utf8_artifact(workspace, relative_path=run.artifact)
    if artifact_identity(text) != run.artifact_sha256:
        raise _artifact_error(
            f"recorded canonical review bytes differ from its event: {run.artifact}"
        )
    return retained_review_result(text, run, feature=feature, gate=gate, scope=scope)


def interpret_retained_response(
    workspace: Path,
    retained: RetainedReview,
    capture: CapturedReview,
    content: dict[str, Any],
    *,
    publish: bool,
) -> GateOutcome:
    """Validate captured operands, then optionally publish accepted canonical bytes."""
    from heddle.gate.findings import render_review_markdown
    from heddle.gate.io import publish_review_artifact
    from heddle.gate.retained import interpret_capture

    result = interpret_capture(capture, content)
    canonical = serialize_review_result(result)
    artifact = ""
    warnings: tuple[str, ...] = ()
    published_view: Path | None = None
    if publish:
        destination = workspace / retained.artifact
        name = destination.name.removesuffix(".capture.json") + ".interpreted.md"
        path, published_view, warnings = publish_review_artifact(
            destination.with_name(name),
            canonical,
            render_review_markdown(result),
            workspace=workspace,
        )
        artifact, observed = read_contained_utf8_artifact(workspace, produced_path=path)
        if observed.encode("utf-8") != canonical:
            raise _artifact_error("interpreted canonical publication readback differs")
    canonical_ref = ArtifactRef(
        artifact,
        hashlib.sha256(canonical).hexdigest(),
        "canonical",
        mode=_artifact_mode_for_workspace(workspace, artifact),
    )
    emitted: tuple[ArtifactRef, ...] = (canonical_ref,)
    if published_view is not None:
        emitted = (*emitted, _artifact_reference(workspace, published_view, "derived"))
    return GateCanonicalReview(
        result=result,
        artifact=canonical_ref,
        structure_warnings=(*capture.warnings, *warnings),
        artifacts=emitted,
    )


def read_contained_utf8_artifact(
    workspace_dir: Path,
    *,
    relative_path: str | None = None,
    produced_path: Path | None = None,
    maximum: int = MAX_GATE_ARTIFACT_BYTES,
) -> tuple[str, str]:
    """Read one workspace-contained regular artifact through descriptors.

    Exactly one locator is accepted. The trusted workspace anchor may itself
    resolve through the host path, but every descendant is opened relative to
    an already-open directory with no-follow semantics. Returns
    ``(workspace_relative_path, utf8_text)`` without reopening a checked path.
    """
    if (relative_path is None) == (produced_path is None):
        raise _artifact_error(
            "artifact read requires exactly one relative or produced path"
        )
    _require_descriptor_capabilities()
    if produced_path is not None:
        workspace_absolute = Path(os.path.abspath(workspace_dir))
        produced_absolute = Path(os.path.abspath(produced_path))
        try:
            relative_path = produced_absolute.relative_to(workspace_absolute).as_posix()
        except ValueError as error:
            raise _artifact_error(
                f"gate artifact is outside the feature workspace: {produced_path}"
            ) from error
    assert relative_path is not None
    parts = _artifact_parts(relative_path)
    descriptors: list[int] = []
    try:
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0)
        # A FIFO without a writer would otherwise block before the fstat check.
        file_flags = (
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
        )
        current = os.open(workspace_dir, directory_flags)
        descriptors.append(current)
        for part in parts[:-1]:
            current = os.open(
                part,
                directory_flags | os.O_NOFOLLOW,
                dir_fd=current,
            )
            descriptors.append(current)
        artifact_fd = os.open(parts[-1], file_flags, dir_fd=current)
        descriptors.append(artifact_fd)
        before = os.fstat(artifact_fd)
        if not stat.S_ISREG(before.st_mode):
            raise _artifact_error(
                f"gate artifact is not a regular file: {relative_path}"
            )
        if before.st_size > maximum:
            raise _artifact_error(
                f"gate artifact exceeds the {maximum}-byte read limit: "
                f"{relative_path} ({before.st_size} bytes)"
            )
        chunks: list[bytes] = []
        total = 0
        while chunk := os.read(artifact_fd, 1024 * 1024):
            total += len(chunk)
            if total > maximum:
                raise _artifact_error(
                    f"gate artifact exceeded the {maximum}-byte read limit while being "
                    f"read: {relative_path}"
                )
            chunks.append(chunk)
        after = os.fstat(artifact_fd)
        payload = b"".join(chunks)
        if (
            len(payload) != before.st_size
            or after.st_size != before.st_size
            or after.st_mtime_ns != before.st_mtime_ns
            or after.st_ctime_ns != before.st_ctime_ns
            or after.st_mode != before.st_mode
            or after.st_dev != before.st_dev
            or after.st_ino != before.st_ino
        ):
            raise _artifact_error(
                f"gate artifact changed while being read: {relative_path}"
            )
        text = payload.decode("utf-8")
    except KernelError:
        raise
    except (OSError, UnicodeDecodeError) as error:
        raise _artifact_error(
            f"gate artifact could not be read ({relative_path}): {error}"
        ) from error
    finally:
        for descriptor in reversed(descriptors):
            with suppress(OSError):
                os.close(descriptor)
    return relative_path, text


def _require_descriptor_capabilities() -> None:
    required = (
        hasattr(os, "O_NOFOLLOW"),
        hasattr(os, "O_DIRECTORY"),
        os.open in os.supports_dir_fd,
    )
    if not all(required):
        raise _artifact_error(
            "descriptor-relative no-follow artifact reads are unsupported"
        )


def _artifact_parts(relative_path: str) -> tuple[str, ...]:
    if not relative_path or "\0" in relative_path:
        raise _artifact_error(f"gate artifact path is invalid: {relative_path!r}")
    parts = tuple(relative_path.split("/"))
    if relative_path.startswith("/") or any(part in {"", ".", ".."} for part in parts):
        raise _artifact_error(
            f"gate artifact path is not normalized and contained: {relative_path!r}"
        )
    return parts


def _artifact_error(message: str) -> KernelError:
    return KernelError(
        code="workspace-invalid",
        message=message,
        hint="restore a contained regular UTF-8 review artifact and rerun the gate",
    )


def build_gate_context(
    snapshot: FeatureSnapshot,
    config: ProjectConfig,
    gate_type: GateType,
    cli: str = "claude",
    *,
    milestone_id: str | None = None,
    basis_only: bool = False,
    source_observations: dict[str, ObservedPath] | None = None,
) -> GateContext:
    """Build the engine ``GateContext`` from a kernel ``FeatureSnapshot`` — the
    runtime seam. The runtime reaches the engine through this single
    sanctioned ``heddle.gate.entry`` module; the context is built from
    the kernel snapshot, never the engine's legacy frontmatter parsers.
    ``cli`` scopes the disposition rerun ledger to the invoking lane. A
    second-suite first review must not be framed as a rerun of
    the other lane's completed review."""
    from heddle.gate.context import build_context_from_snapshot
    from heddle.gate.preparation import input_contract_for
    from heddle.kernel.review_assignments import legacy_assignment

    context = build_context_from_snapshot(
        snapshot,
        config,
        gate_type,
        cli=cli,
        milestone_id=milestone_id,
        basis_only=basis_only,
        source_observations=source_observations,
    )
    if (
        context.source_baseline is not None
        and context.review_assignment is not None
        and "test-scaffolding" in input_contract_for(gate_type).context_builders
        and legacy_assignment(snapshot.state, context.review_assignment.id)
    ):
        # A legacy scaffolding assignment keeps the HEAD-cascade recipe its
        # rows, reviewer basis and sealing were recorded under.
        return replace(context, source_baseline=None)
    return context


def build_gate_lock_context(
    snapshot: FeatureSnapshot,
    config: ProjectConfig,
    gate_type: GateType,
    *,
    milestone_id: str | None = None,
) -> GateContext:
    """Resolve only the snapshot metadata needed to acquire the execution lock."""
    from heddle.gate.context import build_lock_context_from_snapshot

    return build_lock_context_from_snapshot(
        snapshot, config, gate_type, milestone_id=milestone_id
    )


def missing_scaffold_test_paths(
    snapshot: FeatureSnapshot, config: ProjectConfig
) -> tuple[str, ...]:
    """Return the declared test paths review-test-scaffolding refuses as missing.

    The gate's own declaration rule decides the set, so a read-only report and
    admission cannot disagree; a declaration the gate refuses outright raises.
    """
    from heddle.gate.preparation import missing_scaffold_paths
    from heddle.gate.registry import GATES

    context = build_gate_context(
        snapshot, config, GATES["review-test-scaffolding"], basis_only=True
    )
    return missing_scaffold_paths(context)


def featureless_gate_context(gate_type: GateType, repo_root: Path) -> GateContext:
    """Build the fact-free context used only for guidelines preview."""
    from heddle.gate.types import GateContext

    return GateContext(
        gate_type=gate_type,
        feature="[feature]",
        repo_root=repo_root,
        plan_path=Path("[plan-path]"),
        spec_path=Path("[spec-path]"),
        milestone="[milestone]",
    )


def prepare_current_review_basis(
    context: GateContext, invocation: ResolvedGateInvocation
) -> ReviewBasis:
    """Observe the stable basis without preparing rerun or producer history."""
    return prepare_current_review_manifest(context, invocation)[0]


def prepare_current_review_manifest(
    context: GateContext, invocation: ResolvedGateInvocation
) -> tuple[ReviewBasis, SourceEvidence | None]:
    """Observe the stable basis and its unpublished reviewer-basis manifest."""
    from heddle.gate.preparation import prepare_review_basis_manifest

    with _resolved_gate_sources(
        context, context.gate_type, invocation.exec_config.cli, basis_only=True
    ) as (
        prompt,
        diff,
    ):
        return prepare_review_basis_manifest(
            context,
            gate_type=context.gate_type,
            invocation=invocation,
            prompt=prompt,
            diff=diff,
        )


def validate_current_review_fields(result: ReviewResult, basis: ReviewBasis) -> None:
    """Validate role fields against their matching current source basis."""
    from heddle.gate.validation import validate_review_fields

    try:
        if (
            result.invocation.output_contract_version,
            result.invocation.output_contract_sha256,
        ) != (basis.output_contract_version, basis.output_contract_sha256):
            raise ValueError(
                "canonical output contract differs from its matching current basis"
            )
        validate_review_fields(result.content, basis)
    except ValueError as error:
        raise _artifact_error(
            f"canonical review has invalid role content: {error}"
        ) from error


def preview_delivery(context: GateContext, prepared: PreparedGateRun) -> dict[str, Any]:
    """Measure the launch before binding, framed at the reserved attempt path.

    A count is estimated when it depends on the path still to be assigned:
    the chunk and indexed pointers name it, and inline framing escapes the
    bound private root. A fatal preflight refuses the launch, so only the
    logical counts remain.
    """
    from heddle.gate.io import reserved_attempt_dir
    from heddle.gate.preparation import delivery_projection, delivery_route
    from heddle.gate.runner import physical_delivery

    if prepared.preflight.fatal_reason:
        return {**delivery_projection(prepared), "route": "refused"}
    route = delivery_route(prepared)
    estimated = route in {"chunked", "indexed"} or (
        route == "inline" and prepared.optional_root_offset is not None
    )
    reserved = reserved_attempt_dir(context, prepared.invocation.exec_config.cli)
    return delivery_projection(
        prepared, physical_delivery(prepared, reserved), estimated=estimated
    )


def prepare_gate_run(
    context: GateContext,
    *,
    gate_type: GateType,
    exec_config: GateExecutionConfig | None = None,
    invocation: ResolvedGateInvocation | None = None,
) -> PreparedGateRun:
    """Prepare the exact immutable semantic input for one gate lane."""
    from heddle.gate.preparation import prepare_gate_run as _prepare

    if invocation is None:
        if exec_config is None:
            raise TypeError("prepare_gate_run requires an invocation or exec_config")
        from heddle.gate.types import ResolvedGateInvocation

        invocation = ResolvedGateInvocation(exec_config, frozenset())
    elif exec_config is not None and exec_config != invocation.exec_config:
        raise KernelError(
            code="workspace-invalid",
            message="prepared invocation does not match its execution configuration",
            hint="prepare the selected gate again",
        )
    exec_config = invocation.exec_config
    with _resolved_gate_sources(context, gate_type, exec_config.cli) as (prompt, diff):
        return _prepare(
            context,
            gate_type=gate_type,
            prompt=prompt,
            diff=diff,
            invocation=invocation,
        )


@contextmanager
def _resolved_gate_sources(
    context: GateContext,
    gate_type: GateType,
    cli: str,
    *,
    basis_only: bool = False,
) -> Iterator[tuple[ResolvedGatePrompt, DiffResult]]:
    """Resolve the declared diff/resources for full and basis-only preparation."""
    from heddle.gate.diff import qualify_feature_baseline, resolve_diff
    from heddle.gate.preparation import (
        gate_requires_diff_resolution,
        input_contract_for,
    )
    from heddle.gate.types import DiffResult

    baseline_probe = None
    if gate_type.requires_milestone and context.workspace_dir is not None:
        baseline_probe = (
            (context.workspace_dir / "state.yaml")
            .resolve()
            .relative_to(context.repo_root.resolve())
            .as_posix()
        )
    if (
        context.source_baseline is not None
        and "test-scaffolding" in input_contract_for(gate_type).context_builders
    ):
        # Scaffolding selects its subject against the baseline, so an
        # unavailable one refuses with the milestone gates' diagnostic.
        qualify_feature_baseline(context.repo_root, context.source_baseline)
    with tempfile.TemporaryDirectory(prefix="heddle-gate-prepare-") as temp:
        if gate_requires_diff_resolution(gate_type):
            diff = resolve_diff(
                None,
                context.repo_root,
                Path(temp),
                owned_paths=(
                    context.owned_paths if baseline_probe is not None else None
                ),
                feature_baseline=context.source_baseline,
                feature_baseline_probe=baseline_probe,
            )
        else:
            empty_diff = Path(temp) / "not-required.diff"
            empty_diff.write_bytes(b"")
            diff = DiffResult("none", "", empty_diff, ())
        from heddle.gate.prompt import resolve_gate_prompt

        prompt = resolve_gate_prompt(
            context,
            gate_type,
            cli=cli,
            basis_only=basis_only,
        )
        yield prompt, diff


def machine_projection_from_result(result: ReviewResult) -> dict[str, Any]:
    from heddle.gate.findings import (
        structured_details,
        structured_findings,
        structured_verdict,
    )

    findings = structured_findings(result.content)
    verdict = structured_verdict(result.content)
    return {
        "status": verdict.status if verdict is not None else None,
        "verdict": {
            "status": verdict.status if verdict is not None else None,
            "rerun_recommended": verdict.rerun_recommended
            if verdict is not None
            else None,
        },
        "findings": _findings_dict(findings),
        "severity_classification": _severity_classification_dict(findings),
        "report_findings": [
            {
                "id": item.id,
                "title": item.title,
                "severity": item.severity,
                "recommendation": item.recommendation,
                **({"route": item.route} if item.route is not None else {}),
            }
            for item in structured_details(result.content)
            if item.classification == "report"
        ],
        "structure_warnings": [],
    }


class ReviewDecodes:
    """Share only the pure decode of exact canonical bytes during preparation."""

    def __init__(self) -> None:
        self._accepted: dict[str, tuple[str, ReviewResult] | None] = {}

    @contextmanager
    def reading(self, snapshot: FeatureSnapshot) -> Iterator[None]:
        # Bound storage to one result per accepted source. A lock wait may
        # change membership. Every reader still opens the file and checks the
        # digest, event bindings and projection against its own snapshot.
        self._accepted = {
            source.run_id: self._accepted.get(source.run_id)
            for source in snapshot.state.review_assignments.sources
        }
        token = _active_decodes.set(self)
        try:
            yield
        finally:
            _active_decodes.reset(token)

    def clear(self) -> None:
        self._accepted.clear()

    def _decode(self, run_id: str, text: str) -> ReviewResult:
        cached = self._accepted.get(run_id)
        if cached is not None and cached[0] == text:
            return cached[1]
        result = decode_review_result(text.encode("utf-8"))
        if run_id in self._accepted:
            self._accepted[run_id] = (text, result)
        return result


_active_decodes: ContextVar[ReviewDecodes | None] = ContextVar(
    "review_decodes", default=None
)


def retained_review_result(
    artifact_text: str,
    run: GateRun,
    *,
    feature: str,
    gate: str,
    scope: str,
    prepared: PreparedGateRun | None = None,
) -> ReviewResult:
    """Validate retained canonical content and its accepted event bindings."""
    from heddle.gate.validation import validate_review_content

    try:
        decodes = _active_decodes.get()
        result = (
            decodes._decode(run.run_id, artifact_text)
            if decodes is not None
            else decode_review_result(artifact_text.encode("utf-8"))
        )
        validate_review_content(
            result.content, version=result.invocation.output_contract_version
        )
        binding = result.invocation
        if (
            (binding.feature, binding.gate, binding.scope) != (feature, gate, scope)
            or binding.execution.cli != run.cli
            or asdict(binding.execution) != dict(run.execution_config or {})
            or binding.review_basis_hash != run.review_basis_hash
            or binding.input_hash != run.input_hash
            or binding.review_policy_id != run.review_policy_id
            or binding.prompt_version != run.prompt_version
            or binding.effective_prompt_sha256 != run.effective_prompt_sha256
            or binding.assignment_id != run.assignment_id
            or binding.round_number != run.round_number
            or binding.reviewer_slot != run.reviewer_slot
        ):
            raise ValueError(
                "canonical invocation binding differs from its accepted event"
            )
        projection = machine_projection_from_result(result)
        expected_reports = [
            {
                "finding_id": item["id"],
                "title": item["title"],
                "severity": item["severity"],
            }
            for item in projection["report_findings"]
        ]
        if (
            projection["findings"] != dict(run.findings)
            or expected_reports != [asdict(item) for item in run.report_findings]
            or projection["verdict"] != dict(run.verdict)
        ):
            raise ValueError(
                "canonical review projection differs from its accepted event"
            )
        if prepared is not None:
            validate_review_replay(result, prepared, feature)
        return result
    except ValueError as error:
        raise KernelError(
            code="workspace-invalid",
            message=f"retained canonical review {run.artifact} is invalid: {error}",
            hint=(
                "restore the recorded canonical JSON and its exact bindings "
                "before reviewing again; generated views cannot repair authority"
            ),
        ) from error


def validate_review_replay(
    result: ReviewResult, prepared: PreparedGateRun, feature: str
) -> None:
    from heddle.gate.validation import validate_review

    if (
        result.invocation
        != bind_review_result(result.content, prepared, feature).invocation
    ):
        raise ValueError(
            "canonical invocation binding differs from the exact prepared replay"
        )
    validate_review(result.content, prepared)


@contextmanager
def gate_lock_for_rebind(
    workspace: Path, feature: str, gate: str, *, dry_run: bool
) -> Iterator[None]:
    """The policy writer holds the state lock, so it must never wait for a gate."""
    from heddle.gate.io import gate_lock, role_lock_path

    path = role_lock_path(workspace.parent, feature, gate)
    with gate_lock(path, wait=False, read_only=dry_run):
        yield


@contextmanager
def gate_lock_for_runtime(
    context: GateContext, invocation: ResolvedGateInvocation
) -> Iterator[Path]:
    """Expose one prepared lane's execution lock to the runtime seam."""
    from heddle.gate.io import gate_lock

    path = gate_lock_path_for_runtime(context, invocation)
    with gate_lock(path):
        yield path


def gate_lock_path_for_runtime(
    context: GateContext, invocation: ResolvedGateInvocation
) -> Path:
    """Return the lock path for the context's current mutable identity."""
    from heddle.gate.cli import GateArgs
    from heddle.gate.io import build_gate_lock_path

    args = GateArgs(
        gate_name=context.gate_type.name,
        cli=invocation.exec_config.cli,
        feature=context.feature,
        plan_path=context.plan_path,
        spec_path=context.spec_path,
    )
    return build_gate_lock_path(context, args)


def recover_launches_for_runtime(contexts: Iterable[GateContext]) -> tuple[str, ...]:
    """Reap and redact every launch whose launcher is gone (a killed batch
    worker's, for one) in each distinct reviews directory of ``contexts``, and
    return the cleanup warnings. A launch whose launcher still runs is left
    alone, so live siblings are safe."""
    from heddle.gate.io import reviews_dir

    warnings: list[str] = []
    for directory in dict.fromkeys(reviews_dir(context) for context in contexts):
        warnings.extend(recover_launches_in(directory))
    return tuple(warnings)


def recover_launches_in(directory: Path) -> tuple[str, ...]:
    """Reap and redact every launch in one reviews directory whose launcher is
    gone, and return the cleanup warnings. Live launches are left alone."""
    from heddle.gate.io import recover_launches
    from heddle.io.process import DEFAULT_REAP_GRACE_S

    return recover_launches(directory, grace_s=DEFAULT_REAP_GRACE_S).warnings


def run_gate_for_runtime(
    gate_type: GateType,
    context: GateContext,
    *,
    feature: str | None = None,
    iteration: int = 1,
    max_iterations: int | None = 5,
) -> GateOutcome:
    """Execute under runtime's gate lock and return a validated outcome.

    The caller retains the gate/scope lock through recording. The engine has
    no runtime writer, callback or state-lock responsibility.
    """
    from heddle.gate.cli import GateArgs

    prepared = context.prepared_run
    if prepared is None:
        raise KernelError(
            code="workspace-invalid",
            message="gate execution requires a prepared invocation",
            hint="prepare the selected gate again",
        )
    route = prepared.antigravity_route
    if route is not None and route.kind == "refused":
        limit = (
            f"the {route.ceiling:,}-byte Antigravity limit"
            if route.ceiling is not None
            else "the Antigravity limit"
        )
        return GateEngineFailure(
            gate_exit=1,
            reason=FailureReason.ANTIGRAVITY_INPUT_TOO_LARGE,
            rerun_recommended=False,
            structure_warnings=(
                f"Input of {route.size:,} UTF-8 bytes exceeds {limit}. "
                "Gemini was not launched.",
            ),
        )
    args = GateArgs(
        gate_name=gate_type.name,
        cli=prepared.invocation.exec_config.cli,
        feature=feature,
        plan_path=context.plan_path,
        spec_path=context.spec_path,
        iteration=iteration,
        max_iterations=max_iterations,
        preserve_success_artifacts=True,
    )
    from heddle.gate.runner import GateRunner

    # Truncated-output retry + attempt archival, re-anchored here from the
    # deleted legacy CLI entry (AC-11 — `entry.main` was the sole
    # production caller): a truncated review re-runs while attempts remain,
    # with each failed attempt's artifacts archived beside the output.
    for attempt in range(1, args.max_attempts + 1):
        runner = GateRunner(gate_type, args, context=context)
        summary, gate_exit = runner.run()
        # Only a lone truncation retries. Any accompanying fault stops it.
        retry = failure_category(summary.reason) == (
            FailureReason.TRUNCATED_OUTPUT,
            False,
        )
        if not retry or attempt >= args.max_attempts:
            break
        _archive_attempt(summary, attempt)

    output_path = Path(summary.io.output) if summary.io.output else None
    # Private files a failed cleanup left behind, logged before the log is
    # published, are inventoried with every outcome.
    leftovers, leftover_warnings = _private_leftovers(context, summary)
    if gate_exit == 0 and summary.retained_review is not None:
        from heddle.gate.retained import serialize_capture

        primary_path = _workspace_relpath(output_path, context)
        primary = ArtifactRef(
            primary_path,
            hashlib.sha256(serialize_capture(summary.retained_review)).hexdigest(),
            "capture",
            mode=_artifact_mode(context, primary_path),
        )
        artifacts = _emitted_gate_artifacts(context, summary, primary)
        return GateUsableReviewCapture(
            capture=summary.retained_review,
            artifact=primary,
            structure_warnings=tuple(summary.output_contract.structure_warnings),
            artifacts=(*artifacts, *leftovers),
            physical_delivery=runner.physical,
        )
    report_findings: list[dict] = []
    artifact_sha256: str | None
    if gate_exit == 0:
        try:
            if output_path is None:
                raise _artifact_error("clean gate completion has no review artifact")
            if summary.review_result is None:
                raise _artifact_error(
                    "native completion is missing its validated review result"
                )
            artifact_relpath = _workspace_relpath(output_path, context)
            artifact_sha256 = hashlib.sha256(
                serialize_review_result(summary.review_result)
            ).hexdigest()
            projection = machine_projection_from_result(summary.review_result)
            findings = projection["findings"]
            report_findings = projection["report_findings"]
            structure_warnings = [
                *projection["structure_warnings"],
                *summary.output_contract.structure_warnings,
            ]
            expected_reports = findings["by_classification"].get("report")
            if type(expected_reports) is not int or expected_reports < 0:
                raise _artifact_error(
                    "gate REPORT aggregate is not a nonnegative exact integer"
                )
            if len(report_findings) != expected_reports:
                raise _artifact_error(
                    "gate REPORT projection is incomplete: aggregate reports "
                    f"{expected_reports}, projected {len(report_findings)}"
                )
        except (KernelError, OSError, UnicodeDecodeError, MemoryError) as error:
            from heddle.gate.summary import write_summary

            detail = error.message if isinstance(error, KernelError) else str(error)
            summary.status = "failure"
            summary.reason = f"invalid-output-structure: {detail}"
            summary.gate_exit = gate_exit = 1
            summary.findings = summary.verdict = None
            summary.findings_note = summary.verdict_note = (
                "unavailable: final artifact validation failed"
            )
            summary.output_contract.structure_errors.append(detail)
            report_findings = []
            try:
                write_summary(Path(summary.io.summary), summary)
            except OSError as publication_error:
                # The error outcome remains the recording input even if its
                # diagnostic file cannot be refreshed. Keep both causes there.
                summary.reason += (
                    f"; could not publish gate summary {summary.io.summary}: "
                    f"{publication_error}"
                )
    if gate_exit != 0:
        artifact_sha256 = None
        rerun = (
            summary.verdict.rerun_recommended if summary.verdict is not None else None
        )
        findings = _findings_dict(summary.findings)
        artifact_relpath = _workspace_relpath(output_path, context)
        output_contract = getattr(summary, "output_contract", None)
        structure_warnings = list(getattr(output_contract, "structure_warnings", ()))

    if gate_exit == 0:
        assert summary.review_result is not None and artifact_sha256 is not None
        primary = ArtifactRef(
            artifact_relpath,
            artifact_sha256,
            "canonical",
            mode=_artifact_mode(context, artifact_relpath),
        )
        return GateCanonicalReview(
            result=summary.review_result,
            artifact=primary,
            structure_warnings=tuple(structure_warnings),
            artifacts=(*_emitted_gate_artifacts(context, summary, primary), *leftovers),
            physical_delivery=runner.physical,
        )
    reason = str(summary.reason or "execution-failure")
    category, accompanied = failure_category(reason)
    reason += "".join(f" {warning}" for warning in leftover_warnings)
    if category == FailureReason.ANTIGRAVITY_QUOTA and (
        accompanied or leftover_warnings
    ):
        # Exact consumers, such as the round's quota fallback and the stored
        # run, receive the quota category alone. The summary keeps the whole
        # reason, and its accompanying causes stay a warning here.
        structure_warnings.append(reason)
        reason = category
    failure_artifacts = _emitted_gate_artifacts(context, summary, None)
    return GateEngineFailure(
        gate_exit=gate_exit,
        reason=reason,
        rerun_recommended=rerun,
        structure_warnings=tuple(structure_warnings),
        artifacts=(*failure_artifacts, *leftovers),
        undispatched=runner.undispatched,
    )


def _private_leftovers(
    context: GateContext, summary: GateSummary
) -> tuple[tuple[ArtifactRef, ...], list[str]]:
    """The attempt's remaining private files, each inventory failure logged."""
    if not summary.artifacts.prompt:
        return (), []
    from heddle.gate.io import append_log

    warnings: list[str] = []
    reports = _remaining_report_artifacts(
        _workspace_dir(context), Path(summary.artifacts.prompt).parent, warnings
    )
    if summary.artifacts.log:
        for warning in warnings:
            append_log(Path(summary.artifacts.log), warning)
    return reports, warnings


def _findings_dict(findings: FindingsInfo | None) -> dict[str, Any]:
    """The run-fact ``findings`` projection of the engine ``FindingsInfo``
    (drops ``by_severity_classification`` — the run fact carries the four §6.2
    keys)."""
    if findings is None:
        return {
            "by_severity": {"critical": 0, "important": 0, "minor": 0},
            "by_classification": {
                "implement": 0,
                "report": 0,
                "ignore": 0,
                "unknown": 0,
            },
            "total": 0,
            "contradictions": 0,
        }
    return {
        "by_severity": dict(findings.by_severity),
        "by_classification": dict(findings.by_classification),
        "total": findings.total,
        "contradictions": findings.contradictions,
    }


def _severity_classification_dict(findings: FindingsInfo | None) -> dict[str, int]:
    """The engine's joint finding counts for runtime policy decisions only."""
    if findings is None:
        return {
            f"{severity}/{classification}": 0
            for severity in ("critical", "important", "minor")
            for classification in ("implement", "report", "ignore", "unknown")
        }
    return dict(findings.by_severity_classification)


def _workspace_relpath(output_path: Path | None, context: GateContext) -> str:
    if output_path is None:
        return ""
    # E1: the snapshot-declared workspace is authoritative — plan_path is None
    # for gates that run before plan.md exists (spec-review), and its parent
    # only coincides with the workspace on the legacy layout.
    workspace = context.workspace_dir
    if workspace is None and context.plan_path is not None:
        workspace = context.plan_path.parent
    if workspace is not None:
        try:
            return output_path.resolve().relative_to(workspace.resolve()).as_posix()
        except ValueError:
            pass
    return output_path.name


def _workspace_dir(context: GateContext) -> Path:
    workspace = context.workspace_dir
    if workspace is None and context.plan_path is not None:
        workspace = context.plan_path.parent
    if workspace is None:
        raise _artifact_error("gate context has no feature workspace")
    return Path(workspace)


def _artifact_mode(context: GateContext, relative: str) -> int | None:
    if not relative:
        return None
    path = _workspace_dir(context) / relative
    try:
        metadata = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(metadata.st_mode):
        return None
    return stat.S_IMODE(metadata.st_mode)


def _artifact_mode_for_workspace(workspace: Path, relative: str) -> int | None:
    path = workspace / relative
    try:
        metadata = path.lstat()
    except OSError:
        return None
    return stat.S_IMODE(metadata.st_mode) if stat.S_ISREG(metadata.st_mode) else None


def _artifact_reference(workspace: Path, path: Path, role: str) -> ArtifactRef:
    relative, text = read_contained_utf8_artifact(workspace, produced_path=path)
    return ArtifactRef(
        relative,
        hashlib.sha256(text.encode("utf-8")).hexdigest(),
        cast(Any, role),
        mode=_artifact_mode_for_workspace(workspace, relative),
    )


def _emitted_gate_artifacts(
    context: GateContext,
    summary: GateSummary,
    primary: ArtifactRef | None,
) -> tuple[ArtifactRef, ...]:
    """Inventory runtime-produced files from concrete GatePaths, never suffix scans."""
    workspace = _workspace_dir(context)
    candidates: list[tuple[Path, str]] = []
    if primary is not None:
        candidates.append((workspace / primary.path, primary.role))
    produced = summary.artifacts
    candidates.extend((Path(path), "derived") for path in produced.published_views)
    if produced.log:
        rolling_log = Path(produced.log)
        _, log_text = read_contained_utf8_artifact(workspace, produced_path=rolling_log)
        from heddle.gate.io import publish_content_addressed_log

        immutable_log = publish_content_addressed_log(
            rolling_log, log_text.encode("utf-8"), workspace=workspace
        )
        candidates.append((immutable_log, "log"))
    for raw, role in (
        (produced.output, "temporary"),
        (produced.prompt, "temporary"),
        (produced.raw_out, "temporary"),
        (produced.last_message, "temporary"),
        (produced.json_message, "temporary"),
        (produced.command_output, "temporary"),
        (produced.events_jsonl, "temporary"),
    ):
        if raw:
            candidates.append((Path(raw), role))
    if produced.prompt:
        from heddle.gate.io import REPORTS_PENDING

        directory = Path(produced.prompt).parent
        candidates.append((directory / REPORTS_PENDING, "temporary"))
    return _inventory_artifacts(workspace, candidates)


def _remaining_report_artifacts(
    workspace: Path, directory: Path, warnings: list[str]
) -> tuple[ArtifactRef, ...]:
    """Keep readable private files even when cleanup or another file failed."""
    from heddle.gate.io import (
        REPORTS_DIR,
        open_report_directory,
        open_report_file,
        redact_text,
    )

    reports: list[ArtifactRef] = []
    try:
        with open_report_directory(directory) as descriptor:
            root = (
                directory.resolve(strict=True).relative_to(
                    workspace.resolve(strict=True)
                )
                / REPORTS_DIR
            )
            for name in sorted(os.listdir(descriptor)):
                relative = (root / name).as_posix()
                try:
                    with open_report_file(descriptor, name) as stream:
                        reports.append(_stream_artifact(stream, relative, "temporary"))
                except OSError as error:
                    warnings.append(
                        redact_text(f"Could not inventory {relative}: {error}.")
                    )
    except FileNotFoundError:
        pass  # The private directory was removed.
    except (OSError, ValueError) as error:
        warnings.append(
            redact_text(f"Could not inventory {directory.name}/{REPORTS_DIR}: {error}.")
        )
    return tuple(reports)


def _stream_artifact(stream: BinaryIO, relative: str, role: str) -> ArtifactRef:
    mode = stat.S_IMODE(os.fstat(stream.fileno()).st_mode)
    digest = hashlib.sha256()
    while block := stream.read(1024 * 1024):
        digest.update(block)
    return ArtifactRef(relative, digest.hexdigest(), cast(Any, role), mode=mode)


def _inventory_artifacts(
    workspace: Path, candidates: list[tuple[Path, str]]
) -> tuple[ArtifactRef, ...]:
    inventory: list[ArtifactRef] = []
    by_path: dict[str, ArtifactRef] = {}
    for path, role in candidates:
        if not path.exists():
            continue
        try:
            relative = (
                path.resolve(strict=True)
                .relative_to(workspace.resolve(strict=True))
                .as_posix()
            )
        except (OSError, ValueError) as error:
            raise _artifact_error(
                f"emitted artifact is outside its workspace: {path}"
            ) from error
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode):
            raise _artifact_error(f"emitted artifact is not a regular file: {relative}")
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            with os.fdopen(descriptor, "rb") as stream:
                descriptor = -1
                reference = _stream_artifact(stream, relative, role)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        previous = by_path.get(relative)
        if previous is not None:
            if previous.sha256 != reference.sha256:
                raise _artifact_error(f"emitted artifact identity changed: {relative}")
            continue
        by_path[relative] = reference
        inventory.append(reference)
    return tuple(inventory)


def _archive_attempt(summary: GateSummary, attempt: int) -> None:
    output = summary.io.output
    log = summary.io.log
    if output:
        source = summary.io.output
        target = source.removesuffix(".md") + f".attempt{attempt}.md"
        try:
            shutil.copyfile(source, target)
        except OSError:
            # Best-effort: archiving a truncated attempt's artifacts must never
            # fail the run. A missing source or
            # any other I/O error (ENOSPC/EACCES/EDQUOT) is swallowed so the
            # retry loop proceeds and the run fact is still recorded downstream
            # — this call sits outside GateRunner.run()'s own catch-all.
            pass
    if log:
        target = log.removesuffix(".log") + f".attempt{attempt}.log"
        try:
            shutil.copyfile(log, target)
        except OSError:
            pass


def execution_config_projection(
    invocation: ResolvedGateInvocation,
) -> dict[str, Any]:
    """Return the stable four-axis execution projection."""
    return asdict(invocation.exec_config)


def execution_projection(invocation: ResolvedGateInvocation) -> dict[str, Any]:
    """Return public execution evidence, including explicit overrides."""
    return {
        **execution_config_projection(invocation),
        "overridden_axes": sorted(invocation.explicit_axes),
    }


def prompt_identity_projection(
    *,
    prompt_version: str | None,
    effective_prompt_sha256: str | None,
    review_basis_hash: str | None = None,
    input_hash: str | None = None,
    review_policy_id: str | None = None,
    output_contract_version: str | None = None,
    output_contract_sha256: str | None = None,
) -> dict[str, str | None]:
    """Return the stable public prompt and run identity projection."""
    return {
        "prompt_version": prompt_version,
        "effective_prompt_sha256": effective_prompt_sha256,
        "review_basis_hash": review_basis_hash,
        "input_hash": input_hash,
        **{
            name: value
            for name, value in (
                ("review_policy_id", review_policy_id),
                ("output_contract_version", output_contract_version),
                ("output_contract_sha256", output_contract_sha256),
            )
            if value is not None
        },
    }

"""Plain-language audit events.

This module does not open a database connection or start the API. The
repository appends the draft it is given, in the same transaction as the
change the draft describes. Events do not name a person: the application
has no user accounts.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

RUN_CREATED = "run_created"
READINESS_COMPLETED = "readiness_completed"
MIGRATION_COMPLETED = "migration_completed"
VERIFICATION_ATTEMPTED = "verification_attempted"
RESOLUTION_CHANGED = "resolution_changed"
CONFIGURATION_CREATED = "configuration_created"
CONFIGURATION_REVISED = "configuration_revised"
CORRECTION_DRAFT_SAVED = "correction_draft_saved"
REVISED_RUN_CREATED = "revised_run_created"
EXTERNAL_COMPARISON_ATTEMPTED = "external_comparison_attempted"

EVENT_TYPES = (
    RUN_CREATED,
    READINESS_COMPLETED,
    MIGRATION_COMPLETED,
    VERIFICATION_ATTEMPTED,
    RESOLUTION_CHANGED,
    CONFIGURATION_CREATED,
    CONFIGURATION_REVISED,
    CORRECTION_DRAFT_SAVED,
    REVISED_RUN_CREATED,
    EXTERNAL_COMPARISON_ATTEMPTED,
)

AuditValue = str | int | None | list[str]
AuditValues = dict[str, AuditValue]

_RESOLUTION_LABELS = {
    "unreviewed": "Unreviewed",
    "confirmed-defect": "Confirmed defect",
    "false-positive": "False positive",
    "accepted": "Accepted",
}

_COUNT_FIELDS = (
    "records_read",
    "readiness_rejected",
    "transformation_rejected",
    "blocked_at_load",
    "loaded",
)


@dataclass(frozen=True)
class AuditDraft:
    occurred_at: str
    event_type: str
    run_id: str | None
    issue_id: str | None
    summary: str
    previous_values: AuditValues | None
    new_values: AuditValues | None
    configuration_id: str | None = None
    revision_id: str | None = None


def run_created(
    *,
    occurred_at: str,
    run_id: str,
    name: str,
    source_file_name: str | None,
    profile_id: str,
    profile_version: str,
    engine_version: str,
    configuration_id: str | None = None,
    configuration_revision_id: str | None = None,
    configuration_content_hash: str | None = None,
    revised_from_run_id: str | None = None,
    correction_generation: int | None = None,
) -> AuditDraft:
    file_name = source_file_name or "an unnamed file"
    summary = (
        f"Run {run_id} '{name}' was created from {file_name} "
        f"using profile {profile_id} version {profile_version} "
        f"and engine {engine_version}."
    )
    new_values: AuditValues = {
        "name": name,
        "source_file_name": source_file_name,
        "profile_id": profile_id,
        "profile_version": profile_version,
        "engine_version": engine_version,
    }
    if configuration_revision_id is not None:
        summary += (
            f" Configuration {configuration_id} revision {configuration_revision_id} "
            "was confirmed for this file."
        )
        new_values["configuration_id"] = configuration_id
        new_values["configuration_revision_id"] = configuration_revision_id
        new_values["configuration_content_hash"] = configuration_content_hash
    if revised_from_run_id is not None:
        summary += (
            f" This is revised input version {correction_generation} from run "
            f"{revised_from_run_id}. That run was not modified."
        )
        new_values["revised_from_run_id"] = revised_from_run_id
        new_values["correction_generation"] = correction_generation
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=RUN_CREATED,
        run_id=run_id,
        issue_id=None,
        summary=summary,
        previous_values=None,
        new_values=new_values,
    )


def configuration_created(
    *,
    occurred_at: str,
    configuration_id: str,
    revision_id: str,
    revision_number: int,
    name: str,
    profile_id: str,
    profile_version: str,
    content_hash: str,
    copied_from_revision_id: str | None = None,
) -> AuditDraft:
    summary = (
        f"Configuration {configuration_id} '{name}' was saved as revision "
        f"{revision_number} ({revision_id}) for profile {profile_id} "
        f"version {profile_version}."
    )
    if copied_from_revision_id is not None:
        summary += f" It was copied from revision {copied_from_revision_id}."
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=CONFIGURATION_CREATED,
        run_id=None,
        issue_id=None,
        configuration_id=configuration_id,
        revision_id=revision_id,
        summary=summary,
        previous_values=None,
        new_values={
            "name": name,
            "revision_id": revision_id,
            "revision_number": revision_number,
            "content_hash": content_hash,
            "profile_id": profile_id,
            "profile_version": profile_version,
            "copied_from_revision_id": copied_from_revision_id,
        },
    )


def configuration_revised(
    *,
    occurred_at: str,
    configuration_id: str,
    revision_id: str,
    revision_number: int,
    name: str,
    content_hash: str,
    previous_revision_id: str,
    previous_revision_number: int,
    previous_name: str,
    previous_content_hash: str,
) -> AuditDraft:
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=CONFIGURATION_REVISED,
        run_id=None,
        issue_id=None,
        configuration_id=configuration_id,
        revision_id=revision_id,
        summary=(
            f"Configuration {configuration_id} '{name}' gained revision "
            f"{revision_number} ({revision_id}). The previous revision was "
            f"{previous_revision_number} ({previous_revision_id})."
        ),
        previous_values={
            "name": previous_name,
            "revision_id": previous_revision_id,
            "revision_number": previous_revision_number,
            "content_hash": previous_content_hash,
        },
        new_values={
            "name": name,
            "revision_id": revision_id,
            "revision_number": revision_number,
            "content_hash": content_hash,
        },
    )


def readiness_completed(
    *,
    occurred_at: str,
    run_id: str,
    status: str,
    records_read: int,
    readiness_rejected: int,
) -> AuditDraft:
    eligible = records_read - readiness_rejected
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=READINESS_COMPLETED,
        run_id=run_id,
        issue_id=None,
        summary=(
            f"Readiness finished for run {run_id}. "
            f"{records_read} records were read, {readiness_rejected} were rejected, "
            f"and {eligible} remain eligible. Status is {status}."
        ),
        previous_values=None,
        new_values={
            "status": status,
            "records_read": records_read,
            "readiness_rejected": readiness_rejected,
            "records_eligible": eligible,
        },
    )


def migration_completed(
    *,
    occurred_at: str,
    run_id: str,
    previous_status: str,
    new_status: str,
    previous_counts: Mapping[str, int],
    new_counts: Mapping[str, int],
) -> AuditDraft:
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=MIGRATION_COMPLETED,
        run_id=run_id,
        issue_id=None,
        summary=(
            f"Migration finished for run {run_id}. "
            f"Status changed from {previous_status} to {new_status}. "
            f"Loaded {new_counts['loaded']}, "
            f"blocked at load {new_counts['blocked_at_load']}, "
            f"and transformation rejected {new_counts['transformation_rejected']}."
        ),
        previous_values={"status": previous_status, **_counts(previous_counts)},
        new_values={"status": new_status, **_counts(new_counts)},
    )


def verification_attempted(
    *,
    occurred_at: str,
    run_id: str,
    previous_status: str,
    outcome: str,
    summary: str,
    counts: Mapping[str, int] | None,
    removed_issue_ids: Sequence[str],
    historical_issue_ids: Sequence[str],
) -> AuditDraft:
    text = f"Verification for run {run_id} finished as {outcome}. {summary}"
    if removed_issue_ids:
        text += (
            " Removed obsolete unreviewed issues: "
            + ", ".join(removed_issue_ids)
            + "."
        )
    if historical_issue_ids:
        text += (
            " Kept earlier findings that are no longer reported: "
            + ", ".join(historical_issue_ids)
            + "."
        )
    new_values: AuditValues = {
        "outcome": outcome,
        "verification_status": outcome,
        "summary": summary,
    }
    if counts is not None:
        new_values.update(
            {
                "expected_records": counts["expected_records"],
                "target_records_found": counts["target_records_found"],
                "matching": counts["matching"],
                "missing": counts["missing"],
                "unexpected": counts["unexpected"],
                "changed": counts["changed"],
            }
        )
    if removed_issue_ids:
        new_values["removed_issue_ids"] = list(removed_issue_ids)
    if historical_issue_ids:
        new_values["historical_issue_ids"] = list(historical_issue_ids)
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=VERIFICATION_ATTEMPTED,
        run_id=run_id,
        issue_id=None,
        summary=text,
        previous_values={"verification_status": previous_status},
        new_values=new_values,
    )


def external_comparison_attempted(
    *,
    occurred_at: str,
    run_id: str,
    previous_outcome: str | None,
    outcome: str,
    summary: str,
    content_hash: str,
    mapping_hash: str,
    snapshot_content_hash: str,
    counts: Mapping[str, int] | None,
    removed_issue_ids: Sequence[str],
    historical_issue_ids: Sequence[str],
) -> AuditDraft:
    """Record an exported-file comparison. This is not internal verification."""
    text = (
        f"External comparison for run {run_id} finished as {outcome}. {summary} "
        "This compared an exported file with the stored expectation. "
        "It did not read or change the loaded destination, the migration counts, "
        "or the expectation snapshot."
    )
    if removed_issue_ids:
        text += (
            " Removed obsolete unreviewed external findings: "
            + ", ".join(removed_issue_ids)
            + "."
        )
    if historical_issue_ids:
        text += (
            " Kept earlier external findings that are no longer reported: "
            + ", ".join(historical_issue_ids)
            + "."
        )
    new_values: AuditValues = {
        "comparison_source": "external-csv",
        "outcome": outcome,
        "summary": summary,
        "content_hash": content_hash,
        "mapping_hash": mapping_hash,
        "snapshot_content_hash": snapshot_content_hash,
    }
    if counts is not None:
        new_values.update(
            {
                "expected_records": counts["expected_records"],
                "target_records_found": counts["target_records_found"],
                "matching": counts["matching"],
                "missing": counts["missing"],
                "unexpected": counts["unexpected"],
                "changed": counts["changed"],
            }
        )
    if removed_issue_ids:
        new_values["removed_issue_ids"] = list(removed_issue_ids)
    if historical_issue_ids:
        new_values["historical_issue_ids"] = list(historical_issue_ids)
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=EXTERNAL_COMPARISON_ATTEMPTED,
        run_id=run_id,
        issue_id=None,
        summary=text,
        previous_values=(
            None
            if previous_outcome is None
            else {"external_comparison_outcome": previous_outcome}
        ),
        new_values=new_values,
    )


def resolution_changed(
    *,
    occurred_at: str,
    run_id: str,
    issue_id: str,
    record_key: str,
    previous_resolution: str,
    previous_note: str,
    new_resolution: str,
    new_note: str,
) -> AuditDraft:
    parts: list[str] = []
    if previous_resolution != new_resolution:
        parts.append(
            "Resolution changed from "
            f"{_label(previous_resolution)} to {_label(new_resolution)}."
        )
    if previous_note != new_note:
        parts.append("The note was updated.")
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=RESOLUTION_CHANGED,
        run_id=run_id,
        issue_id=issue_id,
        summary=f"Issue {issue_id} ({record_key}). " + " ".join(parts),
        previous_values={
            "resolution": previous_resolution,
            "note": previous_note,
        },
        new_values={
            "resolution": new_resolution,
            "note": new_note,
        },
    )


def correction_draft_saved(
    *,
    occurred_at: str,
    run_id: str,
    previous_generation: int | None,
    generation: int,
    previous_corrections: list[str] | None,
    corrections: list[str],
) -> AuditDraft:
    """Record a draft save. This event does not mean a migration was changed."""
    if len(corrections) == 0:
        summary = (
            f"Source correction draft for run {run_id} was cleared. "
            f"Version {generation} has no field corrections and cannot create "
            "a revised migration. Stored source records and the migration were "
            "not changed. A review note is not a source correction."
        )
    else:
        summary = (
            f"Source correction draft for run {run_id} is now version {generation} "
            f"with {len(corrections)} field correction"
            f"{'' if len(corrections) == 1 else 's'}. "
            "Stored source records and the migration were not changed. "
            "A review note is not a source correction."
        )
    previous = None
    if previous_generation is not None:
        previous = {
            "generation": previous_generation,
            "corrections": previous_corrections or [],
        }
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=CORRECTION_DRAFT_SAVED,
        run_id=run_id,
        issue_id=None,
        summary=summary,
        previous_values=previous,
        new_values={"generation": generation, "corrections": corrections},
    )


def revised_run_created(
    *,
    occurred_at: str,
    run_id: str,
    generation: int,
    revised_run_id: str,
    revised_input_id: str,
    content_hash: str,
    migration_started: bool,
) -> AuditDraft:
    """Record that a new run was created. The source run stays as it was."""
    started = (
        "Readiness and migration ran on the revised input."
        if migration_started
        else "Readiness ran on the revised input. No record was eligible, so migration did not start."
    )
    return AuditDraft(
        occurred_at=occurred_at,
        event_type=REVISED_RUN_CREATED,
        run_id=run_id,
        issue_id=None,
        summary=(
            f"Correction version {generation} created revised migration {revised_run_id} "
            f"({revised_input_id}). Run {run_id} was not modified. {started} "
            "Verification was not run."
        ),
        previous_values=None,
        new_values={
            "generation": generation,
            "revised_run_id": revised_run_id,
            "revised_input_id": revised_input_id,
            "content_hash": content_hash,
            "migration_started": "true" if migration_started else "false",
        },
    )


def _label(resolution: str) -> str:
    return _RESOLUTION_LABELS.get(resolution, resolution)


def _counts(counts: Mapping[str, int]) -> AuditValues:
    return {name: counts[name] for name in _COUNT_FIELDS}

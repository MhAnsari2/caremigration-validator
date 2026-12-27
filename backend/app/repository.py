"""PostgreSQL persistence for runs, issues, expectation snapshots, and configurations.

This module reads and writes rows. It does not transform records, validate a
mapping, or decide whether a record is valid. Transformation lives in
app.transformation, and the snapshot document is built before it is stored.
"""

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum

from psycopg import Connection, IsolationLevel
from psycopg.rows import dict_row
from psycopg.types.json import Json

from app.audit import EVENT_TYPES, AuditDraft
from app.db import get_pool
from app.expectation import (
    ExpectationIntegrityError,
    ExpectationRecord,
    ExpectationSnapshot,
    require_stored_content_hash,
)
from app.models import (
    PHASE_ORDER,
    AuditEvent,
    ConfigurationAuditEvent,
    ExternalComparison,
    ExternalComparisonAttempt,
    ExternalComparisonIssue,
    ExternalFieldRule,
    ExternalRepresentation,
    IssuePhase,
    LoadingIssue,
    MigrationIssue,
    MigrationMetrics,
    ReadinessIssue,
    ResolutionStatus,
    Run,
    RunStatus,
    Severity,
    TransformationIssue,
    VerificationAttempt,
    VerificationFinding,
    VerificationIssue,
    VerificationMetrics,
    VerificationStatus,
)
from app.source_record import IngestedSource, SourceRecord, SourceValue

# Serializes run-id allocation for the one-analyst MVP. Released at transaction end.
_ADVISORY_LOCK_KEY = 614006
# Serializes the forward-only issue-id sequence check. Distinct from the run lock.
_ISSUE_ID_LOCK_KEY = 614007


@dataclass(frozen=True)
class RevisionRow:
    id: str
    configuration_id: str
    revision_number: int
    name: str
    created_at: str
    content_hash: str
    profile_id: str
    profile_version: str
    source_headers: tuple[str, ...]
    original_headers: tuple[str, ...]
    document: dict
    parent_revision_id: str | None
    copied_from_revision_id: str | None
    configuration_created_at: str


@dataclass(frozen=True)
class CorrectionItemRow:
    record_number: int
    source_line: int
    field_name: str
    original_value: str
    corrected_value: str
    reason: str


@dataclass(frozen=True)
class CorrectionDraftRow:
    run_id: str
    generation: int
    items: tuple[CorrectionItemRow, ...]


@dataclass(frozen=True)
class RevisedInputRow:
    id: str
    source_run_id: str
    revised_run_id: str
    generation: int
    content_hash: str


_RUN_COLUMNS = """
    id, name, status, created_at, source_file_name, profile_id, profile_version,
    engine_version, records_read, readiness_rejected, transformation_rejected,
    blocked_at_load, loaded, verification_status, expected_records,
    target_records_found, matching, missing, unexpected, changed, error_message,
    verification_error, revised_from_run_id, revised_input_id
"""

_ISSUE_COLUMNS = """
    id, run_id, phase, record_key, check_id, check_name, explanation, severity,
    resolution, note, field, source_value, output_constraint, database_constraint,
    attempted_value, finding, expected_value, found_value, verification_current,
    record_number, source_line
"""


class Repository:
    @contextmanager
    def transaction(self, *, repeatable_read: bool = False) -> Iterator[Connection]:
        with get_pool().connection() as conn:
            conn.row_factory = dict_row
            previous = conn.isolation_level
            if repeatable_read:
                conn.isolation_level = IsolationLevel.REPEATABLE_READ
            try:
                with conn.transaction():
                    yield conn
            finally:
                conn.isolation_level = previous

    def list_runs(self) -> list[Run]:
        with self.transaction(repeatable_read=True) as conn:
            return self.fetch_runs(conn)

    def get_run(self, run_id: str) -> Run | None:
        with self.transaction(repeatable_read=True) as conn:
            return self.fetch_run(conn, run_id)

    def list_issues(
        self,
        run_id: str,
        *,
        phase: IssuePhase | None = None,
        severity: Severity | None = None,
        resolution: ResolutionStatus | None = None,
        search: str = "",
    ) -> list[MigrationIssue]:
        with self.transaction() as conn:
            return self.fetch_issues(
                conn,
                run_id,
                phase=phase,
                severity=severity,
                resolution=resolution,
                search=search,
            )

    def get_issue(self, issue_id: str) -> MigrationIssue | None:
        with self.transaction() as conn:
            return self.fetch_issue(conn, issue_id)

    def update_issue(
        self,
        issue_id: str,
        *,
        resolution: ResolutionStatus | None,
        note: str | None,
    ) -> MigrationIssue:
        with self.transaction() as conn:
            return self.write_issue_resolution(
                conn, issue_id, resolution=resolution, note=note
            )

    def lock_issue(self, conn: Connection, issue_id: str) -> MigrationIssue | None:
        """Lock one issue row and return it, or None when it is absent."""
        row = conn.execute(
            f"""
            SELECT {_ISSUE_COLUMNS}
            FROM application.issues
            WHERE id = %s
            FOR UPDATE
            """,
            (issue_id,),
        ).fetchone()
        if row is None:
            return None
        return _issue_from_row(row)

    def write_issue_resolution(
        self,
        conn: Connection,
        issue_id: str,
        *,
        resolution: ResolutionStatus | None,
        note: str | None,
    ) -> MigrationIssue:
        """Write a resolution, a note, or both. Omitted fields stay as stored."""
        row = conn.execute(
            f"""
            UPDATE application.issues
            SET resolution = COALESCE(%(resolution)s, resolution),
                note = COALESCE(%(note)s, note)
            WHERE id = %(id)s
            RETURNING {_ISSUE_COLUMNS}
            """,
            {
                "id": issue_id,
                "resolution": None if resolution is None else _text(resolution),
                "note": note,
            },
        ).fetchone()
        if row is None:
            raise KeyError(issue_id)
        return _issue_from_row(row)

    def append_audit_event(self, conn: Connection, event: AuditDraft) -> None:
        """Insert one audit event. The caller owns the transaction."""
        if event.event_type not in EVENT_TYPES:
            raise ValueError(f"Unknown audit event type '{event.event_type}'.")
        if not event.summary:
            raise ValueError("An audit event needs a summary.")
        conn.execute(
            """
            INSERT INTO application.audit_events (
                occurred_at, event_type, run_id, issue_id, summary,
                previous_values, new_values, configuration_id, revision_id
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                _parse_utc(event.occurred_at),
                event.event_type,
                event.run_id,
                event.issue_id,
                event.summary,
                None if event.previous_values is None else Json(event.previous_values),
                None if event.new_values is None else Json(event.new_values),
                event.configuration_id,
                event.revision_id,
            ),
        )

    def list_audit_events(self, run_id: str) -> list[AuditEvent]:
        with self.transaction() as conn:
            return self.fetch_audit_events(conn, run_id)

    def fetch_audit_events(self, conn: Connection, run_id: str) -> list[AuditEvent]:
        rows = conn.execute(
            """
            SELECT id, occurred_at, event_type, run_id, issue_id, summary,
                   previous_values, new_values
            FROM application.audit_events
            WHERE run_id = %s
            ORDER BY id
            """,
            (run_id,),
        ).fetchall()
        return [_audit_from_row(row) for row in rows]

    def allocate_run_id(self, conn: Connection) -> str:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_ADVISORY_LOCK_KEY,))
        run_number = _next_numeric_id(conn, "application.runs", "run-")
        return f"run-{run_number}"

    def allocate_issue_ids(self, conn: Connection, count: int) -> list[str]:
        """Reserve `count` issue ids from the durable issue-id sequence.

        Callers insert them in pipeline order. The sequence only moves
        forward, including after a restart, a rollback, or a deleted row, so
        an id that has already been issued is not issued again. Ids already
        stored are left as they are. The lock covers the catch-up check and
        the allocation together.
        """
        if count < 0:
            raise ValueError("issue id count cannot be negative")
        if count == 0:
            return []
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_ISSUE_ID_LOCK_KEY,))
        self.advance_issue_id_sequence(conn)
        rows = conn.execute(
            """
            SELECT nextval('application.issue_id_seq') AS issue_number
            FROM generate_series(1, %s)
            """,
            (count,),
        ).fetchall()
        return [f"iss-{int(row['issue_number']):03d}" for row in rows]

    def advance_issue_id_sequence(self, conn: Connection) -> None:
        """Move the issue-id sequence forward past ids already stored.

        Never moves it backward. Callers that allocate take the same lock
        before this check so the catch-up and `nextval` stay one step.
        """
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_ISSUE_ID_LOCK_KEY,))
        sequence = conn.execute(
            "SELECT last_value, is_called FROM application.issue_id_seq"
        ).fetchone()
        stored = conn.execute(
            """
            SELECT COALESCE(
                MAX(CAST(substring(id FROM 5) AS integer)),
                0
            ) AS highest
            FROM application.issues
            WHERE id ~ '^iss-[0-9]+$'
            """
        ).fetchone()
        last_value = int(sequence["last_value"])
        next_value = last_value + 1 if sequence["is_called"] else last_value
        floor = max(next_value, int(stored["highest"]) + 1)
        if floor == next_value:
            return
        conn.execute(
            "SELECT setval('application.issue_id_seq', %s, true)",
            (floor - 1,),
        )

    def insert_run(self, conn: Connection, run: Run) -> None:
        conn.execute(_INSERT_RUN, _run_params(run))
        _insert_attempts(conn, run)

    def insert_issue(self, conn: Connection, issue: MigrationIssue) -> None:
        conn.execute(_INSERT_ISSUE, _issue_params(issue))

    def delete_blank_obsolete_verification_issues(
        self,
        conn: Connection,
        issue_ids: Sequence[str],
        *,
        phase: str = "verification",
    ) -> tuple[list[str], list[VerificationIssue | ExternalComparisonIssue]]:
        """Lock obsolete findings and delete only those still blank.

        The comparison may have read the row before an analyst saved a
        resolution or a note. This locks the row and decides again. A blank
        unreviewed finding is deleted. Any other finding is returned unchanged
        so the caller can mark it no longer reported without writing the
        resolution or the note. Returns the deleted ids and the kept issues.
        """
        if not issue_ids:
            return [], []
        rows = conn.execute(
            f"""
            SELECT {_ISSUE_COLUMNS}
            FROM application.issues
            WHERE phase = %s AND id = ANY(%s)
            ORDER BY id
            FOR UPDATE
            """,
            (phase, list(issue_ids)),
        ).fetchall()
        delete_ids: list[str] = []
        kept: list[VerificationIssue | ExternalComparisonIssue] = []
        for row in rows:
            issue = _issue_from_row(row)
            if not isinstance(issue, (VerificationIssue, ExternalComparisonIssue)):
                continue
            if (
                issue.resolution == ResolutionStatus.UNREVIEWED
                and issue.note.strip() == ""
            ):
                delete_ids.append(issue.id)
            else:
                kept.append(issue)
        if delete_ids:
            conn.execute(
                """
                DELETE FROM application.issues
                WHERE phase = %s AND id = ANY(%s)
                """,
                (phase, delete_ids),
            )
        return delete_ids, kept

    def append_external_comparison_attempt(
        self, conn: Connection, run_id: str, attempt: ExternalComparisonAttempt
    ) -> None:
        """Insert one attempt. Earlier attempts are not updated."""
        position = conn.execute(
            """
            SELECT COALESCE(MAX(position) + 1, 0) AS position
            FROM application.external_comparison_attempts
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
        metrics = attempt.metrics
        conn.execute(
            """
            INSERT INTO application.external_comparison_attempts (
                run_id, position, attempted_at, outcome, summary, file_name,
                byte_size, content_hash, mapping_hash, representation,
                snapshot_content_hash, profile_id, profile_version, key_field,
                comparison_source, expected_records, target_records_found,
                matching, missing, unexpected, changed
            ) VALUES (
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, %s
            )
            """,
            (
                run_id,
                int(position["position"]),
                _parse_utc(attempt.attempted_at),
                _text(attempt.outcome),
                attempt.summary,
                attempt.file_name,
                attempt.byte_size,
                attempt.content_hash,
                attempt.mapping_hash,
                Json(attempt.representation.model_dump()),
                attempt.snapshot_content_hash,
                attempt.profile_id,
                attempt.profile_version,
                attempt.key_field,
                attempt.comparison_source,
                None if metrics is None else metrics.expected_records,
                None if metrics is None else metrics.target_records_found,
                None if metrics is None else metrics.matching,
                None if metrics is None else metrics.missing,
                None if metrics is None else metrics.unexpected,
                None if metrics is None else metrics.changed,
            ),
        )

    def refresh_verification_issue(
        self, conn: Connection, issue: VerificationIssue | ExternalComparisonIssue
    ) -> None:
        """Refresh comparison text. Resolution and note are left as stored."""
        cursor = conn.execute(
            """
            UPDATE application.issues
            SET check_name = %(check_name)s,
                explanation = %(explanation)s,
                severity = %(severity)s,
                expected_value = %(expected_value)s,
                found_value = %(found_value)s,
                verification_current = %(verification_current)s
            WHERE id = %(id)s
              AND run_id = %(run_id)s
              AND phase = %(phase)s
              AND record_key = %(record_key)s
              AND finding = %(finding)s
              AND field = %(field)s
            """,
            {
                "id": issue.id,
                "run_id": issue.run_id,
                "phase": _text(issue.phase),
                "record_key": issue.record_key,
                "finding": _text(issue.finding),
                "field": issue.field,
                "check_name": issue.check_name,
                "explanation": issue.explanation,
                "severity": _text(issue.severity),
                "expected_value": issue.expected_value,
                "found_value": issue.found_value,
                "verification_current": issue.current,
            },
        )
        if cursor.rowcount != 1:
            raise KeyError(issue.id)

    def insert_ingested_source(
        self,
        conn: Connection,
        run_id: str,
        ingested: IngestedSource,
        eligibility: Mapping[int, bool] | None = None,
        original_headers: Sequence[str] | None = None,
        column_mapping: dict | None = None,
        configuration_id: str | None = None,
        configuration_revision_id: str | None = None,
        configuration_content_hash: str | None = None,
    ) -> None:
        """Store records already parsed by ingestion.

        `eligibility` is omitted for a source batch that readiness has not
        judged. When it is present, every record is marked true or false.
        This method does not decide those flags.
        """
        if eligibility is not None:
            expected = {record.record_number for record in ingested.records}
            if set(eligibility) != expected or any(
                not isinstance(eligibility[number], bool) for number in expected
            ):
                raise ValueError(
                    "readiness eligibility must mark every source record true or false"
                )
        if column_mapping is not None and original_headers is None:
            raise ValueError("a column mapping requires the original header text")
        configuration_fields = (
            configuration_id,
            configuration_revision_id,
            configuration_content_hash,
        )
        if any(value is not None for value in configuration_fields) and (
            any(value is None for value in configuration_fields) or column_mapping is None
        ):
            raise ValueError(
                "a configuration reference requires its id, revision, content hash, and mapping"
            )
        if original_headers is not None and len(original_headers) != len(ingested.headers):
            raise ValueError("original headers must align with stripped headers")
        conn.execute(
            """
            INSERT INTO application.source_batches (
                run_id, profile_id, profile_version, byte_size, record_count, headers,
                original_headers, column_mapping, configuration_id,
                configuration_revision_id, configuration_content_hash
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                run_id,
                ingested.profile_id,
                ingested.profile_version,
                ingested.byte_size,
                len(ingested.records),
                Json(list(ingested.headers)),
                None if original_headers is None else Json(list(original_headers)),
                None if column_mapping is None else Json(column_mapping),
                None if configuration_id is None else configuration_id,
                None if configuration_revision_id is None else configuration_revision_id,
                None
                if configuration_content_hash is None
                else configuration_content_hash,
            ),
        )
        for record in ingested.records:
            conn.execute(
                """
                INSERT INTO application.source_records (
                    run_id, record_number, source_line, fields, readiness_eligible
                ) VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    run_id,
                    record.record_number,
                    record.source_line,
                    Json(
                        [
                            {
                                "name": item.name,
                                "value": item.value,
                                "column_index": item.column_index,
                            }
                            for item in record.values
                        ]
                    ),
                    None
                    if eligibility is None
                    else eligibility[record.record_number],
                ),
            )

    def has_ingested_source(self, conn: Connection, run_id: str) -> bool:
        row = conn.execute(
            "SELECT 1 AS present FROM application.source_batches WHERE run_id = %s",
            (run_id,),
        ).fetchone()
        return row is not None

    def fetch_correction_draft(
        self, conn: Connection, run_id: str, *, for_update: bool = False
    ) -> CorrectionDraftRow | None:
        lock = " FOR UPDATE" if for_update else ""
        row = conn.execute(
            f"""
            SELECT run_id, generation
            FROM application.source_correction_drafts
            WHERE run_id = %s
            {lock}
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        items = conn.execute(
            """
            SELECT record_number, source_line, field_name, original_value,
                   corrected_value, reason
            FROM application.source_correction_items
            WHERE run_id = %s
            ORDER BY record_number, field_name
            """,
            (run_id,),
        ).fetchall()
        return CorrectionDraftRow(
            run_id=row["run_id"],
            generation=int(row["generation"]),
            items=tuple(_correction_item_from_row(item) for item in items),
        )

    def replace_correction_draft(
        self,
        conn: Connection,
        run_id: str,
        generation: int,
        updated_at: str,
        items: Sequence[CorrectionItemRow],
    ) -> None:
        """Replace the current draft. This does not write source records."""
        conn.execute(
            "DELETE FROM application.source_correction_drafts WHERE run_id = %s",
            (run_id,),
        )
        conn.execute(
            """
            INSERT INTO application.source_correction_drafts (
                run_id, generation, updated_at
            ) VALUES (%s, %s, %s)
            """,
            (run_id, generation, _parse_utc(updated_at)),
        )
        for item in items:
            conn.execute(
                """
                INSERT INTO application.source_correction_items (
                    run_id, record_number, source_line, field_name,
                    original_value, corrected_value, reason
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    run_id,
                    item.record_number,
                    item.source_line,
                    item.field_name,
                    item.original_value,
                    item.corrected_value,
                    item.reason,
                ),
            )

    def list_revised_inputs(
        self, conn: Connection, source_run_id: str
    ) -> list[RevisedInputRow]:
        rows = conn.execute(
            """
            SELECT id, source_run_id, revised_run_id, generation, content_hash
            FROM application.revised_inputs
            WHERE source_run_id = %s
            ORDER BY generation
            """,
            (source_run_id,),
        ).fetchall()
        return [_revised_input_from_row(row) for row in rows]

    def find_revised_input(
        self, conn: Connection, source_run_id: str, generation: int
    ) -> RevisedInputRow | None:
        row = conn.execute(
            """
            SELECT id, source_run_id, revised_run_id, generation, content_hash
            FROM application.revised_inputs
            WHERE source_run_id = %s AND generation = %s
            """,
            (source_run_id, generation),
        ).fetchone()
        if row is None:
            return None
        return _revised_input_from_row(row)

    def allocate_revised_input_id(self, conn: Connection) -> str:
        row = conn.execute(
            "SELECT nextval('application.revised_input_id_seq') AS n"
        ).fetchone()
        return f"rin-{int(row['n'])}"

    def insert_revised_input(
        self,
        conn: Connection,
        *,
        revised_input_id: str,
        source_run_id: str,
        revised_run_id: str,
        generation: int,
        content_hash: str,
        created_at: str,
        corrections: Sequence[CorrectionItemRow],
    ) -> None:
        conn.execute(
            """
            INSERT INTO application.revised_inputs (
                id, source_run_id, revised_run_id, generation, content_hash, created_at
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                revised_input_id,
                source_run_id,
                revised_run_id,
                generation,
                content_hash,
                _parse_utc(created_at),
            ),
        )
        for item in corrections:
            conn.execute(
                """
                INSERT INTO application.revised_input_corrections (
                    revised_input_id, record_number, source_line, field_name,
                    original_value, corrected_value, reason
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    revised_input_id,
                    item.record_number,
                    item.source_line,
                    item.field_name,
                    item.original_value,
                    item.corrected_value,
                    item.reason,
                ),
            )

    def link_revised_run(
        self,
        conn: Connection,
        run_id: str,
        parent_run_id: str,
        revised_input_id: str,
    ) -> None:
        """Point a new run at its parent and revised input. Does not touch the parent."""
        conn.execute(
            """
            UPDATE application.runs
            SET revised_from_run_id = %s,
                revised_input_id = %s
            WHERE id = %s
            """,
            (parent_run_id, revised_input_id, run_id),
        )

    def fetch_readiness_eligibility(
        self, conn: Connection, run_id: str
    ) -> tuple[tuple[int, bool | None], ...]:
        """Record number and eligibility flag, in file order, on this connection."""
        rows = conn.execute(
            """
            SELECT record_number, readiness_eligible
            FROM application.source_records
            WHERE run_id = %s
            ORDER BY record_number
            """,
            (run_id,),
        ).fetchall()
        return tuple(
            (row["record_number"], row["readiness_eligible"]) for row in rows
        )

    def list_readiness_eligibility(
        self, run_id: str
    ) -> tuple[tuple[int, bool | None], ...]:
        """Record number and eligibility flag, in file order.

        None means readiness has not judged that stored record.
        """
        with self.transaction() as conn:
            return self.fetch_readiness_eligibility(conn, run_id)

    def get_ingested_source(self, run_id: str) -> IngestedSource | None:
        with self.transaction() as conn:
            return self.fetch_ingested_source(conn, run_id)

    def fetch_ingested_source(
        self, conn: Connection, run_id: str
    ) -> IngestedSource | None:
        batch = conn.execute(
            """
            SELECT run_id, profile_id, profile_version, byte_size, record_count, headers
            FROM application.source_batches
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
        if batch is None:
            return None
        rows = conn.execute(
            """
            SELECT record_number, source_line, fields
            FROM application.source_records
            WHERE run_id = %s
            ORDER BY record_number
            """,
            (run_id,),
        ).fetchall()
        return _ingested_from_rows(batch, rows)

    def fetch_mapping_provenance(
        self, conn: Connection, run_id: str
    ) -> tuple[tuple[str, ...] | None, dict | None]:
        """Original header text and the stored mapping. Both are null for a strict run."""
        row = conn.execute(
            """
            SELECT original_headers, column_mapping
            FROM application.source_batches
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            return (None, None)
        original = row["original_headers"]
        mapping = row["column_mapping"]
        headers = None if original is None else tuple(str(item) for item in original)
        if mapping is not None and not isinstance(mapping, dict):
            raise ValueError("stored column mapping must be an object")
        return (headers, mapping)

    def insert_expectation_snapshot(
        self, conn: Connection, run_id: str, snapshot: ExpectationSnapshot
    ) -> None:
        """Store a snapshot that transformation already built.

        The content hash is stored as given. This method does not rebuild it.
        """
        if len(snapshot.records) != len({record.record_number for record in snapshot.records}):
            raise ValueError("expectation record numbers must be unique")
        conn.execute(
            """
            INSERT INTO application.expectation_snapshots (
                run_id, profile_id, profile_version, engine_version, content_hash,
                record_count
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                run_id,
                snapshot.profile_id,
                snapshot.profile_version,
                snapshot.engine_version,
                snapshot.content_hash,
                len(snapshot.records),
            ),
        )
        for position, record in enumerate(snapshot.records):
            conn.execute(
                """
                INSERT INTO application.expectation_records (
                    run_id, position, record_number, source_line, values
                ) VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    run_id,
                    position,
                    record.record_number,
                    record.source_line,
                    Json(
                        [
                            {"name": name, "value": value}
                            for name, value in record.values
                        ]
                    ),
                ),
            )

    def get_expectation_snapshot(self, run_id: str) -> ExpectationSnapshot | None:
        """Return the stored snapshot.

        The canonical document is checked against the stored content hash.
        The hash is not replaced, and transformation is not run again.
        """
        with self.transaction() as conn:
            return self.fetch_expectation_snapshot(conn, run_id)

    def fetch_snapshot_content_hash(self, conn: Connection, run_id: str) -> str | None:
        """The stored hash only. This does not recompute or replace it."""
        row = conn.execute(
            """
            SELECT content_hash
            FROM application.expectation_snapshots
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        return row["content_hash"]

    def fetch_expectation_snapshot(
        self, conn: Connection, run_id: str
    ) -> ExpectationSnapshot | None:
        header = conn.execute(
            """
            SELECT profile_id, profile_version, engine_version, content_hash, record_count
            FROM application.expectation_snapshots
            WHERE run_id = %s
            """,
            (run_id,),
        ).fetchone()
        if header is None:
            return None
        rows = conn.execute(
            """
            SELECT record_number, source_line, values
            FROM application.expectation_records
            WHERE run_id = %s
            ORDER BY position
            """,
            (run_id,),
        ).fetchall()
        records = tuple(_expectation_record(row) for row in rows)
        if len(records) != header["record_count"]:
            raise ExpectationIntegrityError(
                f"expectation snapshot for run {run_id} does not contain "
                "its declared records"
            )
        try:
            require_stored_content_hash(
                profile_id=header["profile_id"],
                profile_version=header["profile_version"],
                engine_version=header["engine_version"],
                records=records,
                stored_hash=header["content_hash"],
            )
        except ExpectationIntegrityError as error:
            raise ExpectationIntegrityError(
                f"expectation snapshot for run {run_id} does not match its "
                "stored content hash"
            ) from error
        return ExpectationSnapshot(
            profile_id=header["profile_id"],
            profile_version=header["profile_version"],
            engine_version=header["engine_version"],
            content_hash=header["content_hash"],
            records=records,
        )

    def save_run(self, conn: Connection, run: Run) -> None:
        cursor = conn.execute(
            f"""
            UPDATE application.runs
            SET name = %(name)s,
                status = %(status)s,
                created_at = %(created_at)s,
                source_file_name = %(source_file_name)s,
                profile_id = %(profile_id)s,
                profile_version = %(profile_version)s,
                engine_version = %(engine_version)s,
                records_read = %(records_read)s,
                readiness_rejected = %(readiness_rejected)s,
                transformation_rejected = %(transformation_rejected)s,
                blocked_at_load = %(blocked_at_load)s,
                loaded = %(loaded)s,
                verification_status = %(verification_status)s,
                expected_records = %(expected_records)s,
                target_records_found = %(target_records_found)s,
                matching = %(matching)s,
                missing = %(missing)s,
                unexpected = %(unexpected)s,
                changed = %(changed)s,
                error_message = %(error_message)s,
                verification_error = %(verification_error)s
            WHERE id = %(id)s
            """,
            _run_params(run),
        )
        if cursor.rowcount != 1:
            raise KeyError(run.id)
        conn.execute(
            "DELETE FROM application.verification_attempts WHERE run_id = %s",
            (run.id,),
        )
        _insert_attempts(conn, run)

    def fetch_runs(self, conn: Connection) -> list[Run]:
        return _load_runs(conn)

    def fetch_run(
        self,
        conn: Connection,
        run_id: str,
        *,
        for_update: bool = False,
    ) -> Run | None:
        if not for_update:
            found = _load_runs(conn, run_id)
            return found[0] if found else None
        row = conn.execute(
            f"""
            SELECT {_RUN_COLUMNS},
                   EXISTS (
                       SELECT 1
                       FROM application.source_batches AS source_batch
                       WHERE source_batch.run_id = application.runs.id
                   ) AS source_stored,
                   (
                       SELECT configuration_id
                       FROM application.source_batches
                       WHERE run_id = application.runs.id
                   ) AS configuration_id,
                   (
                       SELECT configuration_revision_id
                       FROM application.source_batches
                       WHERE run_id = application.runs.id
                   ) AS configuration_revision_id,
                   (
                       SELECT configuration_content_hash
                       FROM application.source_batches
                       WHERE run_id = application.runs.id
                   ) AS configuration_content_hash,
                   (
                       SELECT revision.revision_number
                       FROM application.source_batches AS batch
                       JOIN application.configuration_revisions AS revision
                         ON revision.id = batch.configuration_revision_id
                       WHERE batch.run_id = application.runs.id
                   ) AS configuration_revision_number,
                   (
                       SELECT generation
                       FROM application.revised_inputs
                       WHERE id = application.runs.revised_input_id
                   ) AS correction_generation
            FROM application.runs
            WHERE id = %s
            FOR UPDATE
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        attempts = conn.execute(
            """
            SELECT attempted_at, outcome, summary
            FROM application.verification_attempts
            WHERE run_id = %s
            ORDER BY position
            """,
            (run_id,),
        ).fetchall()
        runs = [_run_from_row(row, attempts)]
        _attach_external_comparisons(conn, runs)
        return runs[0]

    def fetch_issues(
        self,
        conn: Connection,
        run_id: str,
        *,
        phase: IssuePhase | None,
        severity: Severity | None,
        resolution: ResolutionStatus | None,
        search: str,
    ) -> list[MigrationIssue]:
        clauses = ["run_id = %(run_id)s"]
        params: dict[str, object] = {"run_id": run_id}
        if phase is not None:
            clauses.append("phase = %(phase)s")
            params["phase"] = _text(phase)
        if severity is not None:
            clauses.append("severity = %(severity)s")
            params["severity"] = _text(severity)
        if resolution is not None:
            clauses.append("resolution = %(resolution)s")
            params["resolution"] = _text(resolution)
        query = search.strip().lower()
        if query:
            clauses.append(
                """(
                    strpos(lower(record_key), %(search)s) > 0
                    OR strpos(lower(check_name), %(search)s) > 0
                    OR strpos(lower(check_id), %(search)s) > 0
                    OR strpos(lower(field), %(search)s) > 0
                )"""
            )
            params["search"] = query
        phase_order = " ".join(
            f"WHEN '{phase_name.value}' THEN {index}"
            for index, phase_name in enumerate(PHASE_ORDER)
        )
        rows = conn.execute(
            f"""
            SELECT {_ISSUE_COLUMNS}
            FROM application.issues
            WHERE {" AND ".join(clauses)}
            ORDER BY CASE phase {phase_order} ELSE {len(PHASE_ORDER)} END,
                     record_key, check_id, id
            """,
            params,
        ).fetchall()
        return [_issue_from_row(row) for row in rows]

    def fetch_issue(self, conn: Connection, issue_id: str) -> MigrationIssue | None:
        row = conn.execute(
            f"SELECT {_ISSUE_COLUMNS} FROM application.issues WHERE id = %s",
            (issue_id,),
        ).fetchone()
        if row is None:
            return None
        return _issue_from_row(row)

    def allocate_configuration_id(self, conn: Connection) -> str:
        row = conn.execute(
            "SELECT nextval('application.configuration_id_seq') AS n"
        ).fetchone()
        return f"cfg-{int(row['n'])}"

    def allocate_revision_id(self, conn: Connection) -> str:
        row = conn.execute(
            "SELECT nextval('application.revision_id_seq') AS n"
        ).fetchone()
        return f"rev-{int(row['n'])}"

    def lock_configuration(self, conn: Connection, configuration_id: str) -> str:
        """Lock one configuration row and return when it was created."""
        row = conn.execute(
            """
            SELECT created_at
            FROM application.migration_configurations
            WHERE id = %s
            FOR UPDATE
            """,
            (configuration_id,),
        ).fetchone()
        if row is None:
            raise KeyError(configuration_id)
        return _format_utc(row["created_at"])

    def insert_configuration(self, conn: Connection, configuration_id: str, created_at: str) -> None:
        conn.execute(
            """
            INSERT INTO application.migration_configurations (id, created_at)
            VALUES (%s, %s)
            """,
            (configuration_id, _parse_utc(created_at)),
        )

    def insert_revision(
        self,
        conn: Connection,
        *,
        revision_id: str,
        configuration_id: str,
        revision_number: int,
        name: str,
        created_at: str,
        content_hash: str,
        profile_id: str,
        profile_version: str,
        source_headers: Sequence[str],
        original_headers: Sequence[str],
        document: dict,
        parent_revision_id: str | None,
        copied_from_revision_id: str | None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO application.configuration_revisions (
                id, configuration_id, revision_number, name, created_at, content_hash,
                profile_id, profile_version, source_headers, original_headers, document,
                parent_revision_id, copied_from_revision_id
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                revision_id,
                configuration_id,
                revision_number,
                name,
                _parse_utc(created_at),
                content_hash,
                profile_id,
                profile_version,
                Json(list(source_headers)),
                Json(list(original_headers)),
                Json(document),
                parent_revision_id,
                copied_from_revision_id,
            ),
        )

    def latest_revision(self, conn: Connection, configuration_id: str) -> RevisionRow | None:
        row = conn.execute(
            f"""
            {_REVISION_SELECT}
            WHERE r.configuration_id = %s
            ORDER BY r.revision_number DESC
            LIMIT 1
            """,
            (configuration_id,),
        ).fetchone()
        if row is None:
            return None
        return _revision_from_row(row)

    def fetch_revision(self, conn: Connection, revision_id: str) -> RevisionRow | None:
        row = conn.execute(
            f"{_REVISION_SELECT} WHERE r.id = %s",
            (revision_id,),
        ).fetchone()
        if row is None:
            return None
        return _revision_from_row(row)

    def list_revisions(self, conn: Connection, configuration_id: str) -> list[RevisionRow]:
        rows = conn.execute(
            f"""
            {_REVISION_SELECT}
            WHERE r.configuration_id = %s
            ORDER BY r.revision_number
            """,
            (configuration_id,),
        ).fetchall()
        return [_revision_from_row(row) for row in rows]

    def list_configurations(self) -> list[RevisionRow]:
        """One row per configuration: its latest revision."""
        with self.transaction() as conn:
            rows = conn.execute(
                f"""
                {_REVISION_SELECT}
                WHERE r.revision_number = (
                    SELECT max(later.revision_number)
                    FROM application.configuration_revisions AS later
                    WHERE later.configuration_id = r.configuration_id
                )
                ORDER BY r.created_at DESC, r.id DESC
                """
            ).fetchall()
        return [_revision_from_row(row) for row in rows]

    def get_revision(self, revision_id: str) -> RevisionRow | None:
        with self.transaction() as conn:
            return self.fetch_revision(conn, revision_id)

    def list_configuration_audit(self, configuration_id: str) -> list[ConfigurationAuditEvent]:
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id, occurred_at, event_type, configuration_id, revision_id,
                       summary, previous_values, new_values
                FROM application.audit_events
                WHERE configuration_id = %s
                ORDER BY id
                """,
                (configuration_id,),
            ).fetchall()
        return [_configuration_audit_from_row(row) for row in rows]


repository = Repository()


_REVISION_SELECT = """
    SELECT
        r.id, r.configuration_id, r.revision_number, r.name, r.created_at,
        r.content_hash, r.profile_id, r.profile_version, r.source_headers,
        r.original_headers, r.document, r.parent_revision_id, r.copied_from_revision_id,
        c.created_at AS configuration_created_at
    FROM application.configuration_revisions AS r
    JOIN application.migration_configurations AS c ON c.id = r.configuration_id
"""


_INSERT_RUN = """
    INSERT INTO application.runs (
        id, name, status, created_at, source_file_name, profile_id, profile_version,
        engine_version, records_read, readiness_rejected, transformation_rejected,
        blocked_at_load, loaded, verification_status, expected_records,
        target_records_found, matching, missing, unexpected, changed, error_message,
        verification_error, revised_from_run_id, revised_input_id
    ) VALUES (
        %(id)s, %(name)s, %(status)s, %(created_at)s, %(source_file_name)s,
        %(profile_id)s, %(profile_version)s, %(engine_version)s, %(records_read)s,
        %(readiness_rejected)s,
        %(transformation_rejected)s, %(blocked_at_load)s, %(loaded)s,
        %(verification_status)s, %(expected_records)s, %(target_records_found)s,
        %(matching)s, %(missing)s, %(unexpected)s, %(changed)s, %(error_message)s,
        %(verification_error)s, %(revised_from_run_id)s, %(revised_input_id)s
    )
"""

_INSERT_ISSUE = """
    INSERT INTO application.issues (
        id, run_id, phase, record_key, check_id, check_name, explanation, severity,
        resolution, note, field, source_value, output_constraint, database_constraint,
        attempted_value, finding, expected_value, found_value, verification_current,
        record_number, source_line
    ) VALUES (
        %(id)s, %(run_id)s, %(phase)s, %(record_key)s, %(check_id)s, %(check_name)s,
        %(explanation)s, %(severity)s, %(resolution)s, %(note)s, %(field)s,
        %(source_value)s, %(output_constraint)s, %(database_constraint)s,
        %(attempted_value)s, %(finding)s, %(expected_value)s, %(found_value)s,
        %(verification_current)s, %(record_number)s, %(source_line)s
    )
"""


def _next_numeric_id(conn: Connection, table: str, prefix: str) -> int:
    if table not in {"application.runs", "application.issues"}:
        raise ValueError(f"Unsupported id table: {table}")
    rows = conn.execute(f"SELECT id FROM {table}").fetchall()
    highest = 0
    for row in rows:
        identifier = str(row["id"])
        if not identifier.startswith(prefix):
            continue
        suffix = identifier[len(prefix) :]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return highest + 1


def _insert_attempts(conn: Connection, run: Run) -> None:
    for position, attempt in enumerate(run.verification_attempts):
        conn.execute(
            """
            INSERT INTO application.verification_attempts (
                run_id, position, attempted_at, outcome, summary
            ) VALUES (%s, %s, %s, %s, %s)
            """,
            (
                run.id,
                position,
                _parse_utc(attempt.attempted_at),
                _text(attempt.outcome),
                attempt.summary,
            ),
        )


def _load_runs(conn: Connection, run_id: str | None = None) -> list[Run]:
    """Read each run and its attempts in one statement, so they share a snapshot."""
    params: dict[str, object] = {}
    where = ""
    if run_id is not None:
        where = "WHERE r.id = %(run_id)s"
        params["run_id"] = run_id
    rows = conn.execute(
        f"""
        SELECT
            r.id, r.name, r.status, r.created_at, r.source_file_name, r.profile_id,
            r.profile_version, r.engine_version, r.records_read, r.readiness_rejected,
            r.transformation_rejected, r.blocked_at_load, r.loaded,
            r.verification_status, r.expected_records, r.target_records_found,
            r.matching, r.missing, r.unexpected, r.changed, r.error_message,
            r.verification_error, r.revised_from_run_id, r.revised_input_id,
            revised_input.generation AS correction_generation,
            EXISTS (
                SELECT 1
                FROM application.source_batches AS stored_batch
                WHERE stored_batch.run_id = r.id
            ) AS source_stored,
            source_batch.configuration_id,
            source_batch.configuration_revision_id,
            source_batch.configuration_content_hash,
            configuration_revision.revision_number AS configuration_revision_number,
            a.position AS attempt_position,
            a.attempted_at AS attempt_attempted_at,
            a.outcome AS attempt_outcome,
            a.summary AS attempt_summary
        FROM application.runs AS r
        LEFT JOIN application.source_batches AS source_batch ON source_batch.run_id = r.id
        LEFT JOIN application.configuration_revisions AS configuration_revision
            ON configuration_revision.id = source_batch.configuration_revision_id
        LEFT JOIN application.revised_inputs AS revised_input
            ON revised_input.id = r.revised_input_id
        LEFT JOIN application.verification_attempts AS a ON a.run_id = r.id
        {where}
        ORDER BY r.created_at DESC, r.id DESC, a.position
        """,
        params,
    ).fetchall()
    runs: list[Run] = []
    attempts: list[dict] = []
    current_id: str | None = None
    current_row: dict | None = None
    for row in rows:
        if row["id"] != current_id:
            if current_row is not None:
                runs.append(_run_from_row(current_row, attempts))
            current_id = row["id"]
            current_row = row
            attempts = []
        if row["attempt_position"] is not None:
            attempts.append(
                {
                    "attempted_at": row["attempt_attempted_at"],
                    "outcome": row["attempt_outcome"],
                    "summary": row["attempt_summary"],
                }
            )
    if current_row is not None:
        runs.append(_run_from_row(current_row, attempts))
    _attach_external_comparisons(conn, runs)
    return runs


def _run_params(run: Run) -> dict[str, object]:
    verification = run.verification
    return {
        "id": run.id,
        "name": run.name,
        "status": _text(run.status),
        "created_at": _parse_utc(run.created_at),
        "source_file_name": run.source_file_name,
        "profile_id": run.profile_id,
        "profile_version": run.profile_version,
        "engine_version": run.engine_version,
        "records_read": run.metrics.records_read,
        "readiness_rejected": run.metrics.readiness_rejected,
        "transformation_rejected": run.metrics.transformation_rejected,
        "blocked_at_load": run.metrics.blocked_at_load,
        "loaded": run.metrics.loaded,
        "verification_status": _text(run.verification_status),
        "expected_records": None if verification is None else verification.expected_records,
        "target_records_found": None
        if verification is None
        else verification.target_records_found,
        "matching": None if verification is None else verification.matching,
        "missing": None if verification is None else verification.missing,
        "unexpected": None if verification is None else verification.unexpected,
        "changed": None if verification is None else verification.changed,
        "error_message": run.error_message,
        "verification_error": run.verification_error,
        "revised_from_run_id": run.revised_from_run_id,
        "revised_input_id": run.revised_input_id,
    }


def _issue_params(issue: MigrationIssue) -> dict[str, object]:
    params: dict[str, object] = {
        "id": issue.id,
        "run_id": issue.run_id,
        "phase": _text(issue.phase),
        "record_key": issue.record_key,
        "check_id": issue.check_id,
        "check_name": issue.check_name,
        "explanation": issue.explanation,
        "severity": _text(issue.severity),
        "resolution": _text(issue.resolution),
        "note": issue.note,
        "field": issue.field,
        "source_value": None,
        "output_constraint": None,
        "database_constraint": None,
        "attempted_value": None,
        "finding": None,
        "expected_value": None,
        "found_value": None,
        "verification_current": None,
        "record_number": issue.record_number,
        "source_line": issue.source_line,
    }
    if isinstance(issue, ReadinessIssue):
        params["source_value"] = issue.source_value
    elif isinstance(issue, TransformationIssue):
        params["source_value"] = issue.source_value
        params["output_constraint"] = issue.output_constraint
    elif isinstance(issue, LoadingIssue):
        params["database_constraint"] = issue.database_constraint
        params["attempted_value"] = issue.attempted_value
    elif isinstance(issue, (VerificationIssue, ExternalComparisonIssue)):
        params["finding"] = _text(issue.finding)
        params["expected_value"] = issue.expected_value
        params["found_value"] = issue.found_value
        params["verification_current"] = issue.current
    else:
        raise TypeError(f"Unsupported issue type: {type(issue)!r}")
    return params


def _run_from_row(row: dict, attempts: list[dict]) -> Run:
    verification = None
    if row["expected_records"] is not None:
        verification = VerificationMetrics(
            expected_records=row["expected_records"],
            target_records_found=row["target_records_found"],
            matching=row["matching"],
            missing=row["missing"],
            unexpected=row["unexpected"],
            changed=row["changed"],
        )
    return Run(
        id=row["id"],
        name=row["name"],
        status=RunStatus(row["status"]),
        created_at=_format_utc(row["created_at"]),
        source_file_name=row["source_file_name"],
        profile_id=row["profile_id"],
        profile_version=row["profile_version"],
        engine_version=row["engine_version"],
        metrics=MigrationMetrics(
            records_read=row["records_read"],
            readiness_rejected=row["readiness_rejected"],
            transformation_rejected=row["transformation_rejected"],
            blocked_at_load=row["blocked_at_load"],
            loaded=row["loaded"],
        ),
        verification_status=VerificationStatus(row["verification_status"]),
        verification=verification,
        verification_attempts=[
            VerificationAttempt(
                attempted_at=_format_utc(item["attempted_at"]),
                outcome=VerificationStatus(item["outcome"]),
                summary=item["summary"],
            )
            for item in attempts
        ],
        error_message=row["error_message"],
        verification_error=row["verification_error"],
        verification_available=True,
        verification_mode=(
            "independent" if row["source_stored"] else "demonstration"
        ),
        configuration_id=row["configuration_id"],
        configuration_revision_id=row["configuration_revision_id"],
        configuration_revision_number=(
            None
            if row["configuration_revision_number"] is None
            else int(row["configuration_revision_number"])
        ),
        configuration_content_hash=row["configuration_content_hash"],
        revised_from_run_id=row["revised_from_run_id"],
        revised_input_id=row["revised_input_id"],
        correction_generation=(
            None
            if row["correction_generation"] is None
            else int(row["correction_generation"])
        ),
    )


def _issue_from_row(row: dict) -> MigrationIssue:
    common = {
        "id": row["id"],
        "run_id": row["run_id"],
        "record_key": row["record_key"],
        "check_id": row["check_id"],
        "check_name": row["check_name"],
        "explanation": row["explanation"],
        "severity": Severity(row["severity"]),
        "resolution": ResolutionStatus(row["resolution"]),
        "note": row["note"],
        "field": row["field"],
        "record_number": None if row["record_number"] is None else int(row["record_number"]),
        "source_line": None if row["source_line"] is None else int(row["source_line"]),
    }
    phase = row["phase"]
    if phase == IssuePhase.READINESS:
        return ReadinessIssue(
            **common,
            phase=IssuePhase.READINESS,
            source_value=row["source_value"],
        )
    if phase == IssuePhase.TRANSFORMATION:
        return TransformationIssue(
            **common,
            phase=IssuePhase.TRANSFORMATION,
            source_value=row["source_value"],
            output_constraint=row["output_constraint"],
        )
    if phase == IssuePhase.LOADING:
        return LoadingIssue(
            **common,
            phase=IssuePhase.LOADING,
            database_constraint=row["database_constraint"],
            attempted_value=row["attempted_value"],
        )
    if phase == IssuePhase.VERIFICATION:
        return VerificationIssue(
            **common,
            phase=IssuePhase.VERIFICATION,
            finding=VerificationFinding(row["finding"]),
            expected_value=row["expected_value"],
            found_value=row["found_value"],
            current=bool(row["verification_current"]),
        )
    if phase == IssuePhase.EXTERNAL_COMPARISON:
        return ExternalComparisonIssue(
            **common,
            phase=IssuePhase.EXTERNAL_COMPARISON,
            finding=VerificationFinding(row["finding"]),
            expected_value=row["expected_value"],
            found_value=row["found_value"],
            current=bool(row["verification_current"]),
        )
    raise ValueError(f"Unknown issue phase '{phase}'")


def _attach_external_comparisons(conn: Connection, runs: list[Run]) -> None:
    if not runs:
        return
    rows = conn.execute(
        """
        SELECT
            run_id, position, attempted_at, outcome, summary, file_name, byte_size,
            content_hash, mapping_hash, representation, snapshot_content_hash,
            profile_id, profile_version, key_field, comparison_source,
            expected_records, target_records_found, matching, missing, unexpected, changed
        FROM application.external_comparison_attempts
        WHERE run_id = ANY(%s)
        ORDER BY run_id, position
        """,
        ([run.id for run in runs],),
    ).fetchall()
    grouped: dict[str, list[ExternalComparisonAttempt]] = {run.id: [] for run in runs}
    for row in rows:
        grouped[str(row["run_id"])].append(_external_attempt_from_row(row))
    for index, run in enumerate(runs):
        attempts = grouped[run.id]
        latest = attempts[-1] if attempts else None
        completed = [item for item in attempts if item.metrics is not None]
        runs[index] = run.model_copy(
            update={
                "external_comparison": ExternalComparison(
                    latest_attempt=latest,
                    last_completed=completed[-1] if completed else None,
                    attempts=attempts,
                )
            }
        )


def _external_attempt_from_row(row: dict) -> ExternalComparisonAttempt:
    representation = row["representation"]
    if isinstance(representation, str):
        representation = json.loads(representation)
    metrics = None
    if row["expected_records"] is not None:
        metrics = VerificationMetrics(
            expected_records=row["expected_records"],
            target_records_found=row["target_records_found"],
            matching=row["matching"],
            missing=row["missing"],
            unexpected=row["unexpected"],
            changed=row["changed"],
        )
    fields = [
        ExternalFieldRule(
            destination_field=item["destination_field"],
            source_column=item["source_column"],
            absent=item["absent"],
            date_format=item["date_format"],
        )
        for item in representation["fields"]
    ]
    return ExternalComparisonAttempt(
        attempted_at=_format_utc(row["attempted_at"]),
        outcome=VerificationStatus(row["outcome"]),
        summary=row["summary"],
        file_name=row["file_name"],
        byte_size=int(row["byte_size"]),
        content_hash=row["content_hash"],
        mapping_hash=row["mapping_hash"],
        snapshot_content_hash=row["snapshot_content_hash"],
        profile_id=row["profile_id"],
        profile_version=row["profile_version"],
        key_field=row["key_field"],
        comparison_source=row["comparison_source"],
        representation=ExternalRepresentation(
            empty_is_null=representation["empty_is_null"],
            null_token=representation["null_token"],
            fields=fields,
            ignored_columns=list(representation["ignored_columns"]),
        ),
        metrics=metrics,
    )


def _audit_from_row(row: dict) -> AuditEvent:
    return AuditEvent(
        id=int(row["id"]),
        occurred_at=_format_utc(row["occurred_at"]),
        event_type=row["event_type"],
        run_id=row["run_id"],
        issue_id=row["issue_id"],
        summary=row["summary"],
        previous_values=row["previous_values"],
        new_values=row["new_values"],
    )


def _correction_item_from_row(row: dict) -> CorrectionItemRow:
    return CorrectionItemRow(
        record_number=int(row["record_number"]),
        source_line=int(row["source_line"]),
        field_name=row["field_name"],
        original_value=row["original_value"],
        corrected_value=row["corrected_value"],
        reason=row["reason"],
    )


def _revised_input_from_row(row: dict) -> RevisedInputRow:
    return RevisedInputRow(
        id=row["id"],
        source_run_id=row["source_run_id"],
        revised_run_id=row["revised_run_id"],
        generation=int(row["generation"]),
        content_hash=row["content_hash"],
    )


def _revision_from_row(row: dict) -> RevisionRow:
    return RevisionRow(
        id=row["id"],
        configuration_id=row["configuration_id"],
        revision_number=int(row["revision_number"]),
        name=row["name"],
        created_at=_format_utc(row["created_at"]),
        content_hash=row["content_hash"],
        profile_id=row["profile_id"],
        profile_version=row["profile_version"],
        source_headers=tuple(row["source_headers"]),
        original_headers=tuple(row["original_headers"]),
        document=row["document"],
        parent_revision_id=row["parent_revision_id"],
        copied_from_revision_id=row["copied_from_revision_id"],
        configuration_created_at=_format_utc(row["configuration_created_at"]),
    )


def _configuration_audit_from_row(row: dict) -> ConfigurationAuditEvent:
    return ConfigurationAuditEvent(
        id=int(row["id"]),
        occurred_at=_format_utc(row["occurred_at"]),
        event_type=row["event_type"],
        configuration_id=row["configuration_id"],
        revision_id=row["revision_id"],
        summary=row["summary"],
        previous_values=row["previous_values"],
        new_values=row["new_values"],
    )


def _text(value: object) -> str:
    if isinstance(value, StrEnum):
        return str(value)
    return str(value)


def _parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _format_utc(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _expectation_record(row: dict) -> ExpectationRecord:
    values: list[tuple[str, str | None]] = []
    for item in row["values"]:
        value = item["value"]
        if value is not None and not isinstance(value, str):
            raise ValueError("stored expectation values must be strings or null")
        values.append((str(item["name"]), value))
    return ExpectationRecord(
        record_number=row["record_number"],
        source_line=row["source_line"],
        values=tuple(values),
    )


def _ingested_from_rows(batch: dict, rows: list[dict]) -> IngestedSource:
    records = [
        SourceRecord(
            record_number=row["record_number"],
            source_line=row["source_line"],
            values=tuple(
                SourceValue(
                    name=str(item["name"]),
                    value=str(item["value"]),
                    column_index=int(item["column_index"]),
                )
                for item in row["fields"]
            ),
        )
        for row in rows
    ]
    return IngestedSource(
        profile_id=batch["profile_id"],
        profile_version=batch["profile_version"],
        byte_size=batch["byte_size"],
        headers=tuple(str(name) for name in batch["headers"]),
        records=tuple(records),
    )

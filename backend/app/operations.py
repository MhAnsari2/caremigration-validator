"""Run and issue operations.

Ingestion, readiness, transformation, loading, and profile lookup are called
from here. Reads and writes of application rows go through the repository.
Destination rows go through the destination writer. Fixture runs that have no
stored source records still use the canned migrate and verify demonstrations.
An ingested run is verified from the stored expectation snapshot and a
separate read-only destination read. That path does not transform again and
does not use the loader's counts.
"""

import json
from datetime import datetime, timezone

from app import destination, fixtures, target_reader
from app.audit import (
    configuration_created,
    configuration_revised,
    correction_draft_saved,
    migration_completed,
    readiness_completed,
    resolution_changed,
    revised_run_created,
    run_created,
    external_comparison_attempted,
    verification_attempted,
)
from app.corrections import (
    AppliedCorrection,
    CorrectionRejected,
    ProposedCorrection,
    StaleCorrection,
    apply_corrections,
    canonical_revised_json,
    content_hash,
    correction_fingerprint,
    match_correction_records,
    review_corrections,
)
from app.configurations import (
    ConfigurationRejected,
    RevisionSnapshot,
    assess_compatibility,
    compatibility_errors,
    prepare_configuration,
    revision_difference,
    same_mapping_document,
)
from app.comparison import (
    EXTERNAL_OBSOLETE_FINDING_SENTENCE,
    ComparedRecord,
    ComparisonError,
    ComparisonResult,
    StoredVerificationFinding,
    compare_records,
    obsolete_explanation,
    reconcile_findings,
)
from app.external_target import (
    ExternalMappingRejected,
    RepresentationRejected,
    content_hash as file_content_hash,
    mapping_hash,
    parse_export,
    read_compared_records,
    suggestions_for,
    validate_external_mapping,
)
from app.expectation import (
    ExpectationIntegrityError,
    ExpectationRecord,
    build_snapshot,
)
from app.discovery import MAX_DISCOVERY_COLUMNS, discover_csv
from app.export_format import render_issues_csv
from app.ingestion import IngestionLimits, ingest_csv, parse_csv
from app.mapping import (
    DATE_FORMATS,
    MappingRejected,
    annotate_issues,
    code_inventory,
    destination_fields,
    project_records,
    require_mapping,
    suggest_mappings,
    transformation_rules,
    validate_mapping,
)
from app.loader import LoadRecord, load_records
from app.models import (
    ExternalComparisonAttempt,
    ExternalComparisonIssue,
    ExternalFieldRule,
    ExternalRepresentation,
    ExternalReview,
    ExternalSuggestion,
    IssuePhase,
    LoadingIssue,
    MigrationIssue,
    MigrationMetrics,
    DiscoveredColumn,
    DiscoverySampleRow,
    MappingCodeInventory,
    MappingDestinationField,
    MappingReview,
    MappingSuggestionModel,
    MappingValidationModel,
    ColumnMappingDocument,
    CompatibilityReport,
    CorrectionContext,
    CorrectionDraftResponse,
    CorrectionDraftWrite,
    CorrectionItem,
    CorrectionMatch,
    ConfigurationAuditList,
    ConfigurationDetail,
    ConfigurationDuplicate,
    ConfigurationList,
    ConfigurationRevisionModel,
    ConfigurationSummary,
    ConfigurationWrite,
    FieldDifference,
    RevisionDifferenceModel,
    ReadinessIssue,
    ResolutionStatus,
    RevisedMigration,
    RevisedRunLink,
    Run,
    SourceCell,
    SourceDiscoveryReport,
    RunStatus,
    Severity,
    TargetProfile,
    TransformationIssue,
    VerificationAttempt,
    VerificationFinding,
    VerificationIssue,
    VerificationMetrics,
    VerificationStatus,
)
from app.profiles import find_profile
from app.readiness import ReadinessIssueDraft, evaluate_readiness
from app.source_record import IngestedSource, SourceRecord
from app.repository import (
    CorrectionItemRow,
    repository,
)
from app.target_format import OutputConstraint
from app.transformation import TransformationIssueDraft, evaluate_transformation

class ConflictError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def list_profiles() -> list[TargetProfile]:
    return [profile.model_copy(deep=True) for profile in fixtures.PROFILES]


def get_profile(profile_id: str) -> TargetProfile | None:
    for profile in fixtures.PROFILES:
        if profile.id == profile_id:
            return profile.model_copy(deep=True)
    return None


def list_runs() -> list[Run]:
    return repository.list_runs()


def get_run(run_id: str) -> Run | None:
    return repository.get_run(run_id)


def discover_source(
    contents: bytes,
    *,
    require_records: bool = True,
) -> SourceDiscoveryReport:
    """Preview a CSV. Does not validate a profile, store a run, or load a target."""
    found = discover_csv(
        contents,
        limits=IngestionLimits(
            max_file_size_bytes=fixtures.MAX_FILE_SIZE_BYTES,
            max_rows=fixtures.MAX_ROWS,
        ),
        require_records=require_records,
    )
    return SourceDiscoveryReport(
        byte_size=found.byte_size,
        record_count=found.record_count,
        headers=list(found.headers),
        original_headers=list(found.original_headers),
        columns=[
            DiscoveredColumn(
                name=column.name,
                original_name=column.original_name,
                column_index=column.column_index,
                non_empty_count=column.non_empty_count,
                empty_count=column.empty_count,
                distinct_count=column.distinct_count,
                max_length=column.max_length,
                observed_type=column.observed_type,
                suggestion=column.suggestion,
                examples=list(column.examples),
            )
            for column in found.columns
        ],
        sample_rows=[
            DiscoverySampleRow(
                record_number=row.record_number,
                source_line=row.source_line,
                values=list(row.values),
            )
            for row in found.sample_rows
        ],
        sample_row_limit=found.sample_row_limit,
        example_limit=found.example_limit,
        preview_truncated=found.preview_truncated,
    )


def _ingestion_limits() -> IngestionLimits:
    return IngestionLimits(
        max_file_size_bytes=fixtures.MAX_FILE_SIZE_BYTES,
        max_rows=fixtures.MAX_ROWS,
    )


def review_mapping(
    profile_id: str, contents: bytes, column_mapping: str | None
) -> MappingReview:
    """Parse a CSV and validate a mapping without creating a run.

    Suggestions are returned beside the submitted mapping. They are not copied
    into it.
    """
    profile = find_profile(profile_id)
    if profile is None:
        raise ValueError(f"Unknown target profile '{profile_id}'.")
    parsed = parse_csv(
        contents, limits=_ingestion_limits(), max_columns=MAX_DISCOVERY_COLUMNS
    )
    text = (column_mapping or "").strip()
    if not text:
        validation = MappingValidationModel(
            accepted=False, errors=["No column mapping was submitted."]
        )
    else:
        try:
            document = json.loads(text)
        except json.JSONDecodeError as error:
            raise MappingRejected(
                ("The column mapping is not valid JSON.",)
            ) from error
        result = validate_mapping(
            document, parsed.headers, parsed.original_headers, profile
        )
        validation = MappingValidationModel(
            accepted=result.accepted, errors=list(result.errors)
        )
    return MappingReview(
        profile_id=profile.id,
        profile_version=profile.version,
        headers=list(parsed.headers),
        original_headers=list(parsed.original_headers),
        record_count=len(parsed.records),
        destination_fields=[
            MappingDestinationField(
                name=field.name,
                required=field.required,
                business_key=field.business_key,
                type_name=field.type_name,
                max_length=field.max_length,
                allowed_values=(
                    None if field.allowed_values is None else list(field.allowed_values)
                ),
                operation=field.operation,
            )
            for field in destination_fields(profile)
        ],
        date_formats=list(DATE_FORMATS),
        suggestions=[
            MappingSuggestionModel(
                destination_field=item.destination_field,
                source_column=item.source_column,
                reason=item.reason,
            )
            for item in suggest_mappings(parsed.headers, profile)
        ],
        code_values=[
            MappingCodeInventory(
                source_column=item.source_column,
                values=list(item.values),
                distinct_count=item.distinct_count,
                truncated=item.truncated,
            )
            for item in code_inventory(parsed.records, parsed.headers)
        ],
        validation=validation,
    )


def create_run(
    name: str,
    profile_id: str,
    source_file_name: str,
    contents: bytes,
    column_mapping: str | None = None,
    configuration_revision_id: str | None = None,
    configuration_confirmed: bool = False,
) -> Run:
    """Parse a CSV, run source-readiness checks, and store both together.

    Eligible records remain for a later transformation stage. The run is
    `ready-to-migrate` when at least one record is eligible, and
    `readiness-blocked` when every record is rejected. A record with several
    issues counts once in `readiness_rejected`.

    Without a column mapping, the file must already use the profile's column
    names. With a mapping, the raw file is stored and readiness sees the
    projected destination fields.
    """
    profile = find_profile(profile_id)
    if profile is None:
        raise ValueError(f"Unknown target profile '{profile_id}'.")
    mapping_text = (column_mapping or "").strip()
    revision_id = (configuration_revision_id or "").strip()
    original_headers: tuple[str, ...] | None = None
    mapping_document = None
    linked_configuration_id: str | None = None
    linked_revision_id: str | None = None
    linked_revision_number: int | None = None
    linked_content_hash: str | None = None
    if revision_id:
        with repository.transaction() as conn:
            stored = repository.fetch_revision(conn, revision_id)
        if stored is None:
            raise KeyError(revision_id)
        if stored.profile_id != profile.id or stored.profile_version != profile.version:
            raise ConfigurationRejected(
                (
                    "This configuration uses profile "
                    f"{stored.profile_id} version {stored.profile_version}.",
                )
            )
        parsed = parse_csv(
            contents, limits=_ingestion_limits(), max_columns=MAX_DISCOVERY_COLUMNS
        )
        compatibility = assess_compatibility(stored.source_headers, parsed.headers)
        if not compatibility.compatible:
            raise ConfigurationRejected(compatibility_errors(compatibility))
        if not configuration_confirmed:
            raise ConfigurationRejected(
                (
                    "Confirm the saved configuration before using it with this source file.",
                )
            )
        if mapping_text:
            try:
                submitted = json.loads(mapping_text)
            except json.JSONDecodeError as error:
                raise MappingRejected(
                    ("The column mapping is not valid JSON.",)
                ) from error
            submitted_mapping = require_mapping(
                submitted, parsed.headers, parsed.original_headers, profile
            )
            if not same_mapping_document(submitted_mapping.to_document(), stored.document):
                raise ConfigurationRejected(
                    (
                        "The submitted mapping does not match the saved configuration revision.",
                    )
                )
        validated = require_mapping(
            stored.document, parsed.headers, parsed.original_headers, profile
        )
        projected = project_records(parsed.records, validated)
        readiness = evaluate_readiness(projected, profile.readiness)
        issue_drafts = annotate_issues(readiness.issues, parsed.records, validated)
        ingested = IngestedSource(
            profile_id=profile.id,
            profile_version=profile.version,
            byte_size=parsed.byte_size,
            headers=parsed.headers,
            records=parsed.records,
        )
        original_headers = parsed.original_headers
        mapping_document = validated.to_document()
        linked_configuration_id = stored.configuration_id
        linked_revision_id = stored.id
        linked_revision_number = stored.revision_number
        linked_content_hash = stored.content_hash
    elif mapping_text:
        try:
            document = json.loads(mapping_text)
        except json.JSONDecodeError as error:
            raise MappingRejected(
                ("The column mapping is not valid JSON.",)
            ) from error
        parsed = parse_csv(
            contents, limits=_ingestion_limits(), max_columns=MAX_DISCOVERY_COLUMNS
        )
        validated = require_mapping(
            document, parsed.headers, parsed.original_headers, profile
        )
        projected = project_records(parsed.records, validated)
        readiness = evaluate_readiness(projected, profile.readiness)
        issue_drafts = annotate_issues(readiness.issues, parsed.records, validated)
        ingested = IngestedSource(
            profile_id=profile.id,
            profile_version=profile.version,
            byte_size=parsed.byte_size,
            headers=parsed.headers,
            records=parsed.records,
        )
        original_headers = parsed.original_headers
        mapping_document = validated.to_document()
    else:
        ingested = ingest_csv(
            contents,
            field_names=profile.source_field_names,
            profile_id=profile.id,
            profile_version=profile.version,
            limits=_ingestion_limits(),
        )
        readiness = evaluate_readiness(ingested.records, profile.readiness)
        issue_drafts = readiness.issues
    status = (
        RunStatus.READINESS_BLOCKED
        if readiness.records_eligible == 0
        else RunStatus.READY_TO_MIGRATE
    )
    with repository.transaction() as conn:
        run_id = repository.allocate_run_id(conn)
        run = Run(
            id=run_id,
            name=name,
            status=status,
            created_at=utc_now_iso(),
            source_file_name=source_file_name,
            profile_id=profile.id,
            profile_version=profile.version,
            engine_version=fixtures.ENGINE_VERSION,
            metrics=MigrationMetrics(
                records_read=readiness.records_read,
                readiness_rejected=readiness.records_rejected,
                transformation_rejected=0,
                blocked_at_load=0,
                loaded=0,
            ),
            verification_status=VerificationStatus.NOT_RUN,
            verification_available=True,
            verification_mode="independent",
            configuration_id=linked_configuration_id,
            configuration_revision_id=linked_revision_id,
            configuration_revision_number=linked_revision_number,
            configuration_content_hash=linked_content_hash,
        )
        repository.insert_run(conn, run)
        repository.insert_ingested_source(
            conn,
            run_id,
            ingested,
            eligibility={
                outcome.record_number: outcome.eligible
                for outcome in readiness.outcomes
            },
            original_headers=original_headers,
            column_mapping=mapping_document,
            configuration_id=linked_configuration_id,
            configuration_revision_id=linked_revision_id,
            configuration_content_hash=linked_content_hash,
        )
        for issue_id, draft in zip(
            repository.allocate_issue_ids(conn, len(issue_drafts)),
            issue_drafts,
            strict=True,
        ):
            repository.insert_issue(conn, _readiness_issue(run_id, issue_id, draft))
        repository.append_audit_event(
            conn,
            run_created(
                occurred_at=run.created_at,
                run_id=run.id,
                name=run.name,
                source_file_name=run.source_file_name,
                profile_id=run.profile_id,
                profile_version=run.profile_version,
                engine_version=run.engine_version,
                configuration_id=linked_configuration_id,
                configuration_revision_id=linked_revision_id,
                configuration_content_hash=linked_content_hash,
            ),
        )
        repository.append_audit_event(
            conn,
            readiness_completed(
                occurred_at=run.created_at,
                run_id=run.id,
                status=run.status.value,
                records_read=run.metrics.records_read,
                readiness_rejected=run.metrics.readiness_rejected,
            ),
        )
        return run


def migrate(run_id: str) -> Run:
    """Transform and load an ingested run, or load one that is already transformed.

    The run row is locked for the whole request, so a repeated or overlapping
    call cannot write the destination twice. Fixture runs keep the canned
    result. The migrated status is written in the same transaction as the
    destination rows and is visible only after that transaction commits.
    """
    with repository.transaction() as conn:
        run = repository.fetch_run(conn, run_id, for_update=True)
        if run is None:
            raise KeyError(run_id)
        if not repository.has_ingested_source(conn, run_id):
            if run.status is not RunStatus.READY_TO_MIGRATE:
                raise ConflictError(
                    "Migration can only start from a ready-to-migrate run."
                )
            updated = _migrate_fixture(conn, run)
        elif run.status is RunStatus.READY_TO_MIGRATE:
            updated = _load_transformed_run(conn, _transform_ingested_run(conn, run))
        elif run.status is RunStatus.TRANSFORMED:
            updated = _load_transformed_run(conn, run)
        else:
            raise ConflictError(
                "Migration can only start from a ready-to-migrate run, "
                "or load a run whose records are already transformed."
            )
        repository.append_audit_event(
            conn,
            migration_completed(
                occurred_at=utc_now_iso(),
                run_id=updated.id,
                previous_status=run.status.value,
                new_status=updated.status.value,
                previous_counts=_count_values(run),
                new_counts=_count_values(updated),
            ),
        )
        return updated


def verify(run_id: str) -> Run:
    """Verify an ingested run, or replay the canned result for a fixture run.

    The ingested path reads the integrity-checked snapshot and the destination
    for this run. It records the attempt in the same transaction as the issue
    changes. It does not write the destination or the snapshot.
    """
    with repository.transaction() as conn:
        run = repository.fetch_run(conn, run_id, for_update=True)
        if run is None:
            raise KeyError(run_id)
        if run.status is not RunStatus.MIGRATED:
            raise ConflictError(
                "Verification can only run after the run has migrated."
            )
        if not repository.has_ingested_source(conn, run_id):
            return _verify_fixture(conn, run)
        return _verify_ingested(conn, run)


def _verify_fixture(conn, run: Run) -> Run:
    """Replay the stored demonstration. This does not read the destination."""
    attempted_at = utc_now_iso()
    verification_status = run.verification_status
    verification = run.verification
    verification_error = run.verification_error
    if run.verification_status is VerificationStatus.NOT_RUN:
        loaded = run.metrics.loaded
        verification_status = VerificationStatus.PASSED
        verification = VerificationMetrics(
            expected_records=loaded,
            target_records_found=loaded,
            matching=loaded,
            missing=0,
            unexpected=0,
            changed=0,
        )
        verification_error = None
        summary = f"{loaded} expected records all present and unchanged."
    elif run.verification_status is VerificationStatus.VERIFICATION_FAILED:
        summary = run.verification_error or "The target schema could not be read."
    elif run.verification is not None:
        findings = (
            run.verification.missing
            + run.verification.unexpected
            + run.verification.changed
        )
        summary = (
            f"{findings} discrepancies found against "
            f"{run.verification.expected_records} expected records."
            if findings
            else (
                f"{run.verification.expected_records} expected records "
                "all present and unchanged."
            )
        )
    else:
        summary = "Verification re-run against the fixture snapshot."

    updated = run.model_copy(
        update={
            "verification_status": verification_status,
            "verification": verification,
            "verification_error": verification_error,
            "verification_attempts": [
                *run.verification_attempts,
                VerificationAttempt(
                    attempted_at=attempted_at,
                    outcome=verification_status,
                    summary=summary,
                ),
            ],
        }
    )
    repository.save_run(conn, updated)
    repository.append_audit_event(
        conn,
        verification_attempted(
            occurred_at=attempted_at,
            run_id=updated.id,
            previous_status=run.verification_status.value,
            outcome=updated.verification_status.value,
            summary=summary,
            counts=(
                None
                if updated.verification_status is VerificationStatus.VERIFICATION_FAILED
                else _verification_counts(updated)
            ),
            removed_issue_ids=(),
            historical_issue_ids=(),
        ),
    )
    return updated


def _verify_ingested(conn, run: Run) -> Run:
    """Compare the stored snapshot with this run's destination rows."""
    attempted_at = utc_now_iso()
    try:
        snapshot = repository.fetch_expectation_snapshot(conn, run.id)
    except ExpectationIntegrityError:
        return _fail_verification(
            conn,
            run,
            attempted_at,
            "The stored expectation snapshot does not match its content hash. "
            "Verification did not compare records, and the snapshot was not changed.",
        )
    if snapshot is None:
        return _fail_verification(
            conn,
            run,
            attempted_at,
            "This run has no expectation snapshot. "
            "Verification did not compare records.",
        )
    profile = find_profile(run.profile_id)
    if profile is None or profile.version != run.profile_version:
        return _fail_verification(
            conn,
            run,
            attempted_at,
            "The target profile for this run is not available. "
            "Verification did not compare records.",
        )
    try:
        actual_rows = target_reader.read_destination(run.id, profile.target_table)
    except target_reader.TargetReadError as error:
        return _fail_verification(conn, run, attempted_at, error.message)
    try:
        result = compare_records(
            tuple(
                ComparedRecord(values=record.values) for record in snapshot.records
            ),
            tuple(ComparedRecord(values=values) for values in actual_rows),
            key_field=profile.key_field,
        )
    except ComparisonError as error:
        return _fail_verification(conn, run, attempted_at, error.message)
    removed_issue_ids, historical_issue_ids = _replace_verification_issues(
        conn, run.id, result
    )
    discrepancies = result.missing + result.unexpected + result.changed
    if discrepancies == 0:
        status = VerificationStatus.PASSED
        summary = (
            f"{result.expected_records} expected records all present and unchanged."
        )
    else:
        status = VerificationStatus.ISSUES_FOUND
        summary = (
            f"{discrepancies} discrepancies found against "
            f"{result.expected_records} expected records."
        )
    updated = run.model_copy(
        update={
            "verification_status": status,
            "verification": VerificationMetrics(
                expected_records=result.expected_records,
                target_records_found=result.target_records_found,
                matching=result.matching,
                missing=result.missing,
                unexpected=result.unexpected,
                changed=result.changed,
            ),
            "verification_error": None,
            "verification_attempts": [
                *run.verification_attempts,
                VerificationAttempt(
                    attempted_at=attempted_at,
                    outcome=status,
                    summary=summary,
                ),
            ],
        }
    )
    repository.save_run(conn, updated)
    repository.append_audit_event(
        conn,
        verification_attempted(
            occurred_at=attempted_at,
            run_id=updated.id,
            previous_status=run.verification_status.value,
            outcome=status.value,
            summary=summary,
            counts={
                "expected_records": result.expected_records,
                "target_records_found": result.target_records_found,
                "matching": result.matching,
                "missing": result.missing,
                "unexpected": result.unexpected,
                "changed": result.changed,
            },
            removed_issue_ids=removed_issue_ids,
            historical_issue_ids=historical_issue_ids,
        ),
    )
    return updated


def _fail_verification(conn, run: Run, attempted_at: str, message: str) -> Run:
    """Record a failed attempt. Leave findings, the snapshot, and the target."""
    updated = run.model_copy(
        update={
            "verification_status": VerificationStatus.VERIFICATION_FAILED,
            "verification_error": message,
            "verification_attempts": [
                *run.verification_attempts,
                VerificationAttempt(
                    attempted_at=attempted_at,
                    outcome=VerificationStatus.VERIFICATION_FAILED,
                    summary=message,
                ),
            ],
        }
    )
    repository.save_run(conn, updated)
    repository.append_audit_event(
        conn,
        verification_attempted(
            occurred_at=attempted_at,
            run_id=updated.id,
            previous_status=run.verification_status.value,
            outcome=VerificationStatus.VERIFICATION_FAILED.value,
            summary=message,
            counts=None,
            removed_issue_ids=(),
            historical_issue_ids=(),
        ),
    )
    return updated


def preview_external_target(run_id: str, contents: bytes) -> SourceDiscoveryReport:
    """Preview an exported target file. Does not compare or store a result.

    A structurally valid header with no data rows is zero destination records.
    An empty file is still rejected. Source migration preview is unchanged.
    """
    _require_external_run(run_id)
    return discover_source(contents, require_records=False)


def review_external_target(
    run_id: str, contents: bytes, mapping_text: str | None
) -> ExternalReview:
    """Validate an export mapping. Suggestions are returned and not applied."""
    run = _require_external_run(run_id)
    parsed = parse_export(contents, limits=_ingestion_limits())
    profile = find_profile(run.profile_id)
    if profile is None or profile.version != run.profile_version:
        raise ConflictError(
            "The target profile for this run is not available. "
            "The export was not reviewed."
        )
    document, parse_error = _export_document(mapping_text)
    if parse_error is not None:
        validation_errors = (parse_error,)
        mapping = None
    else:
        result = validate_external_mapping(
            document, parsed.headers, parsed.original_headers, profile
        )
        validation_errors = result.errors
        mapping = result.mapping
    representation = None
    hashed = None
    if mapping is not None:
        canonical = mapping.document()
        hashed = mapping_hash(canonical)
        representation = _representation_model(canonical)
    return ExternalReview(
        accepted=mapping is not None,
        errors=list(validation_errors),
        suggestions=[
            ExternalSuggestion(
                destination_field=item.destination_field,
                source_column=item.source_column,
                reason=item.reason,
            )
            for item in suggestions_for(parsed.headers, profile)
        ],
        headers=list(parsed.headers),
        original_headers=list(parsed.original_headers),
        record_count=len(parsed.records),
        byte_size=parsed.byte_size,
        content_hash=file_content_hash(contents),
        mapping_hash=hashed,
        representation=representation,
        date_formats=list(DATE_FORMATS),
        profile_id=profile.id,
        profile_version=profile.version,
        key_field=profile.key_field,
    )


def compare_external_target(
    run_id: str, file_name: str, contents: bytes, mapping_text: str | None
) -> Run:
    """Compare an exported CSV with the stored snapshot.

    The destination rows, migration counts, and snapshot are not written.
    A failure keeps the last completed external comparison and its findings.
    """
    if file_name == "" or len(file_name) > 255:
        raise ExternalMappingRejected(
            ("The export file name must be 1 to 255 characters.",)
        )
    with repository.transaction() as conn:
        run = repository.fetch_run(conn, run_id, for_update=True)
        if run is None:
            raise KeyError(run_id)
        _reject_unless_external(run)
        parsed = parse_export(contents, limits=_ingestion_limits())
        profile = find_profile(run.profile_id)
        if profile is None or profile.version != run.profile_version:
            raise ConflictError(
                "The target profile for this run is not available. "
                "The export was not compared."
            )
        document, parse_error = _export_document(mapping_text)
        if parse_error is not None:
            raise ExternalMappingRejected((parse_error,))
        validated = validate_external_mapping(
            document, parsed.headers, parsed.original_headers, profile
        )
        if validated.mapping is None:
            raise ExternalMappingRejected(validated.errors)
        mapping = validated.mapping
        canonical = mapping.document()
        hashed = mapping_hash(canonical)
        file_hash = file_content_hash(contents)
        attempted_at = utc_now_iso()
        stored_hash = repository.fetch_snapshot_content_hash(conn, run.id)
        try:
            snapshot = repository.fetch_expectation_snapshot(conn, run.id)
        except ExpectationIntegrityError:
            return _fail_external_comparison(
                conn,
                run,
                attempted_at,
                file_name,
                contents,
                file_hash,
                hashed,
                canonical,
                profile,
                "The stored expectation snapshot does not match its content hash. "
                "The export was not compared, and the snapshot was not changed.",
                stored_hash,
            )
        if snapshot is None:
            return _fail_external_comparison(
                conn,
                run,
                attempted_at,
                file_name,
                contents,
                file_hash,
                hashed,
                canonical,
                profile,
                "This run has no expectation snapshot. The export was not compared.",
                stored_hash,
            )
        try:
            actual = read_compared_records(parsed.records, mapping)
            result = compare_records(
                tuple(
                    ComparedRecord(values=record.values) for record in snapshot.records
                ),
                actual,
                key_field=profile.key_field,
                actual_label="exported file",
                read_phrase="the exported target file",
                record_phrase="exported record",
            )
        except (RepresentationRejected, ComparisonError) as error:
            message = error.message
            return _fail_external_comparison(
                conn,
                run,
                attempted_at,
                file_name,
                contents,
                file_hash,
                hashed,
                canonical,
                profile,
                message,
                snapshot.content_hash,
            )
        removed, historical = _replace_verification_issues(
            conn,
            run.id,
            result,
            phase=IssuePhase.EXTERNAL_COMPARISON,
            obsolete_sentence=EXTERNAL_OBSOLETE_FINDING_SENTENCE,
        )
        return _complete_external_comparison(
            conn,
            run,
            attempted_at,
            file_name,
            len(contents),
            file_hash,
            hashed,
            canonical,
            profile,
            snapshot.content_hash,
            result,
            removed,
            historical,
        )


def _require_external_run(run_id: str) -> Run:
    run = get_run(run_id)
    if run is None:
        raise KeyError(run_id)
    _reject_unless_external(run)
    return run


def _reject_unless_external(run: Run) -> None:
    if run.status is not RunStatus.MIGRATED:
        raise ConflictError(
            "An exported file can be compared only after the run has migrated."
        )
    if run.verification_mode != "independent":
        raise ConflictError(
            "This run is a demonstration fixture. It has no expectation snapshot "
            "to compare with an exported file."
        )


def _export_document(mapping_text: str | None) -> tuple[object, str | None]:
    text = (mapping_text or "").strip()
    if text == "":
        return None, "No export mapping was submitted."
    try:
        return json.loads(text), None
    except json.JSONDecodeError:
        return None, "The export mapping is not valid JSON."


def _representation_model(document: dict) -> ExternalRepresentation:
    return ExternalRepresentation(
        empty_is_null=document["empty_is_null"],
        null_token=document["null_token"],
        fields=[
            ExternalFieldRule(
                destination_field=item["destination_field"],
                source_column=item["source_column"],
                absent=item["absent"],
                date_format=item["date_format"],
            )
            for item in document["fields"]
        ],
        ignored_columns=list(document["ignored_columns"]),
    )


def _fail_external_comparison(
    conn,
    run: Run,
    attempted_at: str,
    file_name: str,
    contents: bytes,
    file_hash: str,
    hashed: str,
    canonical: dict,
    profile,
    message: str,
    snapshot_content_hash: str | None,
) -> Run:
    """Record the failed attempt. Leave findings and the last completed counts."""
    attempt = _external_attempt(
        attempted_at=attempted_at,
        outcome=VerificationStatus.VERIFICATION_FAILED,
        summary=message,
        file_name=file_name,
        byte_size=len(contents),
        content_hash=file_hash,
        mapping_hash=hashed,
        snapshot_content_hash=snapshot_content_hash,
        profile=profile,
        canonical=canonical,
        metrics=None,
    )
    repository.append_external_comparison_attempt(conn, run.id, attempt)
    previous = run.external_comparison.latest_attempt
    repository.append_audit_event(
        conn,
        external_comparison_attempted(
            occurred_at=attempted_at,
            run_id=run.id,
            previous_outcome=None if previous is None else previous.outcome.value,
            outcome=VerificationStatus.VERIFICATION_FAILED.value,
            summary=message,
            content_hash=file_hash,
            mapping_hash=hashed,
            snapshot_content_hash=snapshot_content_hash,
            counts=None,
            removed_issue_ids=(),
            historical_issue_ids=(),
        ),
    )
    stored = repository.fetch_run(conn, run.id)
    if stored is None:
        raise KeyError(run.id)
    return stored


def _complete_external_comparison(
    conn,
    run: Run,
    attempted_at: str,
    file_name: str,
    byte_size: int,
    file_hash: str,
    hashed: str,
    canonical: dict,
    profile,
    snapshot_content_hash: str,
    result: ComparisonResult,
    removed: tuple[str, ...],
    historical: tuple[str, ...],
) -> Run:
    discrepancies = result.missing + result.unexpected + result.changed
    if discrepancies == 0:
        outcome = VerificationStatus.PASSED
        summary = (
            f"{result.expected_records} expected records all present and unchanged "
            "in the exported file."
        )
    else:
        outcome = VerificationStatus.ISSUES_FOUND
        summary = (
            f"{discrepancies} discrepancies found in the exported file against "
            f"{result.expected_records} expected records."
        )
    metrics = VerificationMetrics(
        expected_records=result.expected_records,
        target_records_found=result.target_records_found,
        matching=result.matching,
        missing=result.missing,
        unexpected=result.unexpected,
        changed=result.changed,
    )
    attempt = _external_attempt(
        attempted_at=attempted_at,
        outcome=outcome,
        summary=summary,
        file_name=file_name,
        byte_size=byte_size,
        content_hash=file_hash,
        mapping_hash=hashed,
        snapshot_content_hash=snapshot_content_hash,
        profile=profile,
        canonical=canonical,
        metrics=metrics,
    )
    repository.append_external_comparison_attempt(conn, run.id, attempt)
    previous = run.external_comparison.latest_attempt
    repository.append_audit_event(
        conn,
        external_comparison_attempted(
            occurred_at=attempted_at,
            run_id=run.id,
            previous_outcome=None if previous is None else previous.outcome.value,
            outcome=outcome.value,
            summary=summary,
            content_hash=file_hash,
            mapping_hash=hashed,
            snapshot_content_hash=snapshot_content_hash,
            counts={
                "expected_records": result.expected_records,
                "target_records_found": result.target_records_found,
                "matching": result.matching,
                "missing": result.missing,
                "unexpected": result.unexpected,
                "changed": result.changed,
            },
            removed_issue_ids=removed,
            historical_issue_ids=historical,
        ),
    )
    stored = repository.fetch_run(conn, run.id)
    if stored is None:
        raise KeyError(run.id)
    return stored


def _external_attempt(
    *,
    attempted_at: str,
    outcome: VerificationStatus,
    summary: str,
    file_name: str,
    byte_size: int,
    content_hash: str,
    mapping_hash: str,
    snapshot_content_hash: str | None,
    profile,
    canonical: dict,
    metrics: VerificationMetrics | None,
) -> ExternalComparisonAttempt:
    return ExternalComparisonAttempt(
        attempted_at=attempted_at,
        outcome=outcome,
        summary=summary,
        file_name=file_name,
        byte_size=byte_size,
        content_hash=content_hash,
        mapping_hash=mapping_hash,
        snapshot_content_hash=snapshot_content_hash,
        profile_id=profile.id,
        profile_version=profile.version,
        key_field=profile.key_field,
        comparison_source="external-csv",
        representation=_representation_model(canonical),
        metrics=metrics,
    )


def _replace_verification_issues(
    conn,
    run_id: str,
    result: ComparisonResult,
    *,
    phase: IssuePhase = IssuePhase.VERIFICATION,
    obsolete_sentence: str | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    sentence = obsolete_sentence
    existing = repository.fetch_issues(
        conn,
        run_id,
        phase=phase,
        severity=None,
        resolution=None,
        search="",
    )
    stored = tuple(
        StoredVerificationFinding(
            id=issue.id,
            record_key=issue.record_key,
            finding=issue.finding.value,
            field=issue.field,
            resolution=issue.resolution.value,
            note=issue.note,
            explanation=issue.explanation,
            expected_value=issue.expected_value,
            found_value=issue.found_value,
            check_id=issue.check_id,
            check_name=issue.check_name,
            severity=issue.severity.value,
        )
        for issue in existing
        if isinstance(issue, (VerificationIssue, ExternalComparisonIssue))
    )
    plan = reconcile_findings(
        stored,
        result.issues,
        **({} if sentence is None else {"obsolete_sentence": sentence}),
    )
    # The plan used the issues read above. Lock those rows and decide again so
    # a resolution or note saved after that read is not deleted.
    removed_ids, kept = repository.delete_blank_obsolete_verification_issues(
        conn, plan.delete_ids, phase=phase.value
    )
    for issue in kept:
        repository.refresh_verification_issue(
            conn,
            issue.model_copy(
                update={
                    "explanation": obsolete_explanation(
                        issue.explanation,
                        **({} if sentence is None else {"sentence": sentence}),
                    ),
                    "current": False,
                }
            ),
        )
    creates = [write for write in plan.writes if write.id is None]
    new_ids = iter(repository.allocate_issue_ids(conn, len(creates)))
    for write in plan.writes:
        issue_id = next(new_ids) if write.id is None else write.id
        issue = _verification_issue(run_id, issue_id, write, phase)
        if write.id is None:
            repository.insert_issue(conn, issue)
        else:
            repository.refresh_verification_issue(conn, issue)
    historical_ids: list[str] = []
    for historical_id in (
        *(write.id for write in plan.writes if write.obsolete and write.id),
        *(issue.id for issue in kept),
    ):
        if historical_id not in historical_ids:
            historical_ids.append(historical_id)
    return tuple(removed_ids), tuple(historical_ids)


def _verification_issue(
    run_id: str, issue_id: str, write, phase: IssuePhase = IssuePhase.VERIFICATION
) -> VerificationIssue | ExternalComparisonIssue:
    shared = dict(
        id=issue_id,
        run_id=run_id,
        record_key=write.record_key,
        check_id=write.check_id,
        check_name=write.check_name,
        explanation=write.explanation,
        severity=Severity(write.severity),
        resolution=ResolutionStatus(write.resolution),
        note=write.note,
        field=write.field,
        finding=VerificationFinding(write.finding),
        expected_value=write.expected_value,
        found_value=write.found_value,
        current=not write.obsolete,
    )
    if phase is IssuePhase.EXTERNAL_COMPARISON:
        return ExternalComparisonIssue(phase=IssuePhase.EXTERNAL_COMPARISON, **shared)
    return VerificationIssue(phase=IssuePhase.VERIFICATION, **shared)


def _migrate_fixture(conn, run: Run) -> Run:
    awaiting = run.metrics.records_read - run.metrics.readiness_rejected
    updated = run.model_copy(
        update={
            "status": RunStatus.MIGRATED,
            "metrics": MigrationMetrics(
                records_read=run.metrics.records_read,
                readiness_rejected=run.metrics.readiness_rejected,
                transformation_rejected=0,
                blocked_at_load=0,
                loaded=awaiting,
            ),
        }
    )
    repository.save_run(conn, updated)
    return updated


def _transform_ingested_run(conn, run: Run) -> Run:
    """Transform eligible records and store the expectation snapshot.

    The run object becomes `transformed`. The caller loads that snapshot in
    the same transaction. Original source rows are not rewritten.
    """
    profile = find_profile(run.profile_id)
    if profile is None or profile.version != run.profile_version:
        found = "missing" if profile is None else profile.version
        raise ConflictError(
            f"This run was checked with profile version {run.profile_version}, "
            f"which does not match the loaded profile ({found}). Transformation "
            "was not started and no snapshot was stored."
        )
    if run.engine_version != fixtures.ENGINE_VERSION:
        raise ConflictError(
            f"This run records engine version {run.engine_version}, which is not "
            f"the current engine {fixtures.ENGINE_VERSION}. Transformation was "
            "not started and no snapshot was stored."
        )
    source = repository.fetch_ingested_source(conn, run.id)
    if source is None or len(source.records) != run.metrics.records_read:
        raise ConflictError(
            "Stored source records do not match the records read for this run. "
            "Transformation was not started and no snapshot was stored."
        )
    flags = dict(repository.fetch_readiness_eligibility(conn, run.id))
    if set(flags) != {record.record_number for record in source.records}:
        raise ConflictError(
            "Readiness eligibility does not cover every source record. "
            "Transformation was not started and no snapshot was stored."
        )
    if any(flag is None for flag in flags.values()):
        raise ConflictError(
            "Readiness has not judged every source record, so transformation "
            "was not started and no snapshot was stored."
        )
    eligible_numbers = {number for number, flag in flags.items() if flag}
    expected_eligible = run.metrics.records_read - run.metrics.readiness_rejected
    if len(eligible_numbers) != expected_eligible:
        raise ConflictError(
            "Stored eligibility does not match the readiness count. "
            "Transformation was not started and no snapshot was stored."
        )
    eligible = tuple(
        record
        for record in source.records
        if record.record_number in eligible_numbers
    )
    original_headers, mapping_document = repository.fetch_mapping_provenance(
        conn, run.id
    )
    if mapping_document is None:
        working = eligible
        rules = profile.transformation
        validated = None
    else:
        if original_headers is None:
            raise ConflictError(
                "This run's column mapping has no original header text. "
                "Transformation was not started and no snapshot was stored."
            )
        try:
            validated = require_mapping(
                mapping_document, source.headers, original_headers, profile
            )
        except MappingRejected as error:
            raise ConflictError(
                f"{error.message} Transformation was not started and no "
                "snapshot was stored."
            ) from error
        projected = {
            record.record_number: record
            for record in project_records(source.records, validated)
        }
        working = tuple(projected[record.record_number] for record in eligible)
        rules = transformation_rules(profile, validated)
    outcome = evaluate_transformation(
        working,
        rules,
        tuple(
            OutputConstraint(
                name=field.name,
                type_name=field.type_name,
                required=field.required,
                max_length=field.max_length,
                allowed_values=field.allowed_values,
            )
            for field in profile.target_fields
        ),
        profile.key_field,
    )
    if outcome.records_considered != expected_eligible:
        raise ConflictError(
            "Transformation did not account for every eligible record. "
            "No snapshot was stored."
        )
    snapshot = build_snapshot(
        profile_id=profile.id,
        profile_version=profile.version,
        engine_version=run.engine_version,
        records=tuple(
            ExpectationRecord(
                record_number=record.record_number,
                source_line=record.source_line,
                values=record.values,
            )
            for record in outcome.accepted
        ),
    )
    if len(snapshot.records) != outcome.records_accepted:
        raise ConflictError(
            "The expectation snapshot does not match the accepted records. "
            "No snapshot was stored."
        )
    repository.insert_expectation_snapshot(conn, run.id, snapshot)
    transformation_issues = (
        outcome.issues
        if validated is None
        else annotate_issues(outcome.issues, source.records, validated)
    )
    for issue_id, draft in zip(
        repository.allocate_issue_ids(conn, len(transformation_issues)),
        transformation_issues,
        strict=True,
    ):
        repository.insert_issue(
            conn, _transformation_issue(run.id, issue_id, draft)
        )
    updated = run.model_copy(
        update={
            "status": RunStatus.TRANSFORMED,
            "metrics": MigrationMetrics(
                records_read=run.metrics.records_read,
                readiness_rejected=run.metrics.readiness_rejected,
                transformation_rejected=outcome.records_rejected,
                blocked_at_load=0,
                loaded=0,
            ),
        }
    )
    repository.save_run(conn, updated)
    return updated


def _load_transformed_run(conn, run: Run) -> Run:
    """Write the stored snapshot. Do not transform again or change the snapshot."""
    profile = find_profile(run.profile_id)
    if profile is None or profile.version != run.profile_version:
        raise ConflictError(
            "This run's destination contract is not available. Nothing was loaded "
            "and the snapshot was left unchanged."
        )
    if destination.count_for_run(conn, profile.target_table, run.id):
        raise ConflictError(
            "This run already has destination records. They were left unchanged "
            "and nothing was loaded again."
        )
    try:
        snapshot = repository.fetch_expectation_snapshot(conn, run.id)
    except ExpectationIntegrityError as error:
        raise ConflictError(
            f"{error.message} Nothing was loaded and the snapshot was left unchanged."
        ) from error
    if snapshot is None:
        raise ConflictError(
            "This run has no expectation snapshot. Nothing was loaded."
        )
    if (
        snapshot.profile_id != run.profile_id
        or snapshot.profile_version != run.profile_version
        or snapshot.engine_version != run.engine_version
    ):
        raise ConflictError(
            "The expectation snapshot does not match this run's profile and "
            "engine version. Nothing was loaded and the snapshot was left unchanged."
        )
    expected = (
        run.metrics.records_read
        - run.metrics.readiness_rejected
        - run.metrics.transformation_rejected
    )
    if expected < 0 or len(snapshot.records) != expected:
        raise ConflictError(
            "The expectation snapshot does not contain the number of records "
            "this run is waiting to load. Nothing was loaded and the snapshot "
            "was left unchanged."
        )
    contract_fields = tuple(field.name for field in profile.target_fields)
    for record in snapshot.records:
        names = tuple(name for name, _value in record.values)
        if names != contract_fields:
            raise ConflictError(
                "The expectation snapshot fields do not match the destination "
                "columns. Nothing was loaded and the snapshot was left unchanged."
            )
    outcome = load_records(
        tuple(
            LoadRecord(
                record_number=record.record_number,
                source_line=record.source_line,
                values=record.values,
            )
            for record in snapshot.records
        ),
        lambda values: destination.insert_for_run(
            conn, profile.target_table, run.id, values
        ),
        key_field=profile.key_field,
    )
    if outcome.loaded + outcome.blocked != len(snapshot.records):
        raise RuntimeError("loading did not account for every snapshot record")
    for issue_id, draft in zip(
        repository.allocate_issue_ids(conn, len(outcome.issues)),
        outcome.issues,
        strict=True,
    ):
        repository.insert_issue(conn, _loading_issue(run.id, issue_id, draft))
    updated = run.model_copy(
        update={
            "status": RunStatus.MIGRATED,
            "metrics": MigrationMetrics(
                records_read=run.metrics.records_read,
                readiness_rejected=run.metrics.readiness_rejected,
                transformation_rejected=run.metrics.transformation_rejected,
                blocked_at_load=outcome.blocked,
                loaded=outcome.loaded,
            ),
        }
    )
    repository.save_run(conn, updated)
    return updated


def _loading_issue(run_id: str, issue_id: str, draft) -> LoadingIssue:
    return LoadingIssue(
        id=issue_id,
        run_id=run_id,
        phase=IssuePhase.LOADING,
        record_key=draft.record_key,
        check_id=draft.check_id,
        check_name=draft.check_name,
        explanation=draft.explanation,
        severity=Severity.HIGH,
        resolution=ResolutionStatus.UNREVIEWED,
        note="",
        field=draft.field,
        database_constraint=draft.database_constraint,
        attempted_value=draft.attempted_value,
        record_number=draft.record_number,
        source_line=draft.source_line,
    )


def _readiness_issue(
    run_id: str, issue_id: str, draft: ReadinessIssueDraft
) -> ReadinessIssue:
    return ReadinessIssue(
        id=issue_id,
        run_id=run_id,
        phase=IssuePhase.READINESS,
        record_key=draft.record_key,
        check_id=draft.check_id,
        check_name=draft.check_name,
        explanation=draft.explanation,
        severity=Severity(draft.severity),
        resolution=ResolutionStatus.UNREVIEWED,
        note="",
        field=draft.field,
        source_value=draft.source_value,
        record_number=draft.record_number,
        source_line=draft.source_line,
    )


def _transformation_issue(
    run_id: str, issue_id: str, draft: TransformationIssueDraft
) -> TransformationIssue:
    return TransformationIssue(
        id=issue_id,
        run_id=run_id,
        phase=IssuePhase.TRANSFORMATION,
        record_key=draft.record_key,
        check_id=draft.check_id,
        check_name=draft.check_name,
        explanation=draft.explanation,
        severity=Severity.HIGH,
        resolution=ResolutionStatus.UNREVIEWED,
        note="",
        field=draft.field,
        source_value=draft.source_value,
        output_constraint=draft.output_constraint,
        record_number=draft.record_number,
        source_line=draft.source_line,
    )


def list_issues(
    run_id: str,
    *,
    phase: IssuePhase | None = None,
    severity: Severity | None = None,
    resolution: ResolutionStatus | None = None,
    search: str = "",
) -> list[MigrationIssue]:
    return repository.list_issues(
        run_id,
        phase=phase,
        severity=severity,
        resolution=resolution,
        search=search,
    )


def get_issue(issue_id: str) -> MigrationIssue | None:
    return repository.get_issue(issue_id)


def update_issue(
    issue_id: str,
    *,
    resolution: ResolutionStatus | None,
    note: str | None,
) -> MigrationIssue:
    """Save a resolution, a note, or both, and record the change.

    A field that is omitted stays as stored. An update that does not change
    either value does not add an audit event. The issue row and the audit
    event commit together.
    """
    with repository.transaction() as conn:
        return save_issue_resolution(
            conn, issue_id, resolution=resolution, note=note
        )


def save_issue_resolution(
    conn,
    issue_id: str,
    *,
    resolution: ResolutionStatus | None,
    note: str | None,
) -> MigrationIssue:
    """Update one issue inside the caller's transaction."""
    previous = repository.lock_issue(conn, issue_id)
    if previous is None:
        raise KeyError(issue_id)
    updated = repository.write_issue_resolution(
        conn, issue_id, resolution=resolution, note=note
    )
    if updated.resolution == previous.resolution and updated.note == previous.note:
        return updated
    repository.append_audit_event(
        conn,
        resolution_changed(
            occurred_at=utc_now_iso(),
            run_id=updated.run_id,
            issue_id=updated.id,
            record_key=updated.record_key,
            previous_resolution=previous.resolution.value,
            previous_note=previous.note,
            new_resolution=updated.resolution.value,
            new_note=updated.note,
        ),
    )
    return updated


def list_audit_events(run_id: str):
    return repository.list_audit_events(run_id)


def export_issues(
    run_id: str,
    *,
    phase: IssuePhase | None = None,
    severity: Severity | None = None,
    resolution: ResolutionStatus | None = None,
    search: str = "",
) -> bytes:
    """Render the stored issues that match the filters. Does not recompute them."""
    with repository.transaction(repeatable_read=True) as conn:
        run = repository.fetch_run(conn, run_id)
        if run is None:
            raise KeyError(run_id)
        issues = repository.fetch_issues(
            conn,
            run_id,
            phase=phase,
            severity=severity,
            resolution=resolution,
            search=search,
        )
    return render_issues_csv(run, issues)


def _count_values(run: Run) -> dict[str, int]:
    return {
        "records_read": run.metrics.records_read,
        "readiness_rejected": run.metrics.readiness_rejected,
        "transformation_rejected": run.metrics.transformation_rejected,
        "blocked_at_load": run.metrics.blocked_at_load,
        "loaded": run.metrics.loaded,
    }


def _verification_counts(run: Run) -> dict[str, int] | None:
    verification = run.verification
    if verification is None:
        return None
    return {
        "expected_records": verification.expected_records,
        "target_records_found": verification.target_records_found,
        "matching": verification.matching,
        "missing": verification.missing,
        "unexpected": verification.unexpected,
        "changed": verification.changed,
    }


def list_configurations() -> ConfigurationList:
    items = [
        ConfigurationSummary(
            id=row.configuration_id,
            name=row.name,
            created_at=row.configuration_created_at,
            latest_revision_id=row.id,
            latest_revision_number=row.revision_number,
            latest_revised_at=row.created_at,
            content_hash=row.content_hash,
            profile_id=row.profile_id,
            profile_version=row.profile_version,
        )
        for row in repository.list_configurations()
    ]
    return ConfigurationList(items=items)


def get_configuration(configuration_id: str) -> ConfigurationDetail | None:
    with repository.transaction() as conn:
        rows = repository.list_revisions(conn, configuration_id)
    if not rows:
        return None
    return _configuration_detail(rows)


def get_configuration_audit(configuration_id: str) -> ConfigurationAuditList | None:
    if get_configuration(configuration_id) is None:
        return None
    return ConfigurationAuditList(items=repository.list_configuration_audit(configuration_id))


def create_configuration(body: ConfigurationWrite) -> ConfigurationDetail:
    prepared = _prepare_saved(body)
    created_at = utc_now_iso()
    with repository.transaction() as conn:
        configuration_id = repository.allocate_configuration_id(conn)
        revision_id = repository.allocate_revision_id(conn)
        repository.insert_configuration(conn, configuration_id, created_at)
        repository.insert_revision(
            conn,
            revision_id=revision_id,
            configuration_id=configuration_id,
            revision_number=1,
            name=prepared.name,
            created_at=created_at,
            content_hash=prepared.content_hash,
            profile_id=prepared.profile_id,
            profile_version=prepared.profile_version,
            source_headers=prepared.headers,
            original_headers=prepared.original_headers,
            document=prepared.mapping_document,
            parent_revision_id=None,
            copied_from_revision_id=None,
        )
        repository.append_audit_event(
            conn,
            configuration_created(
                occurred_at=created_at,
                configuration_id=configuration_id,
                revision_id=revision_id,
                revision_number=1,
                name=prepared.name,
                profile_id=prepared.profile_id,
                profile_version=prepared.profile_version,
                content_hash=prepared.content_hash,
            ),
        )
        rows = repository.list_revisions(conn, configuration_id)
    return _configuration_detail(rows)


def revise_configuration(
    configuration_id: str, body: ConfigurationWrite
) -> ConfigurationDetail:
    prepared = _prepare_saved(body)
    created_at = utc_now_iso()
    with repository.transaction() as conn:
        repository.lock_configuration(conn, configuration_id)
        latest = repository.latest_revision(conn, configuration_id)
        if latest is None:
            raise KeyError(configuration_id)
        if latest.name == prepared.name and latest.content_hash == prepared.content_hash:
            raise ConflictError(
                "This configuration already has this name and content."
            )
        revision_number = latest.revision_number + 1
        revision_id = repository.allocate_revision_id(conn)
        repository.insert_revision(
            conn,
            revision_id=revision_id,
            configuration_id=configuration_id,
            revision_number=revision_number,
            name=prepared.name,
            created_at=created_at,
            content_hash=prepared.content_hash,
            profile_id=prepared.profile_id,
            profile_version=prepared.profile_version,
            source_headers=prepared.headers,
            original_headers=prepared.original_headers,
            document=prepared.mapping_document,
            parent_revision_id=latest.id,
            copied_from_revision_id=None,
        )
        repository.append_audit_event(
            conn,
            configuration_revised(
                occurred_at=created_at,
                configuration_id=configuration_id,
                revision_id=revision_id,
                revision_number=revision_number,
                name=prepared.name,
                content_hash=prepared.content_hash,
                previous_revision_id=latest.id,
                previous_revision_number=latest.revision_number,
                previous_name=latest.name,
                previous_content_hash=latest.content_hash,
            ),
        )
        rows = repository.list_revisions(conn, configuration_id)
    return _configuration_detail(rows)


def duplicate_configuration(
    configuration_id: str, body: ConfigurationDuplicate
) -> ConfigurationDetail:
    with repository.transaction() as conn:
        if body.revision_id:
            source = repository.fetch_revision(conn, body.revision_id)
            if source is None or source.configuration_id != configuration_id:
                raise KeyError(body.revision_id)
        else:
            source = repository.latest_revision(conn, configuration_id)
            if source is None:
                raise KeyError(configuration_id)
    prepared = prepare_configuration(
        name=body.name,
        column_mapping=source.document,
        source_headers=list(source.source_headers),
        original_headers=list(source.original_headers),
        profile=_require_profile(source.profile_id, source.profile_version),
    )
    created_at = utc_now_iso()
    with repository.transaction() as conn:
        new_id = repository.allocate_configuration_id(conn)
        revision_id = repository.allocate_revision_id(conn)
        repository.insert_configuration(conn, new_id, created_at)
        repository.insert_revision(
            conn,
            revision_id=revision_id,
            configuration_id=new_id,
            revision_number=1,
            name=prepared.name,
            created_at=created_at,
            content_hash=prepared.content_hash,
            profile_id=prepared.profile_id,
            profile_version=prepared.profile_version,
            source_headers=prepared.headers,
            original_headers=prepared.original_headers,
            document=prepared.mapping_document,
            parent_revision_id=None,
            copied_from_revision_id=source.id,
        )
        repository.append_audit_event(
            conn,
            configuration_created(
                occurred_at=created_at,
                configuration_id=new_id,
                revision_id=revision_id,
                revision_number=1,
                name=prepared.name,
                profile_id=prepared.profile_id,
                profile_version=prepared.profile_version,
                content_hash=prepared.content_hash,
                copied_from_revision_id=source.id,
            ),
        )
        rows = repository.list_revisions(conn, new_id)
    return _configuration_detail(rows)


def check_configuration_compatibility(
    configuration_id: str,
    contents: bytes,
    *,
    revision_id: str | None,
    profile_id: str | None,
) -> CompatibilityReport:
    with repository.transaction() as conn:
        if revision_id:
            stored = repository.fetch_revision(conn, revision_id)
            if stored is None or stored.configuration_id != configuration_id:
                raise KeyError(revision_id)
        else:
            stored = repository.latest_revision(conn, configuration_id)
            if stored is None:
                raise KeyError(configuration_id)
    parsed = parse_csv(
        contents, limits=_ingestion_limits(), max_columns=MAX_DISCOVERY_COLUMNS
    )
    compatibility = assess_compatibility(stored.source_headers, parsed.headers)
    errors = list(compatibility_errors(compatibility))
    if profile_id:
        profile = find_profile(profile_id)
        if profile is None:
            raise ConfigurationRejected((f"Unknown target profile '{profile_id}'.",))
        if profile.id != stored.profile_id or profile.version != stored.profile_version:
            errors.append(
                "This configuration uses profile "
                f"{stored.profile_id} version {stored.profile_version}."
            )
    return CompatibilityReport(
        configuration_id=stored.configuration_id,
        revision_id=stored.id,
        revision_number=stored.revision_number,
        content_hash=stored.content_hash,
        profile_id=stored.profile_id,
        profile_version=stored.profile_version,
        compatible=not errors,
        headers=list(parsed.headers),
        original_headers=list(parsed.original_headers),
        missing_columns=list(compatibility.missing_columns),
        unexpected_columns=list(compatibility.unexpected_columns),
        errors=errors,
    )


def _prepare_saved(body: ConfigurationWrite):
    profile = _require_profile(
        body.column_mapping.profile_id, body.column_mapping.profile_version
    )
    return prepare_configuration(
        name=body.name,
        column_mapping=body.column_mapping.model_dump(),
        source_headers=body.source_headers,
        original_headers=body.original_headers,
        profile=profile,
    )


def _require_profile(profile_id: str, profile_version: str):
    profile = find_profile(profile_id)
    if profile is None or profile.version != profile_version:
        raise ConfigurationRejected(
            (
                "The column mapping must use a known profile and its current version.",
            )
        )
    return profile


def _configuration_detail(rows) -> ConfigurationDetail:
    revisions: list[ConfigurationRevisionModel] = []
    previous: RevisionSnapshot | None = None
    for row in rows:
        current = RevisionSnapshot(
            revision_id=row.id,
            name=row.name,
            content_hash=row.content_hash,
            headers=row.source_headers,
            original_headers=row.original_headers,
            mapping_document=row.document,
        )
        difference = revision_difference(previous, current)
        revisions.append(
            ConfigurationRevisionModel(
                id=row.id,
                configuration_id=row.configuration_id,
                revision_number=row.revision_number,
                name=row.name,
                created_at=row.created_at,
                content_hash=row.content_hash,
                profile_id=row.profile_id,
                profile_version=row.profile_version,
                source_headers=list(row.source_headers),
                original_headers=list(row.original_headers),
                column_mapping=ColumnMappingDocument.model_validate(row.document),
                parent_revision_id=row.parent_revision_id,
                copied_from_revision_id=row.copied_from_revision_id,
                difference_from_previous=RevisionDifferenceModel(
                    previous_revision_id=difference.previous_revision_id,
                    name_changed=difference.name_changed,
                    content_changed=difference.content_changed,
                    headers_added=list(difference.headers_added),
                    headers_removed=list(difference.headers_removed),
                    header_order_changed=difference.header_order_changed,
                    original_headers_changed=difference.original_headers_changed,
                    ignored_added=list(difference.ignored_added),
                    ignored_removed=list(difference.ignored_removed),
                    field_changes=[
                        FieldDifference(
                            destination_field=change.destination_field,
                            aspect=change.aspect,
                            previous=change.previous,
                            current=change.current,
                        )
                        for change in difference.field_changes
                    ],
                ),
            )
        )
        previous = current
    first = rows[0]
    return ConfigurationDetail(
        id=first.configuration_id,
        created_at=first.configuration_created_at,
        revisions=revisions,
    )


def get_correction_draft(run_id: str) -> CorrectionDraftResponse:
    """Return the current correction proposal. Does not change the run."""
    with repository.transaction() as conn:
        if repository.fetch_run(conn, run_id) is None:
            raise KeyError(run_id)
        return _correction_response(
            conn, run_id, repository.has_ingested_source(conn, run_id)
        )


def save_correction_draft(
    run_id: str, body: CorrectionDraftWrite
) -> CorrectionDraftResponse:
    """Store a correction proposal. Source records and the migration stay as they are."""
    proposals = _proposals(body)
    with repository.transaction() as conn:
        parent = repository.fetch_run(conn, run_id, for_update=True)
        if parent is None:
            raise KeyError(run_id)
        if not repository.has_ingested_source(conn, run_id):
            raise ConflictError(
                "This run has no stored source records to correct. "
                "A review note does not change source data."
            )
        source = repository.fetch_ingested_source(conn, run_id)
        if source is None:
            raise ConflictError(
                "This run has no stored source records to correct. "
                "A review note does not change source data."
            )
        current = repository.fetch_correction_draft(conn, run_id, for_update=True)
        current_generation = 0 if current is None else current.generation
        if body.expected_generation != current_generation:
            raise ConflictError(
                f"The correction draft is version {current_generation}. "
                "Review that version again before saving."
            )
        if not proposals:
            if current is None or not current.items:
                raise ConflictError(
                    "The correction draft is already empty. "
                    "Stored source records were not modified."
                )
            applied = ()
        else:
            try:
                applied = review_corrections(source.records, proposals)
            except StaleCorrection as error:
                raise ConflictError(error.message) from error
        if current is not None and correction_fingerprint(
            tuple(_applied_from_row(item) for item in current.items)
        ) == correction_fingerprint(applied):
            raise ConflictError(
                "The correction draft is unchanged. "
                "Stored source records were not modified."
            )
        generation = current_generation + 1
        occurred_at = utc_now_iso()
        repository.replace_correction_draft(
            conn,
            run_id,
            generation,
            occurred_at,
            tuple(_item_row(item) for item in applied),
        )
        repository.append_audit_event(
            conn,
            correction_draft_saved(
                occurred_at=occurred_at,
                run_id=run_id,
                previous_generation=None if current is None else current.generation,
                generation=generation,
                previous_corrections=(
                    None
                    if current is None
                    else _audit_lines(tuple(_applied_from_row(item) for item in current.items))
                ),
                corrections=_audit_lines(applied),
            ),
        )
        return _correction_response(conn, run_id, True)


def create_revised_run(run_id: str, generation: int) -> RevisedMigration:
    """Create a new run from one reviewed correction version and rerun the pipeline.

    The source run, its records, its mapping, its configuration revision, its
    expectation snapshot, and its destination rows are not modified. Verification
    is not started.
    """
    with repository.transaction() as conn:
        parent = repository.fetch_run(conn, run_id, for_update=True)
        if parent is None:
            raise KeyError(run_id)
        if parent.engine_version != fixtures.ENGINE_VERSION:
            raise ConflictError(
                f"This run records engine version {parent.engine_version}, which is not "
                f"the current engine {fixtures.ENGINE_VERSION}. No revised migration was created."
            )
        profile = find_profile(parent.profile_id)
        if profile is None or profile.version != parent.profile_version:
            found = "missing" if profile is None else profile.version
            raise ConflictError(
                f"This run uses profile version {parent.profile_version}, which does not "
                f"match the loaded profile ({found}). No revised migration was created."
            )
        if not repository.has_ingested_source(conn, run_id):
            raise ConflictError(
                "This run has no stored source records to correct. "
                "No revised migration was created."
            )
        draft = repository.fetch_correction_draft(conn, run_id, for_update=True)
        current_generation = 0 if draft is None else draft.generation
        if draft is None or draft.generation != generation:
            raise ConflictError(
                f"The correction draft is version {current_generation}. "
                "Review that version before creating a revised migration."
            )
        existing = repository.find_revised_input(conn, run_id, generation)
        if existing is not None:
            raise ConflictError(
                f"Correction version {generation} already created run {existing.revised_run_id}. "
                "The completed migration was not changed."
            )
        if not draft.items:
            raise ConflictError(
                "The correction draft is empty. An empty draft cannot create "
                "a revised migration. Stored source records were not changed."
            )
        source = repository.fetch_ingested_source(conn, run_id)
        if source is None:
            raise ConflictError(
                "This run has no stored source records to correct. "
                "No revised migration was created."
            )
        try:
            revised_records, applied = apply_corrections(
                source.records,
                tuple(
                    ProposedCorrection(
                        record_number=item.record_number,
                        field_name=item.field_name,
                        original_value=item.original_value,
                        corrected_value=item.corrected_value,
                        reason=item.reason,
                    )
                    for item in draft.items
                ),
            )
        except StaleCorrection as error:
            raise ConflictError(error.message) from error
        original_headers, mapping_document = repository.fetch_mapping_provenance(
            conn, run_id
        )
        if mapping_document is not None and original_headers is None:
            raise ConflictError(
                "This run's column mapping has no original header text. "
                "No revised migration was created."
            )
        validated = None
        if mapping_document is not None:
            try:
                validated = require_mapping(
                    mapping_document, source.headers, original_headers, profile
                )
            except MappingRejected as error:
                raise ConflictError(
                    f"{error.message} No revised migration was created."
                ) from error
            projected = project_records(revised_records, validated)
            readiness = evaluate_readiness(projected, profile.readiness)
            issue_drafts = annotate_issues(readiness.issues, revised_records, validated)
        else:
            readiness = evaluate_readiness(revised_records, profile.readiness)
            issue_drafts = readiness.issues
        status = (
            RunStatus.READINESS_BLOCKED
            if readiness.records_eligible == 0
            else RunStatus.READY_TO_MIGRATE
        )
        created_at = utc_now_iso()
        canonical = canonical_revised_json(
            parent.id, generation, revised_records, applied
        )
        digest = content_hash(canonical)
        child_id = repository.allocate_run_id(conn)
        child = Run(
            id=child_id,
            name=_revised_name(parent.name, generation),
            status=status,
            created_at=created_at,
            source_file_name=parent.source_file_name,
            profile_id=profile.id,
            profile_version=profile.version,
            engine_version=fixtures.ENGINE_VERSION,
            metrics=MigrationMetrics(
                records_read=readiness.records_read,
                readiness_rejected=readiness.records_rejected,
                transformation_rejected=0,
                blocked_at_load=0,
                loaded=0,
            ),
            verification_status=VerificationStatus.NOT_RUN,
            verification_available=True,
            verification_mode="independent",
            configuration_id=parent.configuration_id,
            configuration_revision_id=parent.configuration_revision_id,
            configuration_revision_number=parent.configuration_revision_number,
            configuration_content_hash=parent.configuration_content_hash,
        )
        repository.insert_run(conn, child)
        repository.insert_ingested_source(
            conn,
            child_id,
            IngestedSource(
                profile_id=profile.id,
                profile_version=profile.version,
                byte_size=len(canonical.encode("utf-8")),
                headers=source.headers,
                records=revised_records,
            ),
            eligibility={
                outcome.record_number: outcome.eligible
                for outcome in readiness.outcomes
            },
            original_headers=original_headers,
            column_mapping=mapping_document,
            configuration_id=parent.configuration_id,
            configuration_revision_id=parent.configuration_revision_id,
            configuration_content_hash=parent.configuration_content_hash,
        )
        for issue_id, draft_issue in zip(
            repository.allocate_issue_ids(conn, len(issue_drafts)),
            issue_drafts,
            strict=True,
        ):
            repository.insert_issue(conn, _readiness_issue(child_id, issue_id, draft_issue))
        revised_input_id = repository.allocate_revised_input_id(conn)
        repository.insert_revised_input(
            conn,
            revised_input_id=revised_input_id,
            source_run_id=parent.id,
            revised_run_id=child_id,
            generation=generation,
            content_hash=digest,
            created_at=created_at,
            corrections=tuple(_item_row(item) for item in applied),
        )
        repository.link_revised_run(conn, child_id, parent.id, revised_input_id)
        repository.append_audit_event(
            conn,
            run_created(
                occurred_at=created_at,
                run_id=child_id,
                name=child.name,
                source_file_name=child.source_file_name,
                profile_id=child.profile_id,
                profile_version=child.profile_version,
                engine_version=child.engine_version,
                configuration_id=parent.configuration_id,
                configuration_revision_id=parent.configuration_revision_id,
                configuration_content_hash=parent.configuration_content_hash,
                revised_from_run_id=parent.id,
                correction_generation=generation,
            ),
        )
        repository.append_audit_event(
            conn,
            readiness_completed(
                occurred_at=created_at,
                run_id=child_id,
                status=status.value,
                records_read=readiness.records_read,
                readiness_rejected=readiness.records_rejected,
            ),
        )
        migration_started = status is RunStatus.READY_TO_MIGRATE
        if migration_started:
            current = repository.fetch_run(conn, child_id, for_update=True)
            if current is None:
                raise ConflictError("The revised run could not be read after it was stored.")
            loaded_run = _load_transformed_run(conn, _transform_ingested_run(conn, current))
            repository.append_audit_event(
                conn,
                migration_completed(
                    occurred_at=utc_now_iso(),
                    run_id=loaded_run.id,
                    previous_status=current.status.value,
                    new_status=loaded_run.status.value,
                    previous_counts=_count_values(current),
                    new_counts=_count_values(loaded_run),
                ),
            )
        repository.append_audit_event(
            conn,
            revised_run_created(
                occurred_at=created_at,
                run_id=parent.id,
                generation=generation,
                revised_run_id=child_id,
                revised_input_id=revised_input_id,
                content_hash=digest,
                migration_started=migration_started,
            ),
        )
        stored = repository.fetch_run(conn, child_id)
        if stored is None:
            raise ConflictError("The revised run could not be read after it was stored.")
        return RevisedMigration(
            run=stored,
            source_run_id=parent.id,
            generation=generation,
            revised_input_id=revised_input_id,
            migration_started=migration_started,
            corrections=[_api_correction(item) for item in applied],
        )


def correction_context(run_id: str, issue_id: str) -> CorrectionContext:
    """Locate the stored source cell behind an issue, when one exists.

    The result is a reading aid for an explicit correction. It does not save
    a correction, a note, or a resolution.
    """
    with repository.transaction() as conn:
        run = repository.fetch_run(conn, run_id)
        if run is None:
            raise KeyError(run_id)
        issue = repository.fetch_issue(conn, issue_id)
        if issue is None or issue.run_id != run_id:
            raise KeyError(issue_id)
        if not repository.has_ingested_source(conn, run_id):
            return CorrectionContext(
                source_available=False,
                message=(
                    "This run has no stored source records. A review decision "
                    "does not change source data, and there is nothing to correct."
                ),
                matches=[],
            )
        source = repository.fetch_ingested_source(conn, run_id)
        if source is None:
            return CorrectionContext(
                source_available=False,
                message=(
                    "This run has no stored source records. A review decision "
                    "does not change source data, and there is nothing to correct."
                ),
                matches=[],
            )
        profile = find_profile(run.profile_id)
        if profile is None:
            return CorrectionContext(
                source_available=True,
                message="The destination profile for this run is not available.",
                matches=[],
            )
        original_headers, mapping_document = repository.fetch_mapping_provenance(
            conn, run_id
        )
        validated = None
        if mapping_document is not None and original_headers is not None:
            try:
                validated = require_mapping(
                    mapping_document, source.headers, original_headers, profile
                )
            except MappingRejected:
                validated = None
        chosen = _correction_matches(source.records, profile.key_field, validated, issue)
        if chosen.ambiguous:
            return CorrectionContext(
                source_available=True,
                message=(
                    "This finding does not identify one stored source record. "
                    "A business key was not treated as a row number, and no "
                    "record was selected."
                ),
                matches=[],
            )
        if not chosen.records:
            return CorrectionContext(
                source_available=True,
                message=(
                    "This finding does not identify a stored source record. "
                    "Saving a resolution or a note does not change the source."
                ),
                matches=[],
            )
        if len(chosen.records) > 1:
            message = (
                "More than one stored source record matches this finding. "
                "Choose the record number and source line. No record was selected."
            )
        else:
            message = (
                "A source correction is separate from the review decision. "
                "Saving a note does not change the stored source value. "
                "A correction stays a draft until a revised migration is created."
            )
        return CorrectionContext(
            source_available=True,
            message=message,
            matches=_match_models(chosen.records, validated, issue),
        )


def _proposals(body: CorrectionDraftWrite) -> tuple[ProposedCorrection, ...]:
    return tuple(
        ProposedCorrection(
            record_number=item.record_number,
            field_name=item.field_name,
            original_value=item.original_value,
            corrected_value=item.corrected_value,
            reason=item.reason,
        )
        for item in body.items
    )


def _item_row(item: AppliedCorrection) -> CorrectionItemRow:
    return CorrectionItemRow(
        record_number=item.record_number,
        source_line=item.source_line,
        field_name=item.field_name,
        original_value=item.original_value,
        corrected_value=item.corrected_value,
        reason=item.reason,
    )


def _applied_from_row(item: CorrectionItemRow) -> AppliedCorrection:
    return AppliedCorrection(
        record_number=item.record_number,
        source_line=item.source_line,
        field_name=item.field_name,
        original_value=item.original_value,
        corrected_value=item.corrected_value,
        reason=item.reason,
    )


def _api_correction(item: AppliedCorrection) -> CorrectionItem:
    return CorrectionItem(
        record_number=item.record_number,
        source_line=item.source_line,
        field_name=item.field_name,
        original_value=item.original_value,
        corrected_value=item.corrected_value,
        reason=item.reason,
    )


def _audit_lines(items: tuple[AppliedCorrection, ...]) -> list[str]:
    return [
        json.dumps(
            {
                "corrected_value": item.corrected_value,
                "field_name": item.field_name,
                "original_value": item.original_value,
                "reason": item.reason,
                "record_number": item.record_number,
                "source_line": item.source_line,
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        for item in items
    ]


def _correction_response(conn, run_id: str, source_available: bool) -> CorrectionDraftResponse:
    draft = repository.fetch_correction_draft(conn, run_id)
    links = repository.list_revised_inputs(conn, run_id)
    generation = 0 if draft is None else draft.generation
    applied = next((link for link in links if link.generation == generation), None)
    items = [] if draft is None else [_api_correction(_applied_from_row(item)) for item in draft.items]
    return CorrectionDraftResponse(
        run_id=run_id,
        source_available=source_available,
        generation=generation,
        items=items,
        applied_run_id=None if applied is None else applied.revised_run_id,
        revised_runs=[
            RevisedRunLink(
                generation=link.generation,
                revised_run_id=link.revised_run_id,
                revised_input_id=link.id,
                content_hash=link.content_hash,
            )
            for link in links
        ],
    )


def _revised_name(name: str, generation: int) -> str:
    suffix = f" (revised {generation})"
    limit = 180
    if len(name) + len(suffix) <= limit:
        return name + suffix
    return name[: limit - len(suffix)].rstrip() + suffix


def _correction_matches(records, key_field: str, validated, issue):
    column = _key_column(key_field, validated)
    if (
        issue.record_number is None
        and issue.source_line is None
        and column is None
    ):
        return match_correction_records(
            (),
            key_column=key_field,
            record_key=issue.record_key,
        )
    return match_correction_records(
        records,
        key_column=column or key_field,
        record_key=issue.record_key,
        record_number=issue.record_number,
        source_line=issue.source_line,
    )


def _match_models(chosen, validated, issue) -> list[CorrectionMatch]:
    suggested = _suggested_source_field(validated, issue.field, chosen)
    dest_by_source = _destination_by_source(validated, chosen)
    matches: list[CorrectionMatch] = []
    for record in chosen:
        suggested_value = None
        if suggested is not None:
            for cell in record.values:
                if cell.name == suggested:
                    suggested_value = cell.value
                    break
        matches.append(
            CorrectionMatch(
                record_number=record.record_number,
                source_line=record.source_line,
                suggested_field=suggested if suggested_value is not None else None,
                suggested_value=suggested_value,
                fields=[
                    SourceCell(
                        name=cell.name,
                        value=cell.value,
                        destination_field=dest_by_source.get(cell.name),
                    )
                    for cell in record.values
                ],
            )
        )
    return matches


def _key_column(key_field: str, validated) -> str | None:
    if validated is None:
        return key_field
    try:
        binding = validated.binding(key_field)
    except KeyError:
        return None
    if binding.absent or not binding.source_column:
        return None
    return binding.source_column


def _suggested_source_field(validated, field_name: str, records) -> str | None:
    if validated is not None:
        try:
            binding = validated.binding(field_name)
        except KeyError:
            binding = None
        if binding is not None and not binding.absent and binding.source_column:
            return binding.source_column
        return None
    if records and any(cell.name == field_name for cell in records[0].values):
        return field_name
    return None


def _destination_by_source(validated, records) -> dict[str, str]:
    if validated is None:
        if not records:
            return {}
        return {cell.name: cell.name for cell in records[0].values}
    found: dict[str, str] = {}
    for field in validated.fields:
        if field.source_column and not field.absent:
            found[field.source_column] = field.destination_field
    return found

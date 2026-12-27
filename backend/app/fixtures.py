"""Synthetic fixture data.

Completely fabricated — no real patient information. Startup inserts these
runs and issues into PostgreSQL once. They are historical canned results.
New uploads are parsed by ingestion and are not built from this file.
"""

from app.models import (
    LoadingIssue,
    MigrationIssue,
    MigrationMetrics,
    ReadinessIssue,
    Run,
    RunStatus,
    Severity,
    TargetFieldContract,
    TargetProfile,
    TransformationIssue,
    VerificationAttempt,
    VerificationFinding,
    VerificationIssue,
    VerificationMetrics,
    VerificationStatus,
)
from app.profiles import ProfileDefinition, patient_profile, shipped_profiles

ENGINE_VERSION = "0.1.0"
MAX_FILE_SIZE_MB = 5
MAX_ROWS = 10_000
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024

def _publish_profile(profile: ProfileDefinition) -> TargetProfile:
    """Project a validated profile file onto the HTTP summary."""
    return TargetProfile(
        id=profile.id,
        name=profile.name,
        version=profile.version,
        entity=profile.entity,
        input_contract=profile.input_contract,
        output_contract=profile.output_contract,
        key_field=profile.key_field,
        field_count=len(profile.source_fields),
        readiness_check_count=profile.readiness_check_count,
        output_check_count=profile.output_check_count,
        source_fields=[field.name for field in profile.source_fields],
        target_fields=[
            TargetFieldContract(
                name=field.name,
                type=field.type_name,
                required=field.required,
                max_length=field.max_length,
                allowed_values=(
                    None if field.allowed_values is None else list(field.allowed_values)
                ),
            )
            for field in profile.target_fields
        ],
    )


PATIENT_PROFILE = _publish_profile(patient_profile())
PROFILES: tuple[TargetProfile, ...] = tuple(
    _publish_profile(profile)
    for profile in sorted(
        shipped_profiles(),
        key=lambda profile: (profile.id != "profile-patient-v1", profile.id),
    )
)

RUNS: tuple[Run, ...] = (
    Run(
        id="run-1043",
        name="Cutover rehearsal 3",
        status=RunStatus.MIGRATED,
        created_at="2026-09-04T14:12:00Z",
        source_file_name="legacy-patients-rehearsal-3.csv",
        profile_id=PATIENT_PROFILE.id,
        profile_version=PATIENT_PROFILE.version,
        engine_version=ENGINE_VERSION,
        metrics=MigrationMetrics(
            records_read=420,
            readiness_rejected=3,
            transformation_rejected=2,
            blocked_at_load=1,
            loaded=414,
        ),
        verification_status=VerificationStatus.ISSUES_FOUND,
        verification=VerificationMetrics(
            expected_records=414,
            target_records_found=414,
            matching=412,
            missing=1,
            unexpected=1,
            changed=1,
        ),
        verification_attempts=[
            VerificationAttempt(
                attempted_at="2026-09-04T14:18:00Z",
                outcome=VerificationStatus.ISSUES_FOUND,
                summary="3 discrepancies found against 414 expected records.",
            )
        ],
    ),
    Run(
        id="run-1042",
        name="Cutover rehearsal 2",
        status=RunStatus.MIGRATED,
        created_at="2026-08-28T09:47:00Z",
        source_file_name="legacy-patients-rehearsal-2.csv",
        profile_id=PATIENT_PROFILE.id,
        profile_version=PATIENT_PROFILE.version,
        engine_version=ENGINE_VERSION,
        metrics=MigrationMetrics(
            records_read=415,
            readiness_rejected=0,
            transformation_rejected=0,
            blocked_at_load=0,
            loaded=415,
        ),
        verification_status=VerificationStatus.PASSED,
        verification=VerificationMetrics(
            expected_records=415,
            target_records_found=415,
            matching=415,
            missing=0,
            unexpected=0,
            changed=0,
        ),
        verification_attempts=[
            VerificationAttempt(
                attempted_at="2026-08-28T10:02:00Z",
                outcome=VerificationStatus.PASSED,
                summary="415 expected records all present and unchanged.",
            )
        ],
    ),
    Run(
        id="run-1041",
        name="Readiness blocked extract",
        status=RunStatus.READINESS_BLOCKED,
        created_at="2026-08-27T16:30:00Z",
        source_file_name="legacy-patients-empty.csv",
        profile_id=PATIENT_PROFILE.id,
        profile_version=PATIENT_PROFILE.version,
        engine_version=ENGINE_VERSION,
        metrics=MigrationMetrics(
            records_read=2,
            readiness_rejected=2,
            transformation_rejected=0,
            blocked_at_load=0,
            loaded=0,
        ),
        verification_status=VerificationStatus.NOT_RUN,
    ),
    Run(
        id="run-1040",
        name="Cutover rehearsal 1",
        status=RunStatus.FAILED,
        created_at="2026-08-21T11:05:00Z",
        source_file_name="legacy-patients-rehearsal-1.csv",
        profile_id=PATIENT_PROFILE.id,
        profile_version=PATIENT_PROFILE.version,
        engine_version=ENGINE_VERSION,
        metrics=MigrationMetrics(
            records_read=0,
            readiness_rejected=0,
            transformation_rejected=0,
            blocked_at_load=0,
            loaded=0,
        ),
        verification_status=VerificationStatus.NOT_RUN,
        error_message=(
            "The source file could not be read: row 14 has 7 columns but the header "
            "declares 9. No target records were written and no results were retained."
        ),
    ),
    Run(
        id="run-1039",
        name="Readiness rehearsal",
        status=RunStatus.READY_TO_MIGRATE,
        created_at="2026-08-18T15:40:00Z",
        source_file_name="legacy-patients-readiness.csv",
        profile_id=PATIENT_PROFILE.id,
        profile_version=PATIENT_PROFILE.version,
        engine_version=ENGINE_VERSION,
        metrics=MigrationMetrics(
            records_read=80,
            readiness_rejected=1,
            transformation_rejected=0,
            blocked_at_load=0,
            loaded=0,
        ),
        verification_status=VerificationStatus.NOT_RUN,
    ),
    Run(
        id="run-1038",
        name="Target unreachable rehearsal",
        status=RunStatus.MIGRATED,
        created_at="2026-08-14T10:22:00Z",
        source_file_name="legacy-patients-target-down.csv",
        profile_id=PATIENT_PROFILE.id,
        profile_version=PATIENT_PROFILE.version,
        engine_version=ENGINE_VERSION,
        metrics=MigrationMetrics(
            records_read=50,
            readiness_rejected=0,
            transformation_rejected=0,
            blocked_at_load=0,
            loaded=50,
        ),
        verification_status=VerificationStatus.VERIFICATION_FAILED,
        verification_error=(
            "The target schema could not be read: connection refused. "
            "No verification issues were produced."
        ),
        verification_attempts=[
            VerificationAttempt(
                attempted_at="2026-08-14T10:28:00Z",
                outcome=VerificationStatus.VERIFICATION_FAILED,
                summary="The target schema could not be read.",
            )
        ],
    ),
)

ISSUES: tuple[MigrationIssue, ...] = (
    ReadinessIssue(
        id="iss-001",
        run_id="run-1043",
        phase="readiness",
        record_key="PAT-1001",
        check_id="RDY-KEY-01",
        check_name="Record identifier is missing",
        explanation=(
            "Every source record must carry a non-empty patient_ref so it can be matched later."
        ),
        severity=Severity.HIGH,
        field="patient_ref",
        source_value="(empty)",
        resolution="confirmed-defect",
        note="Blank identifier in the extract. Raised with the source-system team.",
    ),
    ReadinessIssue(
        id="iss-002",
        run_id="run-1043",
        phase="readiness",
        record_key="PAT-1004",
        check_id="RDY-REQ-01",
        check_name="Required family name is missing",
        explanation=(
            "A source record without a family name cannot be transformed into a valid target record."
        ),
        severity=Severity.HIGH,
        field="family_name",
        source_value="(empty)",
        resolution="unreviewed",
        note="",
    ),
    ReadinessIssue(
        id="iss-003",
        run_id="run-1043",
        phase="readiness",
        record_key="PAT-1007",
        check_id="RDY-FMT-01",
        check_name="Date of birth is not a valid date",
        explanation="date_of_birth must be a calendar date in YYYY-MM-DD form.",
        severity=Severity.HIGH,
        field="date_of_birth",
        source_value="32/13/1980",
        resolution="unreviewed",
        note="",
    ),
    TransformationIssue(
        id="iss-004",
        run_id="run-1043",
        phase="transformation",
        record_key="PAT-1012",
        check_id="XFM-ENUM-01",
        check_name="Administrative sex cannot be mapped",
        explanation=(
            "The source value has no corresponding allowed value in the target profile, "
            "so a valid target record could not be produced."
        ),
        severity=Severity.MEDIUM,
        field="administrative_sex",
        source_value="X",
        output_constraint="administrative_sex IN ('F', 'M', 'U')",
        resolution="unreviewed",
        note="",
    ),
    TransformationIssue(
        id="iss-005",
        run_id="run-1043",
        phase="transformation",
        record_key="PAT-1015",
        check_id="XFM-LEN-01",
        check_name="Given name exceeds the target field length",
        explanation=(
            "The transformed given_name is longer than the 40 characters allowed by the target profile."
        ),
        severity=Severity.MEDIUM,
        field="given_name",
        source_value="Alexandria-Constantina-Marie-Elisabeth",
        output_constraint="given_name VARCHAR(40)",
        resolution="accepted",
        note="Known source-system overflow. Tracked separately for a later extract.",
    ),
    LoadingIssue(
        id="iss-006",
        run_id="run-1043",
        phase="loading",
        record_key="PAT-1021",
        check_id="LOD-UK-01",
        check_name="Target unique constraint refused the record",
        explanation=(
            "A structurally valid target record was unexpectedly refused by the database. "
            "This is an anomaly: the record already passed target-format validation, so the "
            "profile and the target schema disagree."
        ),
        severity=Severity.HIGH,
        field="patient_ref",
        database_constraint="UNIQUE (patient_ref)",
        attempted_value="PAT-1021",
        resolution="unreviewed",
        note="",
    ),
    VerificationIssue(
        id="iss-007",
        run_id="run-1043",
        phase="verification",
        record_key="PAT-1024",
        check_id="VFY-MISS-01",
        check_name="Expected record is missing from the target",
        explanation=(
            "The transformation stage expected this record to be present. "
            "An independent read of the target did not find it."
        ),
        severity=Severity.HIGH,
        finding=VerificationFinding.MISSING,
        field="patient_ref",
        expected_value="PAT-1024",
        found_value="(absent)",
        current=True,
        resolution="unreviewed",
        note="",
    ),
    VerificationIssue(
        id="iss-008",
        run_id="run-1043",
        phase="verification",
        record_key="PAT-1027",
        check_id="VFY-CHG-01",
        check_name="A loaded value does not match what was expected",
        explanation=(
            "The record is present in the target, but family_name differs from the "
            "expectation snapshot written at transform time."
        ),
        severity=Severity.HIGH,
        finding=VerificationFinding.CHANGED,
        field="family_name",
        expected_value="Northgate",
        found_value="Northgat",
        current=True,
        resolution="unreviewed",
        note="",
    ),
    VerificationIssue(
        id="iss-009",
        run_id="run-1043",
        phase="verification",
        record_key="PAT-1099",
        check_id="VFY-UNX-01",
        check_name="Unexpected record found in the target",
        explanation=(
            "An independent read of the target found a record that was not in the "
            "expectation snapshot for this run."
        ),
        severity=Severity.MEDIUM,
        finding=VerificationFinding.UNEXPECTED,
        field="patient_ref",
        expected_value="(absent)",
        found_value="PAT-1099",
        current=True,
        resolution="false-positive",
        note="Seeded demonstration row left in the target from an earlier experiment.",
    ),
    ReadinessIssue(
        id="iss-010",
        run_id="run-1041",
        phase="readiness",
        record_key="PAT-2001",
        check_id="RDY-KEY-01",
        check_name="Record identifier is missing",
        explanation=(
            "Every source record must carry a non-empty patient_ref so it can be matched later."
        ),
        severity=Severity.HIGH,
        field="patient_ref",
        source_value="(empty)",
        resolution="unreviewed",
        note="",
    ),
    ReadinessIssue(
        id="iss-011",
        run_id="run-1041",
        phase="readiness",
        record_key="PAT-2002",
        check_id="RDY-REQ-01",
        check_name="Required family name is missing",
        explanation=(
            "A source record without a family name cannot be transformed into a valid target record."
        ),
        severity=Severity.HIGH,
        field="family_name",
        source_value="(empty)",
        resolution="unreviewed",
        note="",
    ),
    ReadinessIssue(
        id="iss-012",
        run_id="run-1039",
        phase="readiness",
        record_key="PAT-3001",
        check_id="RDY-FMT-01",
        check_name="Date of birth is not a valid date",
        explanation="date_of_birth must be a calendar date in YYYY-MM-DD form.",
        severity=Severity.MEDIUM,
        field="date_of_birth",
        source_value="1980-00-00",
        resolution="unreviewed",
        note="",
    ),
)

"""Domain model and HTTP request/response contracts.

Field names are snake_case in JSON. The frontend maps these to its camelCase
types at stage 5. Timestamps are ISO 8601 UTC strings (YYYY-MM-DDTHH:MM:SSZ).
"""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RunStatus(StrEnum):
    CREATED = "created"
    READINESS_BLOCKED = "readiness-blocked"
    READY_TO_MIGRATE = "ready-to-migrate"
    TRANSFORMED = "transformed"
    MIGRATED = "migrated"
    FAILED = "failed"


class VerificationStatus(StrEnum):
    NOT_RUN = "not-run"
    PASSED = "passed"
    ISSUES_FOUND = "issues-found"
    VERIFICATION_FAILED = "verification-failed"


class IssuePhase(StrEnum):
    READINESS = "readiness"
    TRANSFORMATION = "transformation"
    LOADING = "loading"
    VERIFICATION = "verification"
    EXTERNAL_COMPARISON = "external-comparison"


class VerificationFinding(StrEnum):
    MISSING = "missing"
    UNEXPECTED = "unexpected"
    CHANGED = "changed"


class Severity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ResolutionStatus(StrEnum):
    UNREVIEWED = "unreviewed"
    CONFIRMED_DEFECT = "confirmed-defect"
    FALSE_POSITIVE = "false-positive"
    ACCEPTED = "accepted"


PHASE_ORDER = (
    IssuePhase.READINESS,
    IssuePhase.TRANSFORMATION,
    IssuePhase.LOADING,
    IssuePhase.VERIFICATION,
    IssuePhase.EXTERNAL_COMPARISON,
)


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TargetFieldContract(ApiModel):
    name: str
    type: str
    required: bool
    max_length: int | None = None
    allowed_values: list[str] | None = None


class TargetProfile(ApiModel):
    id: str
    name: str
    version: str
    entity: str
    input_contract: str
    output_contract: str
    key_field: str
    field_count: int
    readiness_check_count: int
    output_check_count: int
    source_fields: list[str]
    target_fields: list[TargetFieldContract]


class MigrationMetrics(ApiModel):
    records_read: int
    readiness_rejected: int
    transformation_rejected: int
    blocked_at_load: int
    loaded: int

    @property
    def total_accounted(self) -> int:
        return (
            self.readiness_rejected
            + self.transformation_rejected
            + self.blocked_at_load
            + self.loaded
        )


class VerificationMetrics(ApiModel):
    expected_records: int
    target_records_found: int
    matching: int
    missing: int
    unexpected: int
    changed: int


class VerificationAttempt(ApiModel):
    attempted_at: str
    outcome: VerificationStatus
    summary: str


class ExternalFieldRule(ApiModel):
    destination_field: str
    source_column: str | None
    absent: bool
    date_format: str | None


class ExternalRepresentation(ApiModel):
    """Declared export rules. Nothing here is inferred at comparison time."""

    empty_is_null: bool
    null_token: str | None
    fields: list[ExternalFieldRule]
    ignored_columns: list[str]


class ExternalComparisonAttempt(ApiModel):
    attempted_at: str
    outcome: VerificationStatus
    summary: str
    file_name: str
    byte_size: int
    content_hash: str
    mapping_hash: str
    snapshot_content_hash: str | None
    profile_id: str
    profile_version: str
    key_field: str
    comparison_source: Literal["external-csv"]
    representation: ExternalRepresentation
    # Present only when this attempt completed. A failure leaves this empty
    # and does not replace the last completed attempt.
    metrics: VerificationMetrics | None = None

    @model_validator(mode="after")
    def metrics_follow_outcome(self) -> "ExternalComparisonAttempt":
        completed = self.outcome in {
            VerificationStatus.PASSED,
            VerificationStatus.ISSUES_FOUND,
        }
        failed = self.outcome is VerificationStatus.VERIFICATION_FAILED
        if self.outcome is VerificationStatus.NOT_RUN:
            raise ValueError("an external comparison attempt is never not-run")
        if completed and self.metrics is None:
            raise ValueError("a completed external comparison stores its counts")
        if failed and self.metrics is not None:
            raise ValueError("a failed external comparison does not publish counts")
        return self


class ExternalComparison(ApiModel):
    """Latest attempt and the last attempt that completed, kept separate."""

    latest_attempt: ExternalComparisonAttempt | None = None
    last_completed: ExternalComparisonAttempt | None = None
    attempts: list[ExternalComparisonAttempt] = Field(default_factory=list)


class Run(ApiModel):
    id: str
    name: str
    status: RunStatus
    created_at: str
    source_file_name: str | None
    profile_id: str
    profile_version: str
    engine_version: str
    metrics: MigrationMetrics
    verification_status: VerificationStatus
    verification: VerificationMetrics | None = None
    verification_attempts: list[VerificationAttempt] = Field(default_factory=list)
    error_message: str | None = None
    verification_error: str | None = None
    # True when verification can be requested. The mode says which path runs.
    verification_available: bool = True
    # independent: compare the destination with the stored snapshot.
    # demonstration: fixture runs replay a canned result and do not read the target.
    verification_mode: Literal["independent", "demonstration"] = "demonstration"
    # Exported-file comparison. Empty until one is attempted. It does not
    # replace verification_status or verification.
    external_comparison: ExternalComparison = Field(default_factory=ExternalComparison)
    # Set only when this run confirmed a saved configuration revision.
    configuration_id: str | None = None
    configuration_revision_id: str | None = None
    configuration_revision_number: int | None = None
    configuration_content_hash: str | None = None
    # Set only when this run was created from an explicit source correction.
    revised_from_run_id: str | None = None
    revised_input_id: str | None = None
    correction_generation: int | None = None

    @model_validator(mode="after")
    def validate_counts(self) -> "Run":
        metrics = self.metrics
        if self.status is RunStatus.MIGRATED:
            if metrics.records_read != metrics.total_accounted:
                raise ValueError(
                    "count invariant: records_read must equal readiness_rejected + "
                    "transformation_rejected + blocked_at_load + loaded"
                )
        elif self.status is RunStatus.READINESS_BLOCKED:
            if (
                metrics.records_read != metrics.readiness_rejected
                or metrics.transformation_rejected
                or metrics.blocked_at_load
                or metrics.loaded
            ):
                raise ValueError(
                    "a readiness-blocked run must reject every record at readiness"
                )
        elif self.status is RunStatus.FAILED:
            if metrics.total_accounted or metrics.records_read:
                raise ValueError("a failed run must retain no counts or partial results")
        elif self.status is RunStatus.READY_TO_MIGRATE:
            if (
                metrics.transformation_rejected
                or metrics.blocked_at_load
                or metrics.loaded
            ):
                raise ValueError(
                    "a ready-to-migrate run has not transformed or loaded records"
                )
            if metrics.readiness_rejected >= metrics.records_read:
                raise ValueError(
                    "a ready-to-migrate run must keep at least one record "
                    "eligible for transformation"
                )
        elif self.status is RunStatus.TRANSFORMED:
            if metrics.blocked_at_load or metrics.loaded:
                raise ValueError(
                    "a transformed run is waiting to be loaded and has no loaded records"
                )
            if (
                metrics.readiness_rejected + metrics.transformation_rejected
                > metrics.records_read
            ):
                raise ValueError(
                    "rejected records cannot exceed the records that were read"
                )
        elif self.status is RunStatus.CREATED:
            if (
                metrics.readiness_rejected
                or metrics.transformation_rejected
                or metrics.blocked_at_load
                or metrics.loaded
            ):
                raise ValueError(
                    "an ingested run has not been checked for readiness, "
                    "transformed, or loaded"
                )
            if metrics.records_read < 1:
                raise ValueError("an ingested run records at least one source record")
        return self


class IssueBase(ApiModel):
    id: str
    run_id: str
    record_key: str
    check_id: str
    check_name: str
    explanation: str
    severity: Severity
    resolution: ResolutionStatus
    note: str
    field: str
    # Stored source identity when the pipeline recorded one. Null when the
    # finding only names a business key. A business key is not a row number.
    record_number: int | None = None
    source_line: int | None = None


class ReadinessIssue(IssueBase):
    phase: Literal[IssuePhase.READINESS]
    source_value: str


class TransformationIssue(IssueBase):
    phase: Literal[IssuePhase.TRANSFORMATION]
    source_value: str
    output_constraint: str


class LoadingIssue(IssueBase):
    phase: Literal[IssuePhase.LOADING]
    database_constraint: str
    attempted_value: str


class VerificationIssue(IssueBase):
    phase: Literal[IssuePhase.VERIFICATION]
    finding: VerificationFinding
    expected_value: str
    found_value: str
    # False when this finding is kept only because a resolution or note was recorded.
    current: bool


class ExternalComparisonIssue(IssueBase):
    phase: Literal[IssuePhase.EXTERNAL_COMPARISON]
    finding: VerificationFinding
    expected_value: str
    found_value: str
    # False when this finding is kept only because a resolution or note was recorded.
    current: bool


MigrationIssue = Annotated[
    ReadinessIssue
    | TransformationIssue
    | LoadingIssue
    | VerificationIssue
    | ExternalComparisonIssue,
    Field(discriminator="phase"),
]


class ServiceMeta(ApiModel):
    engine_version: str
    max_file_size_mb: int
    max_rows: int
    max_discovery_columns: int


class DiscoveredColumn(ApiModel):
    name: str
    original_name: str
    column_index: int
    non_empty_count: int
    empty_count: int
    distinct_count: int
    max_length: int
    observed_type: Literal["empty", "integer", "decimal", "date", "boolean", "text"]
    suggestion: str
    examples: list[str]


class DiscoverySampleRow(ApiModel):
    record_number: int
    source_line: int
    values: list[str]


class SourceDiscoveryReport(ApiModel):
    """A bounded preview. It is not a run, a mapping, or a readiness result."""

    byte_size: int
    record_count: int
    headers: list[str]
    original_headers: list[str]
    columns: list[DiscoveredColumn]
    sample_rows: list[DiscoverySampleRow]
    sample_row_limit: int
    example_limit: int
    preview_truncated: bool


class ProfileList(ApiModel):
    items: list[TargetProfile]


class RunList(ApiModel):
    items: list[Run]
    total: int
    limit: int
    offset: int


class IssueList(ApiModel):
    items: list[MigrationIssue]
    total: int
    limit: int
    offset: int


class IssueResolutionUpdate(ApiModel):
    resolution: ResolutionStatus | None = None
    note: str | None = None

    @model_validator(mode="after")
    def require_a_change(self) -> "IssueResolutionUpdate":
        if self.resolution is None and self.note is None:
            raise ValueError("provide resolution, note, or both")
        return self


AuditValue = str | int | None | list[str]


class AuditEvent(ApiModel):
    id: int
    occurred_at: str
    event_type: Literal[
        "run_created",
        "readiness_completed",
        "migration_completed",
        "verification_attempted",
        "resolution_changed",
        "correction_draft_saved",
        "revised_run_created",
        "external_comparison_attempted",
    ]
    run_id: str
    issue_id: str | None = None
    summary: str
    previous_values: dict[str, AuditValue] | None = None
    new_values: dict[str, AuditValue] | None = None


class AuditEventList(ApiModel):
    items: list[AuditEvent]


class MappingCodeValue(ApiModel):
    source_value: str
    destination_value: str


class MappingFieldDocument(ApiModel):
    destination_field: str
    source_column: str | None
    absent: bool
    date_format: str | None
    codes_reviewed: bool
    code_values: list[MappingCodeValue]


class ColumnMappingDocument(ApiModel):
    profile_id: str
    profile_version: str
    fields: list[MappingFieldDocument]
    ignored_columns: list[str]


class MappingSuggestionModel(ApiModel):
    destination_field: str
    source_column: str
    reason: str


class MappingCodeInventory(ApiModel):
    source_column: str
    values: list[str]
    distinct_count: int
    truncated: bool


class MappingDestinationField(ApiModel):
    name: str
    required: bool
    business_key: bool
    type_name: str
    max_length: int | None
    allowed_values: list[str] | None
    operation: str


class MappingValidationModel(ApiModel):
    accepted: bool
    errors: list[str]


class ConfigurationWrite(ApiModel):
    name: str
    source_headers: list[str]
    original_headers: list[str]
    column_mapping: ColumnMappingDocument


class ConfigurationDuplicate(ApiModel):
    name: str
    revision_id: str | None = None


class FieldDifference(ApiModel):
    destination_field: str
    aspect: str
    previous: str
    current: str


class RevisionDifferenceModel(ApiModel):
    previous_revision_id: str | None
    name_changed: bool
    content_changed: bool
    headers_added: list[str]
    headers_removed: list[str]
    header_order_changed: bool
    original_headers_changed: bool
    ignored_added: list[str]
    ignored_removed: list[str]
    field_changes: list[FieldDifference]


class ConfigurationRevisionModel(ApiModel):
    id: str
    configuration_id: str
    revision_number: int
    name: str
    created_at: str
    content_hash: str
    profile_id: str
    profile_version: str
    source_headers: list[str]
    original_headers: list[str]
    column_mapping: ColumnMappingDocument
    parent_revision_id: str | None
    copied_from_revision_id: str | None
    difference_from_previous: RevisionDifferenceModel


class ConfigurationDetail(ApiModel):
    id: str
    created_at: str
    revisions: list[ConfigurationRevisionModel]


class ConfigurationSummary(ApiModel):
    id: str
    name: str
    created_at: str
    latest_revision_id: str
    latest_revision_number: int
    latest_revised_at: str
    content_hash: str
    profile_id: str
    profile_version: str


class ConfigurationList(ApiModel):
    items: list[ConfigurationSummary]


class CompatibilityReport(ApiModel):
    configuration_id: str
    revision_id: str
    revision_number: int
    content_hash: str
    profile_id: str
    profile_version: str
    compatible: bool
    headers: list[str]
    original_headers: list[str]
    missing_columns: list[str]
    unexpected_columns: list[str]
    errors: list[str]


class ConfigurationAuditEvent(ApiModel):
    id: int
    occurred_at: str
    event_type: Literal["configuration_created", "configuration_revised"]
    configuration_id: str
    revision_id: str
    summary: str
    previous_values: dict[str, AuditValue] | None = None
    new_values: dict[str, AuditValue] | None = None


class ConfigurationAuditList(ApiModel):
    items: list[ConfigurationAuditEvent]


class MappingReview(ApiModel):
    """Suggestions and a validation of the submitted mapping. Suggestions are not applied."""

    profile_id: str
    profile_version: str
    headers: list[str]
    original_headers: list[str]
    record_count: int
    destination_fields: list[MappingDestinationField]
    date_formats: list[str]
    suggestions: list[MappingSuggestionModel]
    code_values: list[MappingCodeInventory]
    validation: MappingValidationModel


class CorrectionItem(ApiModel):
    """One stored cell change. A review note is not a correction."""

    record_number: int
    source_line: int
    field_name: str
    original_value: str
    corrected_value: str
    reason: str


class CorrectionWrite(ApiModel):
    record_number: int = Field(ge=1)
    field_name: str = Field(min_length=1, max_length=2000)
    original_value: str
    corrected_value: str
    reason: str = Field(min_length=1, max_length=500)


class CorrectionDraftWrite(ApiModel):
    expected_generation: int = Field(ge=0)
    items: list[CorrectionWrite] = Field(default_factory=list)


class RevisedRunLink(ApiModel):
    generation: int
    revised_run_id: str
    revised_input_id: str
    content_hash: str


class CorrectionDraftResponse(ApiModel):
    run_id: str
    source_available: bool
    generation: int
    items: list[CorrectionItem]
    applied_run_id: str | None = None
    revised_runs: list[RevisedRunLink]


class RevisedRunCreate(ApiModel):
    generation: int = Field(ge=1)


class RevisedMigration(ApiModel):
    """A new run built from a reviewed correction version.

    `migration_started` means the existing migrate path ran. It does not mean
    every source record was imported, and it does not mean verification passed.
    """

    run: Run
    source_run_id: str
    generation: int
    revised_input_id: str
    migration_started: bool
    corrections: list[CorrectionItem]


class SourceCell(ApiModel):
    name: str
    value: str
    destination_field: str | None = None


class CorrectionMatch(ApiModel):
    record_number: int
    source_line: int
    suggested_field: str | None = None
    suggested_value: str | None = None
    fields: list[SourceCell]


class CorrectionContext(ApiModel):
    """Where an issue sits in the stored source, when a correction is possible."""

    source_available: bool
    message: str
    matches: list[CorrectionMatch]


class ExternalSuggestion(ApiModel):
    destination_field: str
    source_column: str
    reason: str


class ExternalReview(ApiModel):
    """A mapping check. Suggestions are not applied and nothing is stored."""

    accepted: bool
    errors: list[str]
    suggestions: list[ExternalSuggestion]
    headers: list[str]
    original_headers: list[str]
    record_count: int
    byte_size: int
    content_hash: str
    mapping_hash: str | None = None
    representation: ExternalRepresentation | None = None
    date_formats: list[str]
    profile_id: str
    profile_version: str
    key_field: str

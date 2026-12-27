"""HTTP contract. Handlers validate requests and call operations."""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from app import fixtures, operations
from app.discovery import MAX_DISCOVERY_COLUMNS
from app.fixtures import ENGINE_VERSION, MAX_FILE_SIZE_MB, MAX_ROWS
from app.configurations import ConfigurationRejected
from app.ingestion import IngestionRejected
from app.corrections import CorrectionRejected
from app.external_target import ExternalMappingRejected
from app.mapping import MappingRejected
from app.models import (
    AuditEventList,
    CompatibilityReport,
    ConfigurationAuditList,
    ConfigurationDetail,
    ConfigurationDuplicate,
    ConfigurationList,
    ConfigurationWrite,
    CorrectionContext,
    CorrectionDraftResponse,
    CorrectionDraftWrite,
    IssueList,
    IssuePhase,
    IssueResolutionUpdate,
    ExternalReview,
    MappingReview,
    MigrationIssue,
    ProfileList,
    ResolutionStatus,
    RevisedMigration,
    RevisedRunCreate,
    Run,
    RunList,
    ServiceMeta,
    Severity,
    SourceDiscoveryReport,
    TargetProfile,
)
from app.operations import ConflictError

router = APIRouter(prefix="/api")


def _not_found(kind: str, identifier: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{kind} '{identifier}' was not found.")


def _conflict(message: str) -> HTTPException:
    return HTTPException(status_code=409, detail=message)


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(status_code=422, detail=message)


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/meta", response_model=ServiceMeta)
def get_meta() -> ServiceMeta:
    return ServiceMeta(
        engine_version=ENGINE_VERSION,
        max_file_size_mb=MAX_FILE_SIZE_MB,
        max_rows=MAX_ROWS,
        max_discovery_columns=MAX_DISCOVERY_COLUMNS,
    )


@router.get("/profiles", response_model=ProfileList)
def list_profiles() -> ProfileList:
    items = operations.list_profiles()
    return ProfileList(items=items)


@router.get("/profiles/{profile_id}", response_model=TargetProfile)
def get_profile(profile_id: str) -> TargetProfile:
    profile = operations.get_profile(profile_id)
    if profile is None:
        raise _not_found("Profile", profile_id)
    return profile


@router.get("/runs", response_model=RunList)
def list_runs(
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RunList:
    items = operations.list_runs()
    page = items[offset : offset + limit]
    return RunList(items=page, total=len(items), limit=limit, offset=offset)


@router.post("/source-discovery", response_model=SourceDiscoveryReport)
async def discover_source(
    source: Annotated[UploadFile, File()],
) -> SourceDiscoveryReport:
    """Preview a CSV. Does not create a run or load the destination."""
    filename = source.filename or ""
    if not filename.lower().endswith(".csv"):
        raise _unprocessable("The source file must be a CSV.")
    contents = await source.read(fixtures.MAX_FILE_SIZE_BYTES + 1)
    try:
        return await run_in_threadpool(operations.discover_source, contents)
    except IngestionRejected as error:
        raise _unprocessable(error.message) from None


@router.post("/mapping-review", response_model=MappingReview)
async def review_mapping(
    profile_id: Annotated[str, Form()],
    source: Annotated[UploadFile, File()],
    column_mapping: Annotated[str | None, Form()] = None,
) -> MappingReview:
    """Validate a mapping and return suggestions. Does not create a run."""
    if operations.get_profile(profile_id) is None:
        raise _unprocessable(f"Unknown target profile '{profile_id}'.")
    filename = source.filename or ""
    if not filename.lower().endswith(".csv"):
        raise _unprocessable("The source file must be a CSV.")
    contents = await source.read(fixtures.MAX_FILE_SIZE_BYTES + 1)
    try:
        return await run_in_threadpool(
            operations.review_mapping, profile_id, contents, column_mapping
        )
    except IngestionRejected as error:
        raise _unprocessable(error.message) from None
    except MappingRejected as error:
        raise _unprocessable(error.message) from None


@router.get("/configurations", response_model=ConfigurationList)
def list_configurations() -> ConfigurationList:
    return operations.list_configurations()


@router.post("/configurations", response_model=ConfigurationDetail, status_code=201)
def create_configuration(body: ConfigurationWrite) -> ConfigurationDetail:
    try:
        return operations.create_configuration(body)
    except ConfigurationRejected as error:
        raise _unprocessable(error.message) from None


@router.get("/configurations/{configuration_id}", response_model=ConfigurationDetail)
def get_configuration(configuration_id: str) -> ConfigurationDetail:
    found = operations.get_configuration(configuration_id)
    if found is None:
        raise _not_found("Configuration", configuration_id)
    return found


@router.post(
    "/configurations/{configuration_id}/revisions",
    response_model=ConfigurationDetail,
    status_code=201,
)
def revise_configuration(
    configuration_id: str, body: ConfigurationWrite
) -> ConfigurationDetail:
    try:
        return operations.revise_configuration(configuration_id, body)
    except KeyError:
        raise _not_found("Configuration", configuration_id) from None
    except ConfigurationRejected as error:
        raise _unprocessable(error.message) from None
    except ConflictError as error:
        raise _conflict(error.message) from None


@router.post(
    "/configurations/{configuration_id}/duplicate",
    response_model=ConfigurationDetail,
    status_code=201,
)
def duplicate_configuration(
    configuration_id: str, body: ConfigurationDuplicate
) -> ConfigurationDetail:
    try:
        return operations.duplicate_configuration(configuration_id, body)
    except KeyError:
        raise _not_found("Configuration", configuration_id) from None
    except ConfigurationRejected as error:
        raise _unprocessable(error.message) from None


@router.get(
    "/configurations/{configuration_id}/audit",
    response_model=ConfigurationAuditList,
)
def list_configuration_audit(configuration_id: str) -> ConfigurationAuditList:
    found = operations.get_configuration_audit(configuration_id)
    if found is None:
        raise _not_found("Configuration", configuration_id)
    return found


@router.post(
    "/configurations/{configuration_id}/compatibility",
    response_model=CompatibilityReport,
)
async def check_configuration_compatibility(
    configuration_id: str,
    source: Annotated[UploadFile, File()],
    revision_id: Annotated[str | None, Form()] = None,
    profile_id: Annotated[str | None, Form()] = None,
) -> CompatibilityReport:
    filename = source.filename or ""
    if not filename.lower().endswith(".csv"):
        raise _unprocessable("The source file must be a CSV.")
    contents = await source.read(fixtures.MAX_FILE_SIZE_BYTES + 1)
    try:
        return await run_in_threadpool(
            operations.check_configuration_compatibility,
            configuration_id,
            contents,
            revision_id=(revision_id or "").strip() or None,
            profile_id=(profile_id or "").strip() or None,
        )
    except KeyError:
        raise _not_found("Configuration", configuration_id) from None
    except IngestionRejected as error:
        raise _unprocessable(error.message) from None
    except ConfigurationRejected as error:
        raise _unprocessable(error.message) from None


@router.post("/runs", response_model=Run, status_code=201)
async def create_run(
    name: Annotated[str, Form()],
    profile_id: Annotated[str, Form()],
    source: Annotated[UploadFile, File()],
    column_mapping: Annotated[str | None, Form()] = None,
    configuration_revision_id: Annotated[str | None, Form()] = None,
    configuration_confirmed: Annotated[str | None, Form()] = None,
) -> Run:
    trimmed = name.strip()
    if not trimmed:
        raise _unprocessable("A run name is required.")
    if operations.get_profile(profile_id) is None:
        raise _unprocessable(f"Unknown target profile '{profile_id}'.")

    filename = source.filename or ""
    if not filename.lower().endswith(".csv"):
        raise _unprocessable("The source file must be a CSV.")

    # Stop one byte past the cap so a larger upload is not buffered in full.
    # Ingestion is what accepts or rejects that size.
    contents = await source.read(fixtures.MAX_FILE_SIZE_BYTES + 1)
    # Row count and CSV shape are also enforced by ingestion. The database
    # write is synchronous, so it runs off the event loop.
    try:
        return await run_in_threadpool(
            operations.create_run,
            trimmed,
            profile_id,
            filename,
            contents,
            column_mapping,
            (configuration_revision_id or "").strip() or None,
            configuration_confirmed == "true",
        )
    except IngestionRejected as error:
        raise _unprocessable(error.message) from None
    except MappingRejected as error:
        raise _unprocessable(error.message) from None
    except ConfigurationRejected as error:
        raise _unprocessable(error.message) from None
    except KeyError:
        raise _not_found(
            "Configuration revision", (configuration_revision_id or "").strip()
        ) from None


@router.get("/runs/{run_id}", response_model=Run)
def get_run(run_id: str) -> Run:
    run = operations.get_run(run_id)
    if run is None:
        raise _not_found("Run", run_id)
    return run


@router.get("/runs/{run_id}/corrections", response_model=CorrectionDraftResponse)
def get_corrections(run_id: str) -> CorrectionDraftResponse:
    try:
        return operations.get_correction_draft(run_id)
    except KeyError:
        raise _not_found("Run", run_id) from None


@router.put("/runs/{run_id}/corrections", response_model=CorrectionDraftResponse)
def save_corrections(run_id: str, body: CorrectionDraftWrite) -> CorrectionDraftResponse:
    """Save a correction draft. This does not change source records or create a run."""
    try:
        return operations.save_correction_draft(run_id, body)
    except KeyError:
        raise _not_found("Run", run_id) from None
    except ConflictError as error:
        raise _conflict(error.message) from None
    except CorrectionRejected as error:
        raise _unprocessable(error.message) from None


@router.post(
    "/runs/{run_id}/revised-runs",
    response_model=RevisedMigration,
    status_code=201,
)
def create_revised_run(run_id: str, body: RevisedRunCreate) -> RevisedMigration:
    """Create a new migration from a reviewed correction version."""
    try:
        return operations.create_revised_run(run_id, body.generation)
    except KeyError:
        raise _not_found("Run", run_id) from None
    except ConflictError as error:
        raise _conflict(error.message) from None
    except CorrectionRejected as error:
        raise _unprocessable(error.message) from None


@router.get("/runs/{run_id}/correction-context", response_model=CorrectionContext)
def get_correction_context(
    run_id: str,
    issue_id: Annotated[str, Query(min_length=1)],
) -> CorrectionContext:
    try:
        return operations.correction_context(run_id, issue_id)
    except KeyError as error:
        missing = str(error.args[0]) if error.args else issue_id
        kind = "Run" if missing == run_id else "Issue"
        raise _not_found(kind, missing) from None


@router.post("/runs/{run_id}/migrate", response_model=Run)
def migrate_run(run_id: str) -> Run:
    try:
        return operations.migrate(run_id)
    except KeyError:
        raise _not_found("Run", run_id) from None
    except ConflictError as error:
        raise _conflict(error.message) from None


@router.post("/runs/{run_id}/verify", response_model=Run)
def verify_run(run_id: str) -> Run:
    try:
        return operations.verify(run_id)
    except KeyError:
        raise _not_found("Run", run_id) from None
    except ConflictError as error:
        raise _conflict(error.message) from None


@router.post(
    "/runs/{run_id}/external-comparison/preview",
    response_model=SourceDiscoveryReport,
)
async def preview_external_comparison(
    run_id: str,
    source: Annotated[UploadFile, File()],
) -> SourceDiscoveryReport:
    """Preview an exported target CSV. Does not compare or store a result."""
    contents = await _export_file(source)
    try:
        return await run_in_threadpool(
            operations.preview_external_target, run_id, contents
        )
    except KeyError:
        raise _not_found("Run", run_id) from None
    except ConflictError as error:
        raise _conflict(error.message) from None
    except IngestionRejected as error:
        raise _unprocessable(error.message) from None


@router.post(
    "/runs/{run_id}/external-comparison/review",
    response_model=ExternalReview,
)
async def review_external_comparison(
    run_id: str,
    source: Annotated[UploadFile, File()],
    export_mapping: Annotated[str, Form()],
) -> ExternalReview:
    """Check an explicit export mapping. Suggestions are not applied."""
    contents = await _export_file(source)
    try:
        return await run_in_threadpool(
            operations.review_external_target, run_id, contents, export_mapping
        )
    except KeyError:
        raise _not_found("Run", run_id) from None
    except ConflictError as error:
        raise _conflict(error.message) from None
    except IngestionRejected as error:
        raise _unprocessable(error.message) from None


@router.post("/runs/{run_id}/external-comparison", response_model=Run)
async def compare_external_target(
    run_id: str,
    source: Annotated[UploadFile, File()],
    export_mapping: Annotated[str, Form()],
) -> Run:
    """Compare an exported target CSV with the stored expectation snapshot."""
    filename = source.filename or "export.csv"
    contents = await _export_file(source)
    try:
        return await run_in_threadpool(
            operations.compare_external_target,
            run_id,
            filename,
            contents,
            export_mapping,
        )
    except KeyError:
        raise _not_found("Run", run_id) from None
    except ConflictError as error:
        raise _conflict(error.message) from None
    except IngestionRejected as error:
        raise _unprocessable(error.message) from None
    except ExternalMappingRejected as error:
        raise _unprocessable(error.message) from None


async def _export_file(source: UploadFile) -> bytes:
    filename = source.filename or ""
    if not filename.lower().endswith(".csv"):
        raise _unprocessable("The export file must be a CSV.")
    return await source.read(fixtures.MAX_FILE_SIZE_BYTES + 1)


@router.get("/runs/{run_id}/audit", response_model=AuditEventList)
def list_run_audit(run_id: str) -> AuditEventList:
    if operations.get_run(run_id) is None:
        raise _not_found("Run", run_id)
    return AuditEventList(items=operations.list_audit_events(run_id))


@router.get("/runs/{run_id}/export")
def export_run_issues(
    run_id: str,
    phase: Annotated[IssuePhase | None, Query()] = None,
    severity: Annotated[Severity | None, Query()] = None,
    resolution: Annotated[ResolutionStatus | None, Query()] = None,
    search: Annotated[str, Query()] = "",
) -> Response:
    """Download every stored issue that matches the filters. Not one page."""
    try:
        body = operations.export_issues(
            run_id,
            phase=phase,
            severity=severity,
            resolution=resolution,
            search=search,
        )
    except KeyError:
        raise _not_found("Run", run_id) from None
    filename = f"{run_id}-issues.csv"
    return Response(
        content=body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/runs/{run_id}/issues", response_model=IssueList)
def list_run_issues(
    run_id: str,
    phase: Annotated[IssuePhase | None, Query()] = None,
    severity: Annotated[Severity | None, Query()] = None,
    resolution: Annotated[ResolutionStatus | None, Query()] = None,
    search: Annotated[str, Query()] = "",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> IssueList:
    if operations.get_run(run_id) is None:
        raise _not_found("Run", run_id)
    items = operations.list_issues(
        run_id,
        phase=phase,
        severity=severity,
        resolution=resolution,
        search=search,
    )
    page = items[offset : offset + limit]
    return IssueList(items=page, total=len(items), limit=limit, offset=offset)


@router.get("/issues/{issue_id}", response_model=MigrationIssue)
def get_issue(issue_id: str) -> MigrationIssue:
    issue = operations.get_issue(issue_id)
    if issue is None:
        raise _not_found("Issue", issue_id)
    return issue


@router.patch("/issues/{issue_id}", response_model=MigrationIssue)
def update_issue(issue_id: str, body: IssueResolutionUpdate) -> MigrationIssue:
    try:
        return operations.update_issue(
            issue_id,
            resolution=body.resolution,
            note=body.note,
        )
    except KeyError:
        raise _not_found("Issue", issue_id) from None

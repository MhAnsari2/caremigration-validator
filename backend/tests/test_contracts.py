import ast
import inspect
from pathlib import Path

from fastapi.testclient import TestClient

from app.fixtures import ISSUES, RUNS
from app.models import IssuePhase, LoadingIssue, RunStatus, VerificationStatus


EXPECTED_PATHS = {
    "/api/health",
    "/api/meta",
    "/api/profiles",
    "/api/profiles/{profile_id}",
    "/api/source-discovery",
    "/api/mapping-review",
    "/api/runs",
    "/api/runs/{run_id}",
    "/api/runs/{run_id}/migrate",
    "/api/runs/{run_id}/corrections",
    "/api/runs/{run_id}/revised-runs",
    "/api/runs/{run_id}/correction-context",
    "/api/runs/{run_id}/verify",
    "/api/runs/{run_id}/issues",
    "/api/runs/{run_id}/audit",
    "/api/runs/{run_id}/export",
    "/api/issues/{issue_id}",
}


def test_openapi_lists_the_contract_paths(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    assert EXPECTED_PATHS <= set(spec["paths"])


def test_transformation_modules_stay_free_of_the_database() -> None:
    app_dir = Path(__file__).resolve().parents[1] / "app"
    present = {path.name for path in app_dir.glob("*.py")}
    assert {"transform.py", "target_format.py", "transformation.py", "expectation.py"} <= present
    assert {"loader.py", "destination.py"} <= present
    assert {"comparison.py", "target_reader.py"} <= present
    assert present.isdisjoint({"verify.py", "verification.py"})

    def imported(filename: str) -> set[str]:
        tree = ast.parse((app_dir / filename).read_text(encoding="utf-8"))
        modules: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
        return modules

    for filename in (
        "transform.py",
        "target_format.py",
        "transformation.py",
        "expectation.py",
        "corrections.py",
    ):
        modules = imported(filename)
        joined = " ".join(modules)
        assert "fastapi" not in joined
        assert "psycopg" not in joined
        assert "app.repository" not in modules
        assert "app.db" not in modules
        assert "app.api" not in modules
    assert "app.transform" not in imported("target_format.py")
    assert "app.target_format" not in imported("transform.py")
    assert "app.transform" not in imported("expectation.py")
    assert "app.transformation" not in imported("expectation.py")
    repository = imported("repository.py")
    assert "app.transform" not in repository
    assert "app.transformation" not in repository
    assert "app.target_format" not in repository
    assert "app.loader" not in repository
    assert "app.destination" not in repository

    loader = imported("loader.py")
    destination = imported("destination.py")
    for modules in (loader, destination):
        joined = " ".join(modules)
        assert "fastapi" not in joined
        assert "app.repository" not in modules
        assert "app.db" not in modules
        assert "app.api" not in modules
        assert "app.operations" not in modules
        assert "app.transform" not in modules
        assert "app.transformation" not in modules
        assert "app.target_format" not in modules
        assert "app.expectation" not in modules
    assert "app.destination" in loader
    assert "psycopg" in " ".join(destination)
    assert "app.loader" not in destination

    comparison = imported("comparison.py")
    reader = imported("target_reader.py")
    forbidden = {
        "app.transform",
        "app.transformation",
        "app.target_format",
        "app.loader",
        "app.destination",
        "app.ingestion",
        "app.mapping",
        "app.operations",
        "app.repository",
        "app.api",
    }
    assert comparison.isdisjoint(forbidden)
    assert "fastapi" not in " ".join(comparison)
    assert "psycopg" not in " ".join(comparison)
    assert "csv" not in comparison
    assert reader.isdisjoint(forbidden)
    assert "fastapi" not in " ".join(reader)
    assert "app.comparison" not in reader
    assert "csv" not in reader
    reader_source = (app_dir / "target_reader.py").read_text(encoding="utf-8")
    catalog_source = (app_dir / "destination_contracts.py").read_text(encoding="utf-8")
    assert "read_only" in reader_source
    assert "get_pool" in reader_source
    assert "WHERE migration_run_id = %s" in catalog_source
    assert "INSERT" not in reader_source.upper()
    assert "UPDATE" not in reader_source.upper()
    assert "DELETE" not in reader_source.upper()
    assert catalog_source.upper().count("INSERT INTO TARGET.") == 2
    assert "UPDATE " not in catalog_source.upper()
    assert "DELETE " not in catalog_source.upper()


def test_ingested_verification_does_not_call_transformation_or_loading() -> None:
    from app.operations import _verify_ingested

    ingested = ast.parse(inspect.getsource(_verify_ingested))
    names: set[str] = set()
    for node in ast.walk(ingested):
        if isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Name):
            names.add(node.id)
    assert names.isdisjoint(
        {
            "evaluate_transformation",
            "load_records",
            "ingest_csv",
            "insert_patient",
            "loaded",
            "blocked_at_load",
        }
    )


def test_ingestion_profile_and_storage_stay_separate() -> None:
    app_dir = Path(__file__).resolve().parents[1] / "app"

    def imported(filename: str) -> set[str]:
        tree = ast.parse((app_dir / filename).read_text(encoding="utf-8"))
        modules: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
        return modules

    ingestion = imported("ingestion.py")
    profiles = imported("profiles.py")
    repository = imported("repository.py")
    for modules in (ingestion, profiles):
        joined = " ".join(modules)
        assert "fastapi" not in joined
        assert "psycopg" not in joined
        assert "app.repository" not in modules
        assert "app.operations" not in modules
        assert "app.api" not in modules
        assert "app.db" not in modules
    assert "app.profiles" not in ingestion
    assert "app.ingestion" not in profiles
    assert "app.readiness" in profiles
    discovery = imported("discovery.py")
    assert "app.ingestion" in discovery
    assert discovery.isdisjoint(
        {
            "app.profiles",
            "app.readiness",
            "app.transform",
            "app.transformation",
            "app.target_format",
            "app.loader",
            "app.destination",
            "app.repository",
            "app.operations",
            "app.api",
            "app.db",
            "fastapi",
            "psycopg",
        }
    )
    discover_source = inspect.getsource(
        __import__("app.operations", fromlist=["discover_source"]).discover_source
    )
    assert "discover_csv" in discover_source
    assert "evaluate_readiness" not in discover_source
    assert "ingest_csv" not in discover_source
    assert "load_records" not in discover_source
    assert "repository" not in discover_source
    assert "app.ingestion" not in repository
    assert "app.readiness" not in repository
    assert "csv" not in repository

    readiness = imported("readiness.py")
    readiness_source = (app_dir / "readiness.py").read_text(encoding="utf-8")
    joined = " ".join(readiness)
    assert "fastapi" not in joined
    assert "psycopg" not in joined
    assert "app.repository" not in readiness
    assert "app.db" not in readiness
    assert "app.api" not in readiness
    assert "app.operations" not in readiness
    assert "app.profiles" not in readiness
    assert "app.ingestion" not in readiness
    assert "target_contract" not in readiness_source
    assert "target_fields" not in readiness_source


def test_audit_and_export_stay_separate_from_http_and_the_database() -> None:
    app_dir = Path(__file__).resolve().parents[1] / "app"

    def imported(filename: str) -> set[str]:
        tree = ast.parse((app_dir / filename).read_text(encoding="utf-8"))
        modules: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
        return modules

    for filename in ("audit.py", "export_format.py"):
        modules = imported(filename)
        joined = " ".join(modules)
        assert "fastapi" not in joined
        assert "psycopg" not in joined
        assert "app.repository" not in modules
        assert "app.db" not in modules
        assert "app.api" not in modules
        assert "app.operations" not in modules
        assert "app.comparison" not in modules
        assert "app.transform" not in modules
    export_source = inspect.getsource(
        __import__("app.operations", fromlist=["export_issues"]).export_issues
    )
    assert "compare_records" not in export_source
    assert "evaluate_transformation" not in export_source
    assert "load_records" not in export_source
    assert "render_issues_csv" in export_source


def test_fixture_runs_cover_required_statuses() -> None:
    statuses = {run.status for run in RUNS}
    assert RunStatus.READY_TO_MIGRATE in statuses
    assert RunStatus.READINESS_BLOCKED in statuses
    assert RunStatus.MIGRATED in statuses
    assert RunStatus.FAILED in statuses
    assert RunStatus.CREATED not in statuses

    verification = {run.verification_status for run in RUNS}
    assert VerificationStatus.NOT_RUN in verification
    assert VerificationStatus.PASSED in verification
    assert VerificationStatus.ISSUES_FOUND in verification
    assert VerificationStatus.VERIFICATION_FAILED in verification


def test_loading_is_a_first_class_issue_phase() -> None:
    loading = [issue for issue in ISSUES if issue.phase == IssuePhase.LOADING]
    assert loading
    assert all(isinstance(issue, LoadingIssue) for issue in loading)
    assert all(issue.database_constraint for issue in loading)


def test_matching_records_are_not_issue_rows() -> None:
    run = next(item for item in RUNS if item.id == "run-1043")
    assert run.verification is not None
    verification_issues = [
        issue for issue in ISSUES if issue.run_id == run.id and issue.phase == "verification"
    ]
    assert run.verification.matching == 412
    assert len(verification_issues) == (
        run.verification.missing + run.verification.unexpected + run.verification.changed
    )

from app.fixtures import ISSUES, RUNS
from app.models import IssuePhase, RunStatus


def test_migrated_fixtures_satisfy_the_count_invariant() -> None:
    migrated = [run for run in RUNS if run.status is RunStatus.MIGRATED]
    assert migrated
    for run in migrated:
        assert run.metrics.records_read == run.metrics.total_accounted


def test_blocked_at_load_issues_match_the_blocked_count() -> None:
    for run in RUNS:
        loading = [
            issue
            for issue in ISSUES
            if issue.run_id == run.id and issue.phase == IssuePhase.LOADING
        ]
        assert run.metrics.blocked_at_load == len(loading)
        if loading:
            assert run.status is RunStatus.MIGRATED
            assert run.metrics.blocked_at_load > 0


def test_readiness_blocked_run_has_a_reviewable_issue_per_rejection() -> None:
    run = next(item for item in RUNS if item.status is RunStatus.READINESS_BLOCKED)
    readiness = [
        issue
        for issue in ISSUES
        if issue.run_id == run.id and issue.phase == IssuePhase.READINESS
    ]
    assert len(readiness) == run.metrics.readiness_rejected == run.metrics.records_read

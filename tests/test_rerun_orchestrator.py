"""Tests for the idempotent batch rerun orchestrator."""
import pytest
from market_risk_sre.automation.rerun_orchestrator import (
    RerunOrchestrator, RerunRequest, RerunStatus, Environment
)


@pytest.fixture
def orch():
    return RerunOrchestrator()


def make_request(job="eod_pnl_calculation", env=Environment.UAT, dry_run=False):
    return RerunRequest(
        job_name=job,
        environment=env,
        reason="failed overnight — reprocessing required",
        requested_by="sre_team",
        dry_run=dry_run,
        correlation_id=f"test-{job}-001",
    )


def test_successful_rerun_all_deps_satisfied(orch):
    req = make_request()
    result = orch.orchestrate(req, available_dependencies={"market_data_feed", "position_snapshot", "risk_factor_load"})
    assert result.status == RerunStatus.COMPLETED
    assert result.passed_dependencies()


def test_blocked_when_dependencies_missing(orch):
    req = make_request()
    result = orch.orchestrate(req, available_dependencies=set())
    assert result.status == RerunStatus.BLOCKED
    assert not result.passed_dependencies()
    assert result.error is not None


def test_partial_deps_blocks_rerun(orch):
    req = make_request()
    result = orch.orchestrate(req, available_dependencies={"market_data_feed"})
    assert result.status == RerunStatus.BLOCKED


def test_dry_run_completes_without_executing(orch):
    req = make_request(dry_run=True)
    result = orch.orchestrate(req, available_dependencies={"market_data_feed", "position_snapshot", "risk_factor_load"})
    assert result.status == RerunStatus.COMPLETED
    assert any("[DRY-RUN]" in e for e in result.execution_log)


def test_idempotent_second_call_skipped(orch):
    deps = {"market_data_feed", "position_snapshot", "risk_factor_load"}
    req = make_request()
    orch.orchestrate(req, available_dependencies=deps)
    result2 = orch.orchestrate(req, available_dependencies=deps)
    assert result2.status == RerunStatus.SKIPPED_IDEMPOTENT


def test_prod_rerun_requires_approval_flag(orch):
    req = make_request(env=Environment.PROD)
    result = orch.orchestrate(req, available_dependencies={"market_data_feed", "position_snapshot", "risk_factor_load"})
    assert result.approval_required is True


def test_toil_seconds_saved_populated(orch):
    req = make_request()
    result = orch.orchestrate(req, available_dependencies={"market_data_feed", "position_snapshot", "risk_factor_load"})
    assert result.toil_seconds_saved > 0


def test_summary_contains_job_name(orch):
    req = make_request()
    result = orch.orchestrate(req, available_dependencies={"market_data_feed", "position_snapshot", "risk_factor_load"})
    summary = result.summary()
    assert "eod_pnl_calculation" in summary


def test_unknown_job_has_no_dep_checks(orch):
    req = RerunRequest(
        job_name="unknown_job_xyz",
        environment=Environment.DEV,
        reason="test",
        requested_by="test",
        correlation_id="test-unknown-001",
    )
    result = orch.orchestrate(req, available_dependencies=set())
    # No deps defined = no dep checks = passes
    assert result.status == RerunStatus.COMPLETED
    assert result.dependency_checks == []

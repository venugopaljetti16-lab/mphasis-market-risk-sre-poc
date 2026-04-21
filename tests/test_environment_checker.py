"""Tests for the automated environment checker."""
import pytest
from market_risk_sre.automation.environment_checker import (
    EnvironmentChecker, HealthStatus, EnvironmentReport
)


@pytest.fixture
def checker():
    return EnvironmentChecker(scope="market_risk")


def test_healthy_environment_all_defaults(checker):
    report = checker.run(verbose=False)
    assert report.overall_status == HealthStatus.HEALTHY
    assert report.healthy_count == len(report.checks)


def test_degraded_on_slow_database(checker):
    report = checker.run(db_latency_ms=200.0, verbose=False)
    assert report.overall_status in (HealthStatus.DEGRADED, HealthStatus.CRITICAL)
    db_check = next(c for c in report.checks if c.name == "database_connectivity")
    assert db_check.status != HealthStatus.HEALTHY


def test_critical_when_risk_engine_down(checker):
    report = checker.run(risk_engine_running=False, verbose=False)
    assert report.overall_status == HealthStatus.CRITICAL
    engine_check = next(c for c in report.checks if c.name == "risk_engine_process")
    assert engine_check.status == HealthStatus.CRITICAL
    assert engine_check.remediation_hint is not None


def test_degraded_on_queue_backlog(checker):
    report = checker.run(queue_depth=500, verbose=False)
    queue_check = next(c for c in report.checks if c.name == "message_queue")
    assert queue_check.status == HealthStatus.DEGRADED


def test_critical_on_extreme_queue_depth(checker):
    report = checker.run(queue_depth=5000, verbose=False)
    queue_check = next(c for c in report.checks if c.name == "message_queue")
    assert queue_check.status == HealthStatus.CRITICAL


def test_toil_seconds_saved_is_positive(checker):
    report = checker.run(verbose=False)
    assert report.toil_seconds_saved > 0


def test_summary_contains_scope(checker):
    report = checker.run(verbose=False)
    summary = report.summary()
    assert "market_risk" in summary


def test_failed_checks_listed_in_summary(checker):
    report = checker.run(risk_engine_running=False, verbose=False)
    summary = report.summary()
    assert "risk_engine_process" in summary


def test_low_disk_space_triggers_degraded(checker):
    report = checker.run(free_disk_gb=5.0, verbose=False)
    disk_check = next(c for c in report.checks if c.name == "disk_space")
    assert disk_check.status == HealthStatus.DEGRADED
    assert disk_check.remediation_hint is not None


def test_multiple_failures_escalate_to_critical(checker):
    report = checker.run(risk_engine_running=False, queue_depth=5000, verbose=False)
    assert report.overall_status == HealthStatus.CRITICAL

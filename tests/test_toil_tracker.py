"""Tests for the SRE toil tracker and KPI dashboard."""
import pytest
import time
from market_risk_sre.observability.toil_tracker import (
    ToilTracker, ToilCategory, KPITrend, KPIDashboard
)


@pytest.fixture
def tracker():
    return ToilTracker(period_label="test_week")


def test_toil_hours_saved_computed_correctly(tracker):
    t = time.time()
    tracker.record_toil(ToilCategory.ENVIRONMENT_CHECK, 480, 0, t)    # 8 min → 0
    tracker.record_toil(ToilCategory.BATCH_RERUN, 720, 30, t + 1)     # 12 min → 30s
    kpis = tracker.compute_kpis()
    expected_saved = (480 + 720 - 30) / 3600
    assert abs(kpis.toil_hours_saved - expected_saved) < 0.01


def test_toil_reduction_pct_is_correct(tracker):
    t = time.time()
    tracker.record_toil(ToilCategory.ENVIRONMENT_CHECK, 100, 0, t)
    kpis = tracker.compute_kpis()
    assert kpis.toil_reduction_pct == 100.0


def test_mttr_p50_computed(tracker):
    base = time.time()
    for i, duration in enumerate([120, 180, 240, 300, 360]):
        tracker.record_incident(f"INC-{i}", "P2", base + i, base + i + duration)
    kpis = tracker.compute_kpis()
    assert kpis.mttr_p50_seconds == 240.0


def test_alert_noise_rate(tracker):
    t = time.time()
    for _ in range(3):
        tracker.record_alert("noise_alert", t, actionable=False)
    tracker.record_alert("real_alert", t, actionable=True)
    kpis = tracker.compute_kpis()
    assert kpis.alert_noise_pct == 75.0
    assert kpis.actionable_alert_rate == 25.0


def test_change_failure_rate(tracker):
    tracker.record_change(failed=False)
    tracker.record_change(failed=False)
    tracker.record_change(failed=True)
    tracker.record_change(failed=False)
    kpis = tracker.compute_kpis()
    assert kpis.change_failure_rate == 25.0


def test_automated_remediation_rate(tracker):
    base = time.time()
    tracker.record_incident("INC-1", "P2", base, base + 100, automated_remediation=True)
    tracker.record_incident("INC-2", "P2", base, base + 200, automated_remediation=True)
    tracker.record_incident("INC-3", "P1", base, base + 400, automated_remediation=False)
    kpis = tracker.compute_kpis()
    assert abs(kpis.automated_remediation_rate - (2/3 * 100)) < 0.1


def test_kpi_dashboard_summary_contains_toil(tracker):
    t = time.time()
    tracker.record_toil(ToilCategory.ENVIRONMENT_CHECK, 480, 0, t)
    kpis = tracker.compute_kpis()
    summary = kpis.summary()
    assert "Toil eliminated" in summary
    assert "test_week" in summary


def test_trend_improving_mttr(tracker):
    base = time.time()
    # MTTR improving: later incidents resolve faster
    durations = [600, 550, 500, 450, 400, 300, 250]
    for i, d in enumerate(durations):
        tracker.record_incident(f"INC-{i}", "P2", base + i, base + i + d)
    kpis = tracker.compute_kpis()
    assert kpis.mttr_trend == KPITrend.IMPROVING


def test_empty_tracker_returns_zero_values(tracker):
    kpis = tracker.compute_kpis()
    assert kpis.toil_hours_saved == 0.0
    assert kpis.total_incidents == 0
    assert kpis.change_failure_rate == 0.0


def test_total_incidents_count(tracker):
    base = time.time()
    for i in range(5):
        tracker.record_incident(f"INC-{i}", "P3", base, base + 60)
    kpis = tracker.compute_kpis()
    assert kpis.total_incidents == 5

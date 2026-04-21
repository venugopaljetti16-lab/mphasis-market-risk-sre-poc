"""
Operational toil tracker and KPI dashboard for Market Risk SRE.

Measures and reports the toil-reduction impact of automation:
- Toil hours eliminated per week
- MTTR trend (mean time to recovery)
- Alert volume reduction
- Change failure rate
- Rerun time reduction

Provides the measurable outcomes that differentiate true SRE work
from reactive firefighting.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
import statistics


class ToilCategory(Enum):
    ENVIRONMENT_CHECK = "environment_check"
    BATCH_RERUN = "batch_rerun"
    INCIDENT_RESPONSE = "incident_response"
    DEPENDENCY_VALIDATION = "dependency_validation"
    ACCESS_PROVISIONING = "access_provisioning"
    MANUAL_RESTART = "manual_restart"


class KPITrend(Enum):
    IMPROVING = "improving"
    STABLE = "stable"
    DEGRADING = "degrading"
    INSUFFICIENT_DATA = "insufficient_data"


@dataclass
class ToilEvent:
    category: ToilCategory
    manual_seconds: float          # time before automation
    automated_seconds: float       # time after automation (0 = fully eliminated)
    timestamp: float
    automated: bool = True

    @property
    def seconds_saved(self) -> float:
        return self.manual_seconds - self.automated_seconds

    @property
    def reduction_pct(self) -> float:
        if self.manual_seconds == 0:
            return 0.0
        return (self.seconds_saved / self.manual_seconds) * 100


@dataclass
class IncidentRecord:
    incident_id: str
    severity: str                  # P1, P2, P3, P4
    detected_at: float
    resolved_at: Optional[float]
    automated_remediation: bool = False

    @property
    def mttr_seconds(self) -> Optional[float]:
        if self.resolved_at is None:
            return None
        return self.resolved_at - self.detected_at


@dataclass
class AlertRecord:
    alert_name: str
    fired_at: float
    actionable: bool               # False = noise / alert storm
    auto_resolved: bool = False


@dataclass
class KPIDashboard:
    period_label: str
    toil_hours_saved: float
    toil_reduction_pct: float
    mttr_p50_seconds: Optional[float]
    mttr_p95_seconds: Optional[float]
    mttr_trend: KPITrend
    alert_noise_pct: float
    alert_noise_trend: KPITrend
    actionable_alert_rate: float
    change_failure_rate: float
    total_incidents: int
    automated_remediation_rate: float

    def summary(self) -> str:
        def fmt_mins(secs):
            if secs is None:
                return "N/A"
            return f"{secs/60:.1f}m"

        lines = [
            f"=== SRE KPI Dashboard — {self.period_label} ===",
            f"Toil eliminated:     {self.toil_hours_saved:.1f}h saved ({self.toil_reduction_pct:.0f}% reduction)",
            f"MTTR p50/p95:        {fmt_mins(self.mttr_p50_seconds)} / {fmt_mins(self.mttr_p95_seconds)} "
            f"[{self.mttr_trend.value}]",
            f"Alert noise:         {self.alert_noise_pct:.0f}% noise, "
            f"{self.actionable_alert_rate:.0f}% actionable [{self.alert_noise_trend.value}]",
            f"Change failure rate: {self.change_failure_rate:.1f}%",
            f"Auto-remediation:    {self.automated_remediation_rate:.0f}% of incidents",
            f"Total incidents:     {self.total_incidents}",
        ]
        return "\n".join(lines)


class ToilTracker:
    """
    Tracks toil events, incidents, and alerts to produce SRE KPI reports.
    Provides evidence of automation impact and MTTR improvements.
    """

    def __init__(self, period_label: str = "current_week"):
        self.period_label = period_label
        self._toil_events: list[ToilEvent] = []
        self._incidents: list[IncidentRecord] = []
        self._alerts: list[AlertRecord] = []
        self._changes_total: int = 0
        self._changes_failed: int = 0

    # ------------------------------------------------------------------
    # Event recording
    # ------------------------------------------------------------------

    def record_toil(self, category: ToilCategory, manual_seconds: float,
                    automated_seconds: float, timestamp: float) -> ToilEvent:
        event = ToilEvent(category, manual_seconds, automated_seconds, timestamp)
        self._toil_events.append(event)
        return event

    def record_incident(self, incident_id: str, severity: str,
                         detected_at: float, resolved_at: Optional[float] = None,
                         automated_remediation: bool = False) -> IncidentRecord:
        record = IncidentRecord(incident_id, severity, detected_at, resolved_at, automated_remediation)
        self._incidents.append(record)
        return record

    def record_alert(self, name: str, fired_at: float,
                     actionable: bool, auto_resolved: bool = False) -> AlertRecord:
        alert = AlertRecord(name, fired_at, actionable, auto_resolved)
        self._alerts.append(alert)
        return alert

    def record_change(self, failed: bool = False):
        self._changes_total += 1
        if failed:
            self._changes_failed += 1

    # ------------------------------------------------------------------
    # KPI computation
    # ------------------------------------------------------------------

    def compute_kpis(self) -> KPIDashboard:
        # Toil
        total_manual = sum(e.manual_seconds for e in self._toil_events)
        total_automated = sum(e.automated_seconds for e in self._toil_events)
        toil_saved_h = (total_manual - total_automated) / 3600
        toil_pct = ((total_manual - total_automated) / total_manual * 100) if total_manual > 0 else 0.0

        # MTTR
        mttrs = [i.mttr_seconds for i in self._incidents if i.mttr_seconds is not None]
        mttr_p50 = statistics.median(mttrs) if mttrs else None
        mttr_p95 = sorted(mttrs)[int(len(mttrs) * 0.95)] if len(mttrs) >= 5 else (max(mttrs) if mttrs else None)
        mttr_trend = self._trend(mttrs, lower_is_better=True)

        # Alerts
        total_alerts = len(self._alerts)
        noise_count = sum(1 for a in self._alerts if not a.actionable)
        noise_pct = (noise_count / total_alerts * 100) if total_alerts > 0 else 0.0
        actionable_rate = 100.0 - noise_pct
        noise_trend = self._trend(
            [1 if not a.actionable else 0 for a in self._alerts],
            lower_is_better=True
        )

        # Change failure rate
        cfr = (self._changes_failed / self._changes_total * 100) if self._changes_total > 0 else 0.0

        # Automated remediation
        auto_rem_rate = (
            sum(1 for i in self._incidents if i.automated_remediation) / len(self._incidents) * 100
            if self._incidents else 0.0
        )

        return KPIDashboard(
            period_label=self.period_label,
            toil_hours_saved=toil_saved_h,
            toil_reduction_pct=toil_pct,
            mttr_p50_seconds=mttr_p50,
            mttr_p95_seconds=mttr_p95,
            mttr_trend=mttr_trend,
            alert_noise_pct=noise_pct,
            alert_noise_trend=noise_trend,
            actionable_alert_rate=actionable_rate,
            change_failure_rate=cfr,
            total_incidents=len(self._incidents),
            automated_remediation_rate=auto_rem_rate,
        )

    @staticmethod
    def _trend(values: list[float], lower_is_better: bool = True) -> KPITrend:
        if len(values) < 3:
            return KPITrend.INSUFFICIENT_DATA
        first_half = values[: len(values) // 2]
        second_half = values[len(values) // 2:]
        avg_first = statistics.mean(first_half)
        avg_second = statistics.mean(second_half)
        delta = avg_second - avg_first
        threshold = avg_first * 0.05   # 5% change threshold
        if abs(delta) <= threshold:
            return KPITrend.STABLE
        improving = delta < 0 if lower_is_better else delta > 0
        return KPITrend.IMPROVING if improving else KPITrend.DEGRADING

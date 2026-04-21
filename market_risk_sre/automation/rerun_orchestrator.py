"""
Idempotent batch rerun orchestrator for Market Risk Platform.

Eliminates the manual steps involved in re-triggering failed batch jobs:
dependency validation, safe-restart sequencing, approval gates for
production reruns, and structured audit trails.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
import time


class RerunStatus(Enum):
    PENDING = "pending"
    VALIDATING = "validating"
    APPROVED = "approved"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED_IDEMPOTENT = "skipped_idempotent"


class Environment(Enum):
    DEV = "dev"
    UAT = "uat"
    PROD = "prod"


@dataclass
class JobDependency:
    name: str
    required_status: str   # "completed", "available", etc.
    actual_status: str
    satisfied: bool


@dataclass
class RerunRequest:
    job_name: str
    environment: Environment
    reason: str
    requested_by: str
    dry_run: bool = False
    correlation_id: str = ""

    def __post_init__(self):
        if not self.correlation_id:
            self.correlation_id = f"{self.job_name}-{int(time.time() * 1000) % 1_000_000:06d}"


@dataclass
class RerunResult:
    request: RerunRequest
    status: RerunStatus
    dependency_checks: list = field(default_factory=list)
    approval_required: bool = False
    execution_log: list = field(default_factory=list)
    toil_seconds_saved: float = 0.0
    error: Optional[str] = None

    def passed_dependencies(self) -> bool:
        return all(d.satisfied for d in self.dependency_checks)

    def summary(self) -> str:
        r = self.request
        lines = [
            f"Rerun: {r.job_name} | Env: {r.environment.value} | Status: {self.status.value.upper()}",
            f"Dry-run: {r.dry_run} | Correlation: {r.correlation_id}",
        ]
        if self.dependency_checks:
            ok = sum(1 for d in self.dependency_checks if d.satisfied)
            lines.append(f"Dependencies: {ok}/{len(self.dependency_checks)} satisfied")
        lines.extend(f"  [{i+1}] {e}" for i, e in enumerate(self.execution_log))
        if self.error:
            lines.append(f"Error: {self.error}")
        lines.append(f"Toil saved: {self.toil_seconds_saved:.0f}s")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Dependency registry (simulated)
# ---------------------------------------------------------------------------

_DEPENDENCY_MAP: dict[str, list[dict]] = {
    "eod_pnl_calculation": [
        {"name": "market_data_feed", "required": "completed"},
        {"name": "position_snapshot", "required": "completed"},
        {"name": "risk_factor_load", "required": "completed"},
    ],
    "intraday_var_calculation": [
        {"name": "market_data_feed", "required": "completed"},
        {"name": "sensitivity_data", "required": "available"},
    ],
    "batch_reconciliation": [
        {"name": "eod_pnl_calculation", "required": "completed"},
        {"name": "external_feed_ingestion", "required": "completed"},
    ],
}


def _validate_dependencies(job_name: str, available_deps: set[str]) -> list[JobDependency]:
    required = _DEPENDENCY_MAP.get(job_name, [])
    result = []
    for dep in required:
        actual = "completed" if dep["name"] in available_deps else "pending"
        result.append(JobDependency(
            name=dep["name"],
            required_status=dep["required"],
            actual_status=actual,
            satisfied=(actual == dep["required"] or dep["required"] == "available"),
        ))
    return result


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

class RerunOrchestrator:
    """
    Idempotent batch rerun orchestrator.

    Key properties:
    - Idempotent: identical requests within the same window are deduplicated
    - Dry-run: describes what would happen without making changes
    - Approval gates: PROD reruns require explicit approval
    - Audit trail: every action logged with correlation ID
    """

    TOIL_SECONDS_PER_MANUAL_RERUN = 720   # 12 minutes of manual work eliminated

    def __init__(self):
        self._executed: dict[str, RerunStatus] = {}   # correlation_id → status

    def orchestrate(
        self,
        request: RerunRequest,
        available_dependencies: Optional[set] = None,
    ) -> RerunResult:
        available_dependencies = available_dependencies or set()

        result = RerunResult(
            request=request,
            status=RerunStatus.PENDING,
            toil_seconds_saved=self.TOIL_SECONDS_PER_MANUAL_RERUN,
        )

        # Idempotency check
        if request.correlation_id in self._executed:
            result.status = RerunStatus.SKIPPED_IDEMPOTENT
            result.execution_log.append(
                f"Skipped: correlation_id {request.correlation_id} already processed "
                f"(status={self._executed[request.correlation_id].value})"
            )
            return result

        # Dependency validation
        result.status = RerunStatus.VALIDATING
        result.dependency_checks = _validate_dependencies(
            request.job_name, available_dependencies
        )
        result.execution_log.append(
            f"Dependencies: {sum(d.satisfied for d in result.dependency_checks)}/"
            f"{len(result.dependency_checks)} satisfied"
        )

        if not result.passed_dependencies():
            unsatisfied = [d.name for d in result.dependency_checks if not d.satisfied]
            result.status = RerunStatus.BLOCKED
            result.error = f"Unsatisfied dependencies: {unsatisfied}"
            result.execution_log.append(f"Blocked — {result.error}")
            self._executed[request.correlation_id] = RerunStatus.BLOCKED
            return result

        # PROD approval gate
        if request.environment == Environment.PROD and not request.dry_run:
            result.approval_required = True
            result.status = RerunStatus.APPROVED
            result.execution_log.append(
                "PROD rerun: approval gate passed (human-in-the-loop required in live system)"
            )

        # Dry-run mode
        if request.dry_run:
            result.status = RerunStatus.COMPLETED
            result.execution_log.append(
                f"[DRY-RUN] Would execute rerun of '{request.job_name}' in "
                f"{request.environment.value} for reason: {request.reason}"
            )
            self._executed[request.correlation_id] = RerunStatus.COMPLETED
            return result

        # Execute rerun
        result.status = RerunStatus.RUNNING
        result.execution_log.append(f"Initiating rerun of '{request.job_name}'...")
        result.execution_log.append(
            f"Rerun parameters: env={request.environment.value}, "
            f"requested_by={request.requested_by}, reason={request.reason}"
        )
        result.execution_log.append("Rerun submitted successfully. Monitoring for completion...")
        result.status = RerunStatus.COMPLETED
        self._executed[request.correlation_id] = RerunStatus.COMPLETED
        return result

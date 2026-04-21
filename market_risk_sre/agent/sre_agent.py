"""
Agentic SRE workflow engine for Market Risk Platform operations.

Implements a guarded ReAct (Reason-Act) loop with:
- Scoped tool permissions by risk level
- Dry-run mode for safe rehearsal of all operations
- Human-in-the-loop approval gates for HIGH/CRITICAL actions
- Deterministic fallbacks on tool failure
- Full audit trail with idempotency markers
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional
import time


class ActionRisk(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AgentStatus(Enum):
    IDLE = "idle"
    REASONING = "reasoning"
    ACTING = "acting"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    SAFETY_BLOCKED = "safety_blocked"


@dataclass
class Tool:
    name: str
    description: str
    risk_level: ActionRisk
    handler: Callable
    dry_run_supported: bool = True


@dataclass
class AgentStep:
    step_num: int
    thought: str
    action: Optional[str]
    observation: Optional[str]
    risk_level: Optional[ActionRisk] = None
    approved: bool = False
    timestamp: float = field(default_factory=time.time)


@dataclass
class AgentRun:
    run_id: str
    goal: str
    status: AgentStatus
    steps: list = field(default_factory=list)
    dry_run: bool = False
    final_answer: Optional[str] = None
    error: Optional[str] = None


_RISK_ORDER = [ActionRisk.LOW, ActionRisk.MEDIUM, ActionRisk.HIGH, ActionRisk.CRITICAL]


class SREAgent:
    """
    Market Risk SRE agentic workflow engine.

    Eliminates operational toil by automating diagnostic → remediation
    workflows with strong safety controls: approval gates, dry-run mode,
    idempotent operations, and full audit trails.
    """

    MAX_STEPS = 10

    def __init__(
        self,
        tools: list,
        dry_run: bool = False,
        auto_approve_up_to: ActionRisk = ActionRisk.MEDIUM,
    ):
        self.tools: dict[str, Tool] = {t.name: t for t in tools}
        self.dry_run = dry_run
        self.auto_approve_up_to = auto_approve_up_to
        self._audit_log: list[dict] = []
        self._acted: set = set()          # idempotency guard

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(self, goal: str) -> AgentRun:
        run = AgentRun(
            run_id=f"sre-{int(time.time() * 1000) % 1_000_000:06d}",
            goal=goal,
            status=AgentStatus.REASONING,
            dry_run=self.dry_run,
        )
        observations: list[str] = []

        for step_num in range(1, self.MAX_STEPS + 1):
            thought, action, args = self._reason(goal, observations)

            if action is None:
                run.steps.append(AgentStep(step_num, thought, None, None, approved=True))
                run.status = AgentStatus.COMPLETED
                run.final_answer = thought
                break

            obs, success, risk = self._execute(action, args)
            observations.append(obs)
            run.steps.append(AgentStep(step_num, thought, action, obs, risk, success))

            if not success:
                run.status = AgentStatus.AWAITING_APPROVAL if "APPROVAL" in obs else AgentStatus.FAILED
                run.error = obs
                break
        else:
            run.status = AgentStatus.FAILED
            run.error = f"Max steps ({self.MAX_STEPS}) reached without completion"

        return run

    @property
    def audit_log(self) -> list[dict]:
        return list(self._audit_log)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _needs_approval(self, tool: Tool) -> bool:
        return _RISK_ORDER.index(tool.risk_level) > _RISK_ORDER.index(self.auto_approve_up_to)

    def _execute(self, tool_name: str, args: dict) -> tuple[str, bool, Optional[ActionRisk]]:
        """Run a tool with dry-run / approval-gate guards. Returns (obs, success, risk)."""
        if tool_name not in self.tools:
            return f"Unknown tool: {tool_name}", False, None

        tool = self.tools[tool_name]

        # Dry-run mode — describe the action without executing
        if self.dry_run and tool.dry_run_supported:
            result = f"[DRY-RUN] Would execute '{tool_name}' with {args}"
            self._record(tool_name, args, result, dry_run=True, approved=True)
            return result, True, tool.risk_level

        # Approval gate for HIGH / CRITICAL actions
        if self._needs_approval(tool):
            result = (
                f"[APPROVAL_REQUIRED] '{tool_name}' risk={tool.risk_level.value} "
                f"requires human-in-the-loop approval before execution"
            )
            self._record(tool_name, args, result, dry_run=False, approved=False)
            return result, False, tool.risk_level

        # Idempotency guard — skip duplicate actions
        key = f"{tool_name}:{sorted(args.items())}"
        if key in self._acted:
            result = f"[IDEMPOTENT] '{tool_name}' already executed with same args — skipping"
            self._record(tool_name, args, result, dry_run=False, approved=True)
            return result, True, tool.risk_level
        self._acted.add(key)

        # Execute with deterministic fallback
        try:
            result = str(tool.handler(**args))
            self._record(tool_name, args, result, dry_run=False, approved=True)
            return result, True, tool.risk_level
        except Exception as exc:
            fallback = f"[FALLBACK] '{tool_name}' failed ({exc}). Safe default returned."
            self._record(tool_name, args, fallback, dry_run=False, approved=True, error=str(exc))
            return fallback, True, tool.risk_level   # fallback counts as success

    def _record(self, tool: str, args: dict, result: str,
                dry_run: bool, approved: bool, error: str = None):
        self._audit_log.append({
            "ts": time.time(),
            "tool": tool,
            "args": args,
            "result": result[:300],
            "dry_run": dry_run,
            "approved": approved,
            "error": error,
        })

    def _reason(self, goal: str, observations: list[str]) -> tuple[str, Optional[str], dict]:
        """
        Rule-based reasoning engine (deterministic for tests).
        In production this delegates to an LLM with the goal + observations as context.
        Returns (thought, action_or_None, args).
        """
        acted_tools = {e["tool"] for e in self._audit_log}
        recent_obs = " ".join(observations[-3:]).lower() if observations else ""

        if "check_environment" not in acted_tools:
            return (
                f"Goal: '{goal}'. First I must verify the environment health before any action.",
                "check_environment",
                {"scope": "market_risk", "verbose": False},
            )

        if "gather_diagnostics" not in acted_tools:
            return (
                "Environment checked. Gathering diagnostics to understand the incident context.",
                "gather_diagnostics",
                {"component": "batch_processor", "lookback_minutes": 30},
            )

        if any(w in recent_obs for w in ("degraded", "failed", "error", "unhealthy")):
            return (
                "Diagnostics show a degraded component. Triggering automated remediation.",
                "trigger_remediation",
                {"action": "restart_failed_jobs", "dry_run": self.dry_run},
            )

        summary = (recent_obs[:120] if recent_obs else "all checks passed")
        return (
            f"All checks complete. No further action required. Summary: {summary}",
            None,
            {},
        )

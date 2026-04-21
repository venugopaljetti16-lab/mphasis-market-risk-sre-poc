"""Tests for the agentic SRE workflow engine."""
import pytest
from market_risk_sre.agent.sre_agent import (
    SREAgent, Tool, ActionRisk, AgentStatus, AgentRun
)


# ---------------------------------------------------------------------------
# Helper tools for tests
# ---------------------------------------------------------------------------

def make_check_env(**kw): return "environment: healthy, all systems nominal"
def make_gather_diag(**kw): return "diagnostics: batch_processor running, no errors in last 30m"
def make_remediate(**kw): return f"remediation triggered: {kw.get('action')} (dry_run={kw.get('dry_run')})"
def make_failing_tool(**kw): raise RuntimeError("simulated tool failure")


DEFAULT_TOOLS = [
    Tool("check_environment", "Check env health", ActionRisk.LOW, make_check_env),
    Tool("gather_diagnostics", "Gather diagnostics", ActionRisk.LOW, make_gather_diag),
    Tool("trigger_remediation", "Trigger remediation", ActionRisk.MEDIUM, make_remediate),
    Tool("destructive_action", "Destructive op", ActionRisk.CRITICAL, lambda **kw: "done"),
]


# ---------------------------------------------------------------------------
# Tests: basic agent run
# ---------------------------------------------------------------------------

def test_agent_completes_successfully():
    agent = SREAgent(DEFAULT_TOOLS)
    run = agent.run("Monitor market risk batch health")
    assert run.status == AgentStatus.COMPLETED
    assert run.final_answer is not None
    assert len(run.steps) >= 2


def test_agent_produces_audit_log():
    agent = SREAgent(DEFAULT_TOOLS)
    agent.run("Check environment")
    assert len(agent.audit_log) >= 1
    for entry in agent.audit_log:
        assert "tool" in entry
        assert "result" in entry
        assert "approved" in entry


def test_agent_steps_have_required_fields():
    agent = SREAgent(DEFAULT_TOOLS)
    run = agent.run("Diagnose market risk batch")
    for step in run.steps:
        assert step.step_num >= 1
        assert step.thought


def test_agent_records_risk_level_per_step():
    agent = SREAgent(DEFAULT_TOOLS)
    run = agent.run("Check environment")
    acting_steps = [s for s in run.steps if s.action]
    assert all(s.risk_level is not None for s in acting_steps)


# ---------------------------------------------------------------------------
# Tests: dry-run mode
# ---------------------------------------------------------------------------

def test_dry_run_does_not_execute_tools():
    executed = []
    def tracking_tool(**kw):
        executed.append("executed")
        return "done"

    tools = [
        Tool("check_environment", "Check", ActionRisk.LOW, tracking_tool, dry_run_supported=True),
        Tool("gather_diagnostics", "Diag", ActionRisk.LOW, tracking_tool, dry_run_supported=True),
        Tool("trigger_remediation", "Rem", ActionRisk.MEDIUM, tracking_tool, dry_run_supported=True),
    ]
    agent = SREAgent(tools, dry_run=True)
    agent.run("Test dry-run")
    assert len(executed) == 0


def test_dry_run_observations_contain_marker():
    agent = SREAgent(DEFAULT_TOOLS, dry_run=True)
    run = agent.run("Dry-run test")
    acting_steps = [s for s in run.steps if s.action and s.observation]
    assert all("[DRY-RUN]" in s.observation for s in acting_steps)


def test_dry_run_run_completes():
    agent = SREAgent(DEFAULT_TOOLS, dry_run=True)
    run = agent.run("Check everything")
    assert run.dry_run is True
    assert run.status == AgentStatus.COMPLETED


# ---------------------------------------------------------------------------
# Tests: approval gates
# ---------------------------------------------------------------------------

def test_critical_action_blocked_without_approval():
    tools = [
        Tool("check_environment", "Check", ActionRisk.LOW, make_check_env),
        Tool("gather_diagnostics", "Diag", ActionRisk.LOW, make_gather_diag),
        Tool("destructive_action", "Critical", ActionRisk.CRITICAL, lambda **kw: "executed"),
    ]
    agent = SREAgent(tools, auto_approve_up_to=ActionRisk.MEDIUM)
    _, success, _ = agent._execute("destructive_action", {})
    assert success is False
    assert "APPROVAL_REQUIRED" in agent.audit_log[-1]["result"]


def test_medium_risk_auto_approved():
    agent = SREAgent(DEFAULT_TOOLS, auto_approve_up_to=ActionRisk.MEDIUM)
    obs, success, risk = agent._execute("trigger_remediation", {"action": "restart", "dry_run": False})
    assert success is True
    assert risk == ActionRisk.MEDIUM


def test_high_risk_requires_approval_when_threshold_is_medium():
    tools = DEFAULT_TOOLS + [
        Tool("high_risk_op", "High risk", ActionRisk.HIGH, lambda **kw: "done")
    ]
    agent = SREAgent(tools, auto_approve_up_to=ActionRisk.MEDIUM)
    _, success, _ = agent._execute("high_risk_op", {})
    assert success is False


# ---------------------------------------------------------------------------
# Tests: idempotency
# ---------------------------------------------------------------------------

def test_idempotent_execution_skips_duplicate():
    call_count = [0]
    def counting_tool(**kw):
        call_count[0] += 1
        return "done"

    tools = [Tool("idempotent_op", "Op", ActionRisk.LOW, counting_tool)]
    agent = SREAgent(tools)
    agent._execute("idempotent_op", {"x": 1})
    agent._execute("idempotent_op", {"x": 1})
    assert call_count[0] == 1   # second call skipped


# ---------------------------------------------------------------------------
# Tests: fallback on tool failure
# ---------------------------------------------------------------------------

def test_fallback_on_tool_exception():
    tools = [Tool("failing_tool", "Fails", ActionRisk.LOW, make_failing_tool)]
    agent = SREAgent(tools)
    obs, success, _ = agent._execute("failing_tool", {})
    assert "[FALLBACK]" in obs
    assert success is True   # fallback counts as success — agent continues


def test_unknown_tool_returns_failure():
    agent = SREAgent(DEFAULT_TOOLS)
    obs, success, _ = agent._execute("nonexistent_tool", {})
    assert success is False
    assert "Unknown tool" in obs

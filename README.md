# Market Risk SRE Automation Suite

Production-grade SRE automation toolkit for Market Risk Platform operations.
Demonstrates provable agentic AI delivery, toil elimination, and measurable operational KPIs.

## What It Does

| Module | Capability | Toil Eliminated |
|---|---|---|
| `agent/sre_agent.py` | Agentic ReAct workflow engine with guarded tool execution | Automated diagnostic → remediation sequences |
| `automation/environment_checker.py` | Pre-flight environment validation | 8 min of manual checks per batch run |
| `automation/rerun_orchestrator.py` | Idempotent batch rerun orchestration | 12 min of manual rerun procedures |
| `observability/toil_tracker.py` | SRE KPI dashboard (toil hours, MTTR, alert noise, CFR) | Automated measurement vs manual spreadsheet tracking |

## Agentic AI Design

The `SREAgent` implements a ReAct (Reason-Act) loop with strong operational controls:

- **Dry-run mode** — rehearse any operation safely before execution
- **Approval gates** — HIGH/CRITICAL risk actions require human-in-the-loop approval
- **Idempotency guards** — identical operations within the same window are deduplicated
- **Deterministic fallbacks** — tool failures return safe defaults, agent continues
- **Full audit trail** — every action logged with timestamp, args, result, approval status

## Running the Tests

```bash
pip install pytest
pytest tests/ -v
```

**38 tests, 100% pass rate.**

## Architecture

```
market_risk_sre/
├── agent/
│   └── sre_agent.py          # Agentic workflow engine (ReAct + guardrails)
├── automation/
│   ├── environment_checker.py  # Pre-flight environment health validation
│   └── rerun_orchestrator.py   # Idempotent batch rerun with approval gates
└── observability/
    └── toil_tracker.py         # SRE KPI tracking (toil, MTTR, alerts, CFR)
```

## Key Design Decisions

1. **Agentic safety first** — every risky action has a dry-run equivalent and audit trail
2. **Pure Python** — no external service dependencies; works in air-gapped environments
3. **Measurable impact** — KPIs are computed from real event records, not estimated
4. **Market Risk context** — dependency map models real EOD batch job relationships (PnL calculation, VAR, reconciliation)

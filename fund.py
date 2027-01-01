#!/usr/bin/env python3
"""One command for people and schedules: `python3 fund.py <name> [args]` runs the matching module."""
import runpy
import sys

COMMANDS = {
    "ping": "agents.wake", "execute": "agents.wake", "debrief": "agents.wake", "weekly": "trading.weekly", "costs": "trading.costs",
    "checks": "trading.checks", "events": "trading.events", "test_trade": "trading.test_trade", "watch": "trading.watch",
    "ask": "memory.ask", "brain": "memory.brain", "brain_score": "memory.brain_score", "brief": "memory.brief", "experiment": "memory.experiment",
    "learnings": "memory.learnings", "standard": "memory.standard", "trend": "memory.trend",
    "market": "reporting.market", "metrics": "reporting.metrics", "publish": "reporting.publish_page", "query": "reporting.query",
    "results": "reporting.results", "tables": "reporting.fund_tables", "web_data": "reporting.web_data",
    "blast_radius": "agents.blast_radius", "talk": "agents.talk", "workers": "agents.workers",
    "data_checks": "reporting.data_checks", "proposal": "reporting.proposal",
    "setup": "cloud.aws_setup", "tasks": "cloud.tasks", "contract": "contracts.generate_contract",
    "gate": "quality.gate", "pack": "quality.pack", "pipeline": "quality.pipeline",
}
NAMED_BY_THE_DESK = {"ping", "execute", "debrief"}

if __name__ == "__main__":
    name, rest = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    if name not in COMMANDS:
        sys.exit(f"{__doc__}\nnames: {' '.join(sorted(COMMANDS))}")
    sys.argv[1:] = [name, *rest] if name in NAMED_BY_THE_DESK else rest
    runpy.run_module(COMMANDS[name], run_name="__main__", alter_sys=True)

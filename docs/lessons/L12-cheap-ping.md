---
id: lessons.L12
title: L12: wake the LLM only when a guardrail fires
owner: portfolio-manager
audience: [portfolio-manager, code-engineer]
read_when: designing a schedule, a monitor or anything that runs often
updated: 2026-12-20
summary: Run deterministic checks in Python or a shell loop; start an LLM only for decisions.
---
# L12 - 2026-12-20 - Cheap ping, expensive judgment
- Evidence: the scheduled task started a full LLM session twice a day just to run Python that already makes the decisions.
- Lesson: checks, exits and logging are code. A ping prints QUIET (exit 0) or WAKE (exit 10); only WAKE needs a model. On a
  schedule that always starts a session, a QUIET turn is one tool call; on a shell or cron loop (`ops/listener.sh`) it is free.
- Action: `run_desk.py ping`, hourly in market hours; reviews, vetoes and the debrief are the only LLM work.

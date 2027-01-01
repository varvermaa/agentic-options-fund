#!/usr/bin/env python3
"""Forwards the scheduled ping to the desk's entry point: `python3 run_desk.py ping`; delete once the schedule calls fund.py."""
import runpy

runpy.run_module("agents.wake", run_name="__main__", alter_sys=True)

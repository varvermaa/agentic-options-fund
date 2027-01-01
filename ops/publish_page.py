#!/usr/bin/env python3
"""Forwarder for the handler AWS still runs, which calls this path; delete once the AWS stack is updated."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["PYTHONTZPATH"] = f"/usr/share/zoneinfo:{ROOT}/cloud/zoneinfo"
os.execv(sys.executable, [sys.executable, str(ROOT / "reporting/publish_page.py"), *sys.argv[1:]])

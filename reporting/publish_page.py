#!/usr/bin/env python3
"""Publishes the web page with data built from the tables, and nothing else; `python3 fund.py publish` does it at once."""
import io
import json
import os
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from reporting import fund_tables, web_data

BRANCH = "main"
UPLOAD_SECONDS = 30
BUSY_WAITS = (2, 3, 5, 7, 8)
BUSY = ("PENDING", "PROVISIONING", "RUNNING", "CANCELLING")


def bundle(data: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as page:
        page.writestr("index.html", (ROOT / "reporting/page/index.html").read_bytes())
        page.writestr("data.json", data)
    return out.getvalue()


def busy(hosting: Any, app: str) -> bool:
    jobs = hosting.list_jobs(appId=app, branchName=BRANCH, maxResults=1)["jobSummaries"]
    return bool(jobs) and jobs[0]["status"] in BUSY


def new_deployment(hosting: Any, app: str) -> dict[str, str]:
    """A deployment refused while one is running leaves a stuck job behind, so look first and create once."""
    for wait in BUSY_WAITS:
        if not busy(hosting, app):
            break
        time.sleep(wait)
    else:
        if busy(hosting, app):
            raise TimeoutError("the page host is still busy")
    return dict(hosting.create_deployment(appId=app, branchName=BRANCH))


def deploy(app: str, page: bytes) -> None:
    import boto3  # type: ignore[import-not-found]
    hosting = boto3.client("amplify", region_name=os.environ.get("AWS_REGION"))
    job = new_deployment(hosting, app)
    upload = urllib.request.Request(job["zipUploadUrl"], data=page, method="PUT", headers={"Content-Type": "application/zip"})
    with urllib.request.urlopen(upload, timeout=UPLOAD_SECONDS):
        pass
    hosting.start_deployment(appId=app, branchName=BRANCH, jobId=job["jobId"])


def publish() -> str | None:
    """Why the page was not published, or None; the signed upload address is never part of the answer."""
    try:
        app = json.loads((ROOT / "cloud/settings.json").read_text()).get("page_app")
        if not app:
            return None
        data = json.dumps(web_data.checked(fund_tables.read_tables()), allow_nan=False)
    except Exception as problem:
        return f"The page was not published: {' '.join(f'{type(problem).__name__}: {problem}'.split())[:200]}"
    try:
        deploy(app, bundle(data))
    except Exception as problem:
        return f"The page was not published: {type(problem).__name__} {getattr(problem, 'code', '')}".strip()
    return None


if __name__ == "__main__":
    fund_tables.write_only_to_aws()
    print(publish() or "published")

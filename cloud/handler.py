import contextlib
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

import boto3  # type: ignore[import-not-found]

type Strs = dict[str, str]


def code_of(work: Path) -> Path:
    copy = work / "code"
    if not copy.is_dir() or time.time() - copy.stat().st_mtime > 600:
        work.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(dir=work))
        try:
            with urllib.request.urlopen(os.environ["CODE_URL"], timeout=30) as reply, tarfile.open(fileobj=io.BytesIO(reply.read())) as tar:
                tar.extractall(tmp, filter="data")
            shutil.rmtree(copy, ignore_errors=True)
            tmp.rename(copy)
            os.utime(copy)
        except Exception:
            if not copy.is_dir():
                raise
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return next(copy.glob("*/cloud/tasks.py")).parent.parent


def mask(text: str, keys: Strs) -> str:
    for value in keys.values():
        text = text.replace(value, "***")
    return text


def run(work: Path, mode: str, job: str, keys: Strs) -> dict[str, Any]:
    code = code_of(work)
    copy = work / "learnings.tar.gz"
    if job == "record":
        copy.unlink(missing_ok=True)
        with contextlib.suppress(Exception):
            copy.write_bytes(boto3.client("s3").get_object(Bucket=os.environ["BUCKET"], Key=f"learnings/{copy.name}")["Body"].read())
    secret = {f"APCA_API_{k}": keys[v] for k, v in (("KEY_ID", "id"), ("SECRET_KEY", "key")) if keys}
    env = os.environ | secret | {"PYTHONTZPATH": f"/usr/share/zoneinfo:{code}/cloud/zoneinfo"}
    done = subprocess.run([sys.executable, "cloud/tasks.py", mode, job], cwd=code, env=env, capture_output=True, text=True, timeout=240)
    if done.returncode:
        last = (done.stderr.strip().splitlines() or ["no output"])[-1]
        raise RuntimeError(f"cloud/tasks.py failed: {mask(last, keys)[:300]}")
    return dict(json.loads(done.stdout))


def alert(key: str, text: str, keys: Strs) -> bool:
    now = dt.datetime.now(dt.UTC)
    row = {"alert_id": f"{now.date()} {mask(key, keys)[:300]}", "time": now.isoformat(timespec="seconds"), "text": mask(text, keys)}
    try:
        boto3.resource("dynamodb").Table("fund-alerts").put_item(Item=row, ConditionExpression="attribute_not_exists(alert_id)")
        return True
    except Exception as e:
        if "Conditional" not in type(e).__name__:
            print(type(e))
        return False


def publish(event: dict[str, Any]) -> None:
    with contextlib.suppress(Exception):
        boto3.client("lambda").invoke(FunctionName=os.environ["PUBLISHER"], InvocationType="Event", Payload=json.dumps(event))


def save(files: list[Strs]) -> list[str]:
    failed = []
    for f in files:
        try:
            boto3.client("s3").put_object(Bucket=os.environ["BUCKET"], Key=f["name"], Body=Path(f["path"]).read_bytes())
        except Exception:
            failed.append(f["name"])
    return failed


def handler(event: dict[str, Any], context: object) -> str | None:
    work = Path(os.environ.get("WORK_FOLDER", "/tmp/fund"))
    timed = event.get("source") == "schedule"
    job, secret = os.environ["JOB"], os.environ.get("SECRET_ID")
    keys = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=secret)["SecretString"]) if secret else {}
    try:
        done = run(work, "schedule" if timed else "test", job, keys)
    except Exception as e:
        if alert(f"{job} failed", f"The {job} job failed: {e}"[:400], keys):
            publish(event)
        raise
    new = [alert(m["key"], m["text"], keys) for v in done.values() if type(v) is list for m in v if "text" in m]
    lost = save(done.get("files", []))
    if lost:
        new.append(alert("not saved", f"{len(lost)} files were not saved, such as {lost[0]}.", keys))
    if done.get("saved") or any(new):
        publish(event)
    return None if timed else str(done.get("summary", ""))

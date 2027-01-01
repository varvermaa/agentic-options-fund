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

type Keys = dict[str, str]


def published_code(work: Path) -> Path:
    copy = work / "code"
    if not copy.is_dir() or time.time() - copy.stat().st_mtime > 600:
        work.mkdir(parents=True, exist_ok=True)
        fresh = Path(tempfile.mkdtemp(dir=work))
        try:
            with urllib.request.urlopen(os.environ["CODE_URL"], timeout=30) as reply, tarfile.open(fileobj=io.BytesIO(reply.read())) as archive:
                archive.extractall(fresh, filter="data")
            shutil.rmtree(copy, ignore_errors=True)
            fresh.rename(copy)
            os.utime(copy)
        except Exception:
            if not copy.is_dir():
                raise
        finally:
            shutil.rmtree(fresh, ignore_errors=True)
    return next(copy.glob("*/cloud/tasks.py")).parent.parent


def python(work: Path, script: list[str], seconds: int, extra: Keys) -> Any:
    code = published_code(work)
    env = {**os.environ, **extra, "PYTHONTZPATH": f"/usr/share/zoneinfo:{code}/cloud/zoneinfo"}
    return subprocess.run([sys.executable, *script], cwd=code, env=env, capture_output=True, text=True, timeout=seconds)


def masked(text: str, keys: Keys) -> str:
    for value in keys.values():
        text = text.replace(value, "***")
    return text


def run(work: Path, mode: str, keys: Keys) -> dict[str, Any]:
    published_code(work)
    copy = work / "learnings.tar.gz"
    copy.unlink(missing_ok=True)
    with contextlib.suppress(Exception):
        copy.write_bytes(boto3.client("s3").get_object(Bucket=os.environ["BUCKET"], Key=f"learnings/{copy.name}")["Body"].read())
    done = python(work, ["cloud/tasks.py", mode], 240, {"APCA_API_KEY_ID": keys["id"], "APCA_API_SECRET_KEY": keys["key"]})
    if done.returncode:
        error = (done.stderr.strip().splitlines() or ["no output"])[-1]
        raise RuntimeError(f"cloud/tasks.py failed: {masked(error, keys)[:300]}")
    return dict(json.loads(done.stdout))


def alert(key: str, text: str, keys: Keys) -> bool:
    now = dt.datetime.now(dt.UTC)
    row = {"alert_id": f"{now.date()} {masked(key, keys)[:300]}", "time": now.isoformat(timespec="seconds"), "text": masked(text, keys)}
    try:
        boto3.resource("dynamodb").Table("fund-alerts").put_item(Item=row, ConditionExpression="attribute_not_exists(alert_id)")
        return True
    except Exception as e:
        if "Conditional" not in type(e).__name__:
            print(type(e))
        return False


def publish(work: Path) -> None:
    with contextlib.suppress(Exception):
        print(python(work, ["reporting/publish_page.py"], 50, {}).stdout)


def save(files: list[Keys]) -> list[str]:
    failed = []
    for file in files:
        try:
            boto3.client("s3").put_object(Bucket=os.environ["BUCKET"], Key=file["name"], Body=Path(file["path"]).read_bytes())
        except Exception:
            failed.append(file["name"])
    return failed


def handler(event: dict[str, Any], context: object) -> str | None:
    work = Path(os.environ.get("WORK_FOLDER", "/tmp/fund"))
    timed = event.get("source") == "schedule"
    keys = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=os.environ["SECRET_ID"])["SecretString"])
    try:
        done = run(work, "schedule" if timed else "test", keys)
    except Exception as e:
        if alert("failed", f"The exit watcher failed: {e}"[:400], keys):
            publish(work)
        raise
    new = [alert(m["key"], m["text"], keys) for v in done.values() if type(v) is list for m in v if "text" in m]
    lost = save(done.get("files", []))
    if lost:
        new.append(alert("not saved", f"{len(lost)} files were not saved, such as {lost[0]}.", keys))
    if any(new):
        publish(work)
    return None if timed else f"The exit watcher works. {done.get('summary', '')}"

import contextlib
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
    return next(copy.glob("*/fund.py")).parent


def fund(code: Path, *arguments: str) -> Any:
    return subprocess.run([sys.executable, "fund.py", *arguments], cwd=code, capture_output=True, text=True, timeout=240)


def handler(event: dict[str, Any], context: object) -> list[dict[str, Any]]:
    work = Path(os.environ.get("WORK_FOLDER", "/tmp/fund"))
    code = published_code(work)
    shutil.rmtree(code / "records", ignore_errors=True)
    packed = work / "learnings.tar.gz"
    packed.unlink(missing_ok=True)
    with contextlib.suppress(Exception):
        packed.write_bytes(boto3.client("s3").get_object(Bucket=os.environ["BUCKET"], Key=f"learnings/{packed.name}")["Body"].read())
        fund(code, "learnings", "unpack", str(packed), "--replace")
    jobs = work / "jobs.json"
    jobs.write_text(json.dumps(event["jobs"]))
    done = fund(code, "workers", str(jobs))
    if done.returncode:
        raise RuntimeError(f"the workers failed: {(done.stderr.strip().splitlines() or ['no output'])[-1][:300]}")
    return list(json.loads(done.stdout.splitlines()[-1]))

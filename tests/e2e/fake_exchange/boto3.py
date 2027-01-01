"""Stands in for AWS in the end-to-end tests: tables are kept in one JSON file."""
import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any

KEYS = {"fund-trades": ("order_id",), "fund-positions": ("date", "symbol"), "fund-exits": ("order_id",), "fund-decisions": ("date", "ticker"),
        "fund-backtests": ("experiment_id", "run"), "fund-experiments": ("experiment_id",), "fund-expenses": ("order_id",),
        "fund-days": ("date",), "fund-paper-trades": ("trade_id",),
        "fund-missed": ("trade",), "fund-bills": ("read_on",),
        "fund-alerts": ("alert_id",), "fund-lessons": ("agent", "lesson_id"), "fund-ai-calls": ("call_id",),
        "fund-events": ("event_id",), "fund-scores": ("date", "evaluation")}


def plain(value: Any) -> Any:
    if isinstance(value, float):
        raise TypeError("Float types are not supported. Use Decimal types instead.")
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return float(value) if isinstance(value, Decimal) else value


def decimal(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: decimal(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decimal(v) for v in value]
    return Decimal(str(value)) if isinstance(value, int | float) and not isinstance(value, bool) else value


def noted(call: str, **details: Any) -> None:
    path = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("aws_calls.jsonl")
    with path.open("a") as f:
        f.write(json.dumps({"call": call, **details}) + "\n")


class BadRequestException(Exception):
    """What Amplify answers while the deployment before is still running."""


class Hosting:
    def looks_left(self) -> int:
        looked = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("looked")
        return max(int(os.environ.get("PAGE_BUSY") or 0) - (int(looked.read_text()) if looked.exists() else 0), 0)

    def look(self, more: int = 0) -> None:
        """Each look lets time pass; a refused deployment leaves a stuck job behind, as the real host does, so it costs `more` looks."""
        looked = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("looked")
        looked.write_text(str((int(looked.read_text()) if looked.exists() else 0) + 1 - more))

    def list_jobs(self, appId: str, branchName: str, maxResults: int) -> dict[str, Any]:
        busy = self.looks_left()
        self.look()
        return {"jobSummaries": [{"jobId": "6", "status": "RUNNING" if busy else "SUCCEED"}][:maxResults]}

    def create_deployment(self, appId: str, branchName: str) -> dict[str, str]:
        if os.environ.get("PAGE_DOWN"):
            raise OSError("the page host is down")
        if self.looks_left():
            self.look(more=3)
            raise BadRequestException("The last job was not finished")
        return {"jobId": "7", "zipUploadUrl": "https://uploads.s3.us-east-2.amazonaws.com/page.zip?signed=secret"}

    def start_deployment(self, appId: str, branchName: str, jobId: str) -> dict[str, Any]:
        upload = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("upload.zip")
        upload.replace(upload.with_name("live.zip"))
        noted("published", app=appId, branch=branchName, job=jobId)
        return {"jobSummary": {"status": "PENDING"}}


class Bills:
    def get_cost_and_usage(self, **wanted: Any) -> dict[str, Any]:
        if os.environ.get("BILL_DOWN"):
            raise OSError("the bill is down")
        noted("bill", start=wanted["TimePeriod"]["Start"], without_credit="Credit" in json.dumps(wanted.get("Filter", {})))
        return {"ResultsByTime": [{"Total": {"UnblendedCost": {"Amount": amount, "Unit": "USD"}}} for amount in ("0.25", "0.15")]}


class Models:
    """Answers from replies.json: for each model a list of replies, used in order; a text, "CUT:text" or "DOWN"."""

    def converse(self, **asked: Any) -> dict[str, Any]:
        store = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("replies.json")
        replies = json.loads(store.read_text())
        model, text = asked["modelId"], asked["messages"][0]["content"][0]["text"]
        noted("model", model=model, system=asked["system"][0]["text"], text=text, keys=sorted(k for k in os.environ if k.startswith("APCA")))
        reply = replies[model].pop(0)
        store.write_text(json.dumps(replies))
        if reply == "DOWN":
            raise OSError("the model is down")
        cut = reply.startswith("CUT:")
        content = [{"reasoningContent": {"reasoningText": {"text": "thinking"}}}, {"text": reply.removeprefix("CUT:")}]
        return {"output": {"message": {"role": "assistant", "content": content}}, "stopReason": "max_tokens" if cut else "end_turn",
                "usage": {"inputTokens": 1000, "outputTokens": 100, "totalTokens": 1100}}


class ConditionalCheckFailedException(Exception):
    """What AWS raises when a row that must be new is already there."""


class Table:
    def __init__(self, name: str) -> None:
        self.name = name

    def put_item(self, Item: dict[str, Any], ConditionExpression: str = "") -> None:
        if os.environ.get("TABLES_DOWN"):
            raise OSError("tables are down")
        noted("table", action="dynamodb:PutItem", name=self.name, job=os.environ.get("JOB", ""))
        store = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("tables.json")
        tables = json.loads(store.read_text()) if store.exists() else {}
        key = "|".join(Item[k] for k in KEYS[self.name])
        assert ConditionExpression in ("", f"attribute_not_exists({KEYS[self.name][0]})")
        if ConditionExpression and key in tables.get(self.name, {}):
            raise ConditionalCheckFailedException(key)
        if os.environ.get("ROW_LOST") != f"{self.name} {key}":
            tables.setdefault(self.name, {})[key] = plain(Item) | ({"note": "garbled"} if os.environ.get("ROW_GARBLED") == f"{self.name} {key}" else {})
        store.write_text(json.dumps(tables))

    def scan(self, **options: Any) -> dict[str, Any]:
        """Two rows a page, so that a reader that forgets to ask for the rest is caught."""
        if os.environ.get("TABLES_DOWN"):
            raise OSError("tables are down")
        noted("table", action="dynamodb:Scan", name=self.name, job=os.environ.get("JOB", ""))
        store = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("tables.json")
        rows = list((json.loads(store.read_text()) if store.exists() else {}).get(self.name, {}).values())
        start = int(options.get("ExclusiveStartKey", {"at": 0})["at"])
        items = [{k: decimal(v) for k, v in row.items()} for row in rows[start:start + 2]]
        return {"Items": items, **({"LastEvaluatedKey": {"at": start + 2}} if start + 2 < len(rows) else {})}


class Resource:
    def Table(self, name: str) -> Table:
        return Table(name)


def client(service: str, **_: Any) -> Hosting | Bills | Models:
    made: dict[str, Hosting | Bills | Models] = {"amplify": Hosting(), "ce": Bills(), "bedrock-runtime": Models()}
    return made[service]


def resource(service: str, **_: Any) -> Resource:
    assert service == "dynamodb"
    return Resource()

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
        "fund-alerts": ("alert_id",), "fund-lessons": ("agent", "lesson_id")}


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
    def create_deployment(self, appId: str, branchName: str) -> dict[str, str]:
        if os.environ.get("PAGE_DOWN"):
            raise OSError("the page host is down")
        refused = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("busy_times")
        so_far = int(refused.read_text()) if refused.exists() else 0
        if so_far < int(os.environ.get("PAGE_BUSY") or 0):
            refused.write_text(str(so_far + 1))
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


class ConditionalCheckFailedException(Exception):
    """What AWS raises when a row that must be new is already there."""


class Table:
    def __init__(self, name: str) -> None:
        self.name = name

    def put_item(self, Item: dict[str, Any], ConditionExpression: str = "") -> None:
        if os.environ.get("TABLES_DOWN"):
            raise OSError("tables are down")
        store = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("tables.json")
        tables = json.loads(store.read_text()) if store.exists() else {}
        key = "|".join(Item[k] for k in KEYS[self.name])
        assert ConditionExpression in ("", f"attribute_not_exists({KEYS[self.name][0]})")
        if ConditionExpression and key in tables.get(self.name, {}):
            raise ConditionalCheckFailedException(key)
        tables.setdefault(self.name, {})[key] = plain(Item)
        store.write_text(json.dumps(tables))

    def scan(self, **options: Any) -> dict[str, Any]:
        """Two rows a page, so that a reader that forgets to ask for the rest is caught."""
        if os.environ.get("TABLES_DOWN"):
            raise OSError("tables are down")
        store = Path(os.environ["FAKE_EXCHANGE_BOOK"]).with_name("tables.json")
        rows = list((json.loads(store.read_text()) if store.exists() else {}).get(self.name, {}).values())
        start = int(options.get("ExclusiveStartKey", {"at": 0})["at"])
        items = [{k: decimal(v) for k, v in row.items()} for row in rows[start:start + 2]]
        return {"Items": items, **({"LastEvaluatedKey": {"at": start + 2}} if start + 2 < len(rows) else {})}


class Resource:
    def Table(self, name: str) -> Table:
        return Table(name)


def client(service: str, **_: Any) -> Hosting | Bills:
    made: dict[str, Hosting | Bills] = {"amplify": Hosting(), "ce": Bills()}
    return made[service]


def resource(service: str, **_: Any) -> Resource:
    assert service == "dynamodb"
    return Resource()

#!/usr/bin/env python3
"""The AWS setup file of the exit watcher and the workers.

python3 fund.py setup         writes cloud/exit-watch.json from the two handlers in cloud/
python3 fund.py setup check   fails when that file is out of date
"""
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
HANDLER, TEMPLATE = ROOT / "cloud/handler.py", ROOT / "cloud/exit-watch.json"
WORKERS_HANDLER, WORKERS = ROOT / "cloud/workers_handler.py", ROOT / "config/workers.json"
TABLES = ROOT / "cloud/tables.json"
CODE_URL = "https://codeload.github.com/varvermaa/agentic-options-fund/tar.gz/refs/heads/live"
CONSOLE_CODE_LIMIT = 4096
ABOUT = ("Watches an Alpaca paper account for spreads that are due to close and raises an alert on its web page. "
         "It closes them when the published settings say so, and never opens one.")


def ref(name: str) -> dict[str, str]:
    return {"Ref": name}


def arn(name: str) -> dict[str, list[str]]:
    return {"Fn::GetAtt": [name, "Arn"]}


def resource(kind: str, **properties: object) -> dict[str, Any]:
    return {"Type": kind, "Properties": properties}


def allow(action: str | list[str], target: object) -> dict[str, object]:
    return {"Effect": "Allow", "Action": action, "Resource": target}


def role(service: str, *statements: dict[str, object]) -> dict[str, Any]:
    trust = {"Effect": "Allow", "Principal": {"Service": service}, "Action": "sts:AssumeRole"}
    policy = {"PolicyName": "only-what-it-needs", "PolicyDocument": {"Version": "2012-10-17", "Statement": list(statements)}}
    return resource("AWS::IAM::Role", AssumeRolePolicyDocument={"Version": "2012-10-17", "Statement": [trust]}, Policies=[policy])


def secret_parameter(about: str) -> dict[str, object]:
    return {"Type": "String", "NoEcho": True, "AllowedPattern": "[A-Za-z0-9]+", "Description": about}


def private_bucket() -> dict[str, Any]:
    closed = dict.fromkeys(("BlockPublicAcls", "BlockPublicPolicy", "IgnorePublicAcls", "RestrictPublicBuckets"), True)
    encrypted = {"ServerSideEncryptionConfiguration": [{"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]}
    bucket = resource("AWS::S3::Bucket", PublicAccessBlockConfiguration=closed, BucketEncryption=encrypted)
    return bucket | {"DeletionPolicy": "Retain", "UpdateReplacePolicy": "Retain"}


def box(table: str) -> str:
    """The name of a table's box in the setup file."""
    return "".join(word.title() for word in table.removeprefix("fund-").split("-")) + "Table"


def on_tables(action: str | list[str], *tables: str) -> dict[str, object]:
    return allow(action, [arn(box(table)) for table in tables])


def tables_but(*left_out: str) -> list[str]:
    return [table for table in json.loads(TABLES.read_text()) if table not in left_out]


def page_statement() -> dict[str, object]:
    return allow(["amplify:ListJobs", "amplify:CreateDeployment", "amplify:StartDeployment"], {"Fn::Sub": "${Page.Arn}/*"})


def model_arns() -> list[dict[str, str]]:
    """The models the tasks name; a us. inference profile also needs its foundation model in whichever region it picks."""
    tasks = json.loads(WORKERS.read_text())["tasks"].values()
    arns = []
    for model in sorted({task[kind] for task in tasks for kind in ("model", "fallback") if task[kind]}):
        if model.startswith("us."):
            arns += [f"arn:aws:bedrock:*::foundation-model/{model.removeprefix('us.')}",
                     f"arn:aws:bedrock:${{AWS::Region}}:${{AWS::AccountId}}:inference-profile/{model}"]
        else:
            arns.append(f"arn:aws:bedrock:${{AWS::Region}}::foundation-model/{model}")
    return [{"Fn::Sub": a} for a in arns]


def workers() -> dict[str, dict[str, Any]]:
    """A second function that only calls models: it has no account keys and nothing starts it but the manager."""
    function = resource("AWS::Lambda::Function", Description="Asks models on Amazon Bedrock to read and judge text; it cannot trade.",
                        Runtime="python3.13", Architectures=["arm64"], MemorySize=512, Timeout=300, Handler="index.handler", Role=arn("WorkersRole"),
                        Code={"ZipFile": WORKERS_HANDLER.read_text()}, LoggingConfig={"LogGroup": ref("WorkersLogs")},
                        Environment={"Variables": {"CODE_URL": CODE_URL, "BUCKET": ref("Store")}})
    may = role("lambda.amazonaws.com", allow(["logs:CreateLogStream", "logs:PutLogEvents"], arn("WorkersLogs")),
               allow("s3:GetObject", {"Fn::Sub": "${Store.Arn}/learnings/*"}), on_tables(["dynamodb:PutItem", "dynamodb:Scan"], "fund-ai-calls"),
               on_tables("dynamodb:PutItem", "fund-alerts"),
               allow("bedrock:InvokeModel", model_arns()))
    return {"WorkersLogs": log_group(), "WorkersRole": may, "Workers": function,
            "WorkersNoRetry": resource("AWS::Lambda::EventInvokeConfig", FunctionName=ref("Workers"), Qualifier="$LATEST", MaximumRetryAttempts=0)}


def log_group() -> dict[str, Any]:
    return resource("AWS::Logs::LogGroup", RetentionInDays=14) | {"DeletionPolicy": "Delete", "UpdateReplacePolicy": "Delete"}


def kept(kind: str, **properties: object) -> dict[str, Any]:
    return resource(kind, **properties) | {"DeletionPolicy": "Retain", "UpdateReplacePolicy": "Retain"}


def existing() -> dict[str, dict[str, Any]]:
    """The tables and the page that were made by hand, described as they are so that the stack can import them."""
    found = {}
    for name, table in json.loads(TABLES.read_text()).items():
        keys = table["key"]
        found[box(name)] = kept(
            "AWS::DynamoDB::Table", TableName=name, BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": key, "KeyType": kind} for key, kind in zip(keys, ("HASH", "RANGE"), strict=False)],
            AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"} for key in keys])
    found["Page"] = kept("AWS::Amplify::App", Name="paper-options-fund", Description="Paper options fund results", Platform="WEB")
    found["PageBranch"] = kept("AWS::Amplify::Branch", AppId={"Fn::GetAtt": ["Page", "AppId"]}, BranchName="main", Stage="PRODUCTION", EnableAutoBuild=False)
    return found


def function(name: str, job: str, about: str, variables: dict[str, object], *may: dict[str, object]) -> dict[str, dict[str, Any]]:
    """One of the three functions the exit watcher is split into, with its own logs and only what its job needs."""
    run = resource("AWS::Lambda::Function", Description=about, Runtime="python3.13", Architectures=["arm64"], MemorySize=512, Timeout=300,
                   Handler="index.handler", Role=arn(f"{name}Role"), Code={"ZipFile": HANDLER.read_text()}, LoggingConfig={"LogGroup": ref(f"{name}Logs")},
                   Environment={"Variables": {"JOB": job, **variables, "CODE_URL": CODE_URL}})
    logs = allow(["logs:CreateLogStream", "logs:PutLogEvents"], arn(f"{name}Logs"))
    return {f"{name}Logs": log_group(), f"{name}Role": role("lambda.amazonaws.com", logs, *may), name: run}


def scheduled(name: str, **when: str) -> dict[str, dict[str, Any]]:
    target = {"Arn": arn(name), "RoleArn": arn("ScheduleRole"), "Input": json.dumps({"source": "schedule"}), "RetryPolicy": {"MaximumRetryAttempts": 0}}
    return {f"{name}Schedule": resource("AWS::Scheduler::Schedule", **when, FlexibleTimeWindow={"Mode": "OFF"}, Target=target),
            f"{name}NoRetry": resource("AWS::Lambda::EventInvokeConfig", FunctionName=ref(name), Qualifier="$LATEST", MaximumRetryAttempts=0)}


def exit_watch() -> dict[str, dict[str, Any]]:
    """The watcher closes, the recorder saves and the publisher shows: a failure in the last two never stops a close."""
    keys, publisher = allow("secretsmanager:GetSecretValue", ref("Keys")), allow("lambda:InvokeFunction", arn("Publisher"))
    reads_keys: dict[str, object] = {"SECRET_ID": ref("Keys"), "PUBLISHER": ref("Publisher")}
    return {
        **function("ExitWatcher", "watch", ABOUT, reads_keys, keys, on_tables("dynamodb:PutItem", "fund-alerts"), publisher),
        **function("Recorder", "record", "Saves the fund's tables and the day's quotes; it places no order of its own.",
                   {**reads_keys, "BUCKET": ref("Store")}, keys, allow("s3:PutObject", {"Fn::Sub": "${Store.Arn}/*"}),
                   allow("s3:GetObject", {"Fn::Sub": "${Store.Arn}/learnings/*"}),
                   on_tables("dynamodb:Scan", *tables_but("fund-events", "fund-scores", "fund-alerts", "fund-ai-calls")),
                   on_tables("dynamodb:PutItem", *tables_but("fund-ai-calls")), allow("ce:GetCostAndUsage", "*"), publisher),
        **function("Publisher", "publish", "Publishes the web page from the tables; it has no account keys.", {},
                   on_tables("dynamodb:Scan", *tables_but("fund-events")), on_tables("dynamodb:PutItem", "fund-alerts"), page_statement()),
        "ScheduleRole": role("scheduler.amazonaws.com", allow("lambda:InvokeFunction", [arn("ExitWatcher"), arn("Recorder")])),
        **scheduled("ExitWatcher", ScheduleExpression="rate(5 minutes)"),
        **scheduled("Recorder", ScheduleExpression="cron(45 9-16 ? * MON-FRI *)", ScheduleExpressionTimezone="America/New_York"),
    }


def template() -> dict[str, Any]:
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": ABOUT,
        "Parameters": {
            "AlpacaKeyId": secret_parameter("Alpaca paper account key id"),
            "AlpacaSecretKey": secret_parameter("Alpaca paper account secret key"),
        },
        "Resources": {
            "Keys": resource("AWS::SecretsManager::Secret", SecretString={"Fn::Sub": '{"id":"${AlpacaKeyId}","key":"${AlpacaSecretKey}"}'}),
            "Store": private_bucket(),
            **exit_watch(),
            **workers(),
            **existing(),
        },
        "Outputs": {"FunctionName": {"Value": ref("ExitWatcher")}, "RecorderName": {"Value": ref("Recorder")},
                    "PublisherName": {"Value": ref("Publisher")}, "WorkersName": {"Value": ref("Workers")}},
    }


def rendered() -> str:
    for source in (HANDLER, WORKERS_HANDLER):
        length = len(source.read_text())
        if length >= CONSOLE_CODE_LIMIT:
            raise ValueError(f"{source.relative_to(ROOT)} is {length} characters; the console takes fewer than {CONSOLE_CODE_LIMIT}")
    return json.dumps(template(), indent=1) + "\n"


def current() -> bool:
    return TEMPLATE.exists() and TEMPLATE.read_text() == rendered()


if __name__ == "__main__":
    match sys.argv[1:]:
        case []:
            TEMPLATE.write_text(rendered())
        case ["check"]:
            sys.exit(None if current() else "cloud/exit-watch.json is stale: python3 fund.py setup")
        case _:
            sys.exit(__doc__)

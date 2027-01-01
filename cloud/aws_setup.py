#!/usr/bin/env python3
"""The AWS setup file of the exit watcher and the workers.

python3 fund.py setup         writes cloud/exit-watch.json from the two handlers in cloud/
python3 fund.py setup check   fails when that file is out of date
python3 fund.py setup without-existing   prints that file without the tables and the page, for the update before their import
"""
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
HANDLER, TEMPLATE, SETTINGS = ROOT / "cloud/handler.py", ROOT / "cloud/exit-watch.json", ROOT / "cloud/settings.json"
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


def page_statements() -> list[dict[str, object]]:
    """Lets the checker deploy to the one page named in the settings, and nothing when none is named."""
    app = json.loads(SETTINGS.read_text()).get("page_app")
    target = {"Fn::Sub": f"arn:aws:amplify:${{AWS::Region}}:${{AWS::AccountId}}:apps/{app}/*"}
    return [allow(["amplify:ListJobs", "amplify:CreateDeployment", "amplify:StartDeployment"], target)] if app else []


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
    tables = [{"Fn::Sub": f"arn:aws:dynamodb:${{AWS::Region}}:${{AWS::AccountId}}:table/{name}"} for name in ("fund-ai-calls", "fund-alerts")]
    function = resource("AWS::Lambda::Function", Description="Asks models on Amazon Bedrock to read and judge text; it cannot trade.",
                        Runtime="python3.13", Architectures=["arm64"], MemorySize=512, Timeout=300, Handler="index.handler", Role=arn("WorkersRole"),
                        Code={"ZipFile": WORKERS_HANDLER.read_text()}, LoggingConfig={"LogGroup": ref("WorkersLogs")},
                        Environment={"Variables": {"CODE_URL": CODE_URL, "BUCKET": ref("Store")}})
    may = role("lambda.amazonaws.com", allow(["logs:CreateLogStream", "logs:PutLogEvents"], arn("WorkersLogs")),
               allow("s3:GetObject", {"Fn::Sub": "${Store.Arn}/learnings/*"}), allow(["dynamodb:PutItem", "dynamodb:Scan"], tables),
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
        found["".join(word.title() for word in name.removeprefix("fund-").split("-")) + "Table"] = kept(
            "AWS::DynamoDB::Table", TableName=name, BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": key, "KeyType": kind} for key, kind in zip(keys, ("HASH", "RANGE"), strict=False)],
            AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"} for key in keys])
    found["Page"] = kept("AWS::Amplify::App", Name="paper-options-fund", Description="Paper options fund results", Platform="WEB")
    found["PageBranch"] = kept("AWS::Amplify::Branch", AppId={"Fn::GetAtt": ["Page", "AppId"]}, BranchName="main", Stage="PRODUCTION", EnableAutoBuild=False)
    return found


def template(with_existing: bool = True) -> dict[str, Any]:
    checker = resource("AWS::Lambda::Function", Description=ABOUT, Runtime="python3.13", Architectures=["arm64"], MemorySize=512, Timeout=300,
                       Handler="index.handler", Role=arn("CheckerRole"), Code={"ZipFile": HANDLER.read_text()}, LoggingConfig={"LogGroup": ref("Logs")},
                       Environment={"Variables": {"SECRET_ID": ref("Keys"), "CODE_URL": CODE_URL, "BUCKET": ref("Store")}})
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": ABOUT,
        "Parameters": {
            "AlpacaKeyId": secret_parameter("Alpaca paper account key id"),
            "AlpacaSecretKey": secret_parameter("Alpaca paper account secret key"),
        },
        "Resources": {
            "Keys": resource("AWS::SecretsManager::Secret", SecretString={"Fn::Sub": '{"id":"${AlpacaKeyId}","key":"${AlpacaSecretKey}"}'}),
            "Logs": log_group(),
            "Store": private_bucket(),
            "CheckerRole": role("lambda.amazonaws.com", allow(["logs:CreateLogStream", "logs:PutLogEvents"], arn("Logs")),
                                allow("secretsmanager:GetSecretValue", ref("Keys")), allow("s3:PutObject", {"Fn::Sub": "${Store.Arn}/*"}),
                                allow("s3:GetObject", {"Fn::Sub": "${Store.Arn}/learnings/*"}),
                                allow(["dynamodb:PutItem", "dynamodb:Scan"], {"Fn::Sub": "arn:aws:dynamodb:${AWS::Region}:${AWS::AccountId}:table/fund-*"}),
                                allow("ce:GetCostAndUsage", "*"), *page_statements()),
            "Checker": checker,
            "ScheduleRole": role("scheduler.amazonaws.com", allow("lambda:InvokeFunction", arn("Checker"))),
            "Schedule": resource("AWS::Scheduler::Schedule", ScheduleExpression="rate(5 minutes)", FlexibleTimeWindow={"Mode": "OFF"},
                                 Target={"Arn": arn("Checker"), "RoleArn": arn("ScheduleRole"), "Input": json.dumps({"source": "schedule"}),
                                                                      "RetryPolicy": {"MaximumRetryAttempts": 0}}),
            "NoRetry": resource("AWS::Lambda::EventInvokeConfig", FunctionName=ref("Checker"), Qualifier="$LATEST", MaximumRetryAttempts=0),
            **workers(),
            **(existing() if with_existing else {}),
        },
        "Outputs": {"FunctionName": {"Value": ref("Checker")}, "WorkersName": {"Value": ref("Workers")}},
    }


def rendered(with_existing: bool = True) -> str:
    for source in (HANDLER, WORKERS_HANDLER):
        length = len(source.read_text())
        if length >= CONSOLE_CODE_LIMIT:
            raise ValueError(f"{source.relative_to(ROOT)} is {length} characters; the console takes fewer than {CONSOLE_CODE_LIMIT}")
    return json.dumps(template(with_existing), indent=1) + "\n"


def current() -> bool:
    return TEMPLATE.exists() and TEMPLATE.read_text() == rendered()


if __name__ == "__main__":
    match sys.argv[1:]:
        case []:
            TEMPLATE.write_text(rendered())
        case ["check"]:
            sys.exit(None if current() else "cloud/exit-watch.json is stale: python3 fund.py setup")
        case ["without-existing"]:
            print(rendered(with_existing=False), end="")
        case _:
            sys.exit(__doc__)

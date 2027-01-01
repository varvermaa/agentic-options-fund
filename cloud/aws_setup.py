#!/usr/bin/env python3
"""The AWS setup file of the exit watcher.

python3 fund.py setup         writes cloud/exit-watch.json from cloud/handler.py
python3 fund.py setup check   fails when that file is out of date
"""
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
HANDLER, TEMPLATE, SETTINGS = ROOT / "cloud/handler.py", ROOT / "cloud/exit-watch.json", ROOT / "cloud/settings.json"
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


def template() -> dict[str, Any]:
    log_group = resource("AWS::Logs::LogGroup", RetentionInDays=14) | {"DeletionPolicy": "Delete", "UpdateReplacePolicy": "Delete"}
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
            "Logs": log_group,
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
        },
        "Outputs": {"FunctionName": {"Value": ref("Checker")}},
    }


def rendered() -> str:
    length = len(HANDLER.read_text())
    if length >= CONSOLE_CODE_LIMIT:
        raise ValueError(f"cloud/handler.py is {length} characters; the console takes fewer than {CONSOLE_CODE_LIMIT}")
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

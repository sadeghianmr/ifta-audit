"""Reviewer link: opens the audit dashboard and hands out one-hour, read-only AWS console sessions.

The link first shows the dashboard, read from the evidence bucket (dashboard/dashboard.html), with
an "AWS console" button added to its header. That button leads to a menu of console pages.

Accounts on the new AWS sign-up experience can't give IAM users a console password,
so this follows AWS's "custom identity broker" pattern instead: assume a read-only
role, swap the temporary credentials for a sign-in token at the federation endpoint,
and redirect the browser to the console. Reviewers need no AWS account of their own.
"""
import hmac
import html
import json
import os
import re
import urllib.parse
import urllib.request

import boto3
from botocore.exceptions import ClientError

ROLE_ARN = os.environ["REVIEWER_ROLE_ARN"]
LINK_KEY = os.environ["REVIEWER_LINK_KEY"]
BUCKET = os.environ["IFTA_BUCKET"]
REGION = os.environ["AWS_REGION"]
FEDERATION = "https://signin.aws.amazon.com/federation"
DASHBOARD_KEY = os.environ.get("DASHBOARD_KEY", "dashboard/dashboard.html")
CONSOLE_BUTTON = "<!--AWS_CONSOLE_BUTTON-->"   # placeholder in the dashboard's header

CONSOLE = f"https://{REGION}.console.aws.amazon.com"
PAGES = {
    "pipeline": ("Step Functions", "pipeline runs, step by step", f"{CONSOLE}/states/home?region={REGION}#/statemachines"),
    "s3": ("S3", "evidence bucket: raw, bronze, silver and gold zones", f"https://s3.console.aws.amazon.com/s3/buckets/{BUCKET}?region={REGION}"),
    "glue": ("Glue", "catalogue tables and the two jobs", f"{CONSOLE}/glue/home?region={REGION}#/v2/data-catalog/tables"),
    "athena": ("Athena", "query editor; choose workgroup ifta-audit, then Saved queries", f"{CONSOLE}/athena/home?region={REGION}#/query-editor"),
    "lambda": ("Lambda", "ingest and extract functions", f"{CONSOLE}/lambda/home?region={REGION}#/functions"),
}


def handler(event, _context):
    params = event.get("queryStringParameters") or {}
    key = params.get("key", "")
    if not hmac.compare_digest(key, LINK_KEY):
        return _page(403, "<p>This link is not valid.</p>")

    go = params.get("go", "")
    if go == "":
        return _dashboard(key)              # the link opens the dashboard first
    page = PAGES.get(go)
    if page is None:                        # go=console (or anything unknown): the console menu
        return _page(200, _landing(key))

    home = f"https://{event['requestContext']['domainName']}/?key={key}&go=console"

    source_ip = event["requestContext"].get("http", {}).get("sourceIp", "unknown")
    link = _console_link(page[2], issuer=home, session_name=f"reviewer-{source_ip}")
    return {"statusCode": 302, "headers": {"Location": link, "Cache-Control": "no-store"}, "body": ""}


def _console_link(destination, issuer, session_name):
    # The session name shows up in CloudTrail, so every reviewer visit is traceable.
    session_name = re.sub(r"[^\w+=,.@-]", "-", session_name)[:64]
    creds = boto3.client("sts").assume_role(
        RoleArn=ROLE_ARN, RoleSessionName=session_name, DurationSeconds=3600
    )["Credentials"]
    session = json.dumps({
        "sessionId": creds["AccessKeyId"],
        "sessionKey": creds["SecretAccessKey"],
        "sessionToken": creds["SessionToken"],
    })
    query = urllib.parse.urlencode({"Action": "getSigninToken", "Session": session})
    with urllib.request.urlopen(f"{FEDERATION}?{query}", timeout=10) as response:
        token = json.load(response)["SigninToken"]
    return FEDERATION + "?" + urllib.parse.urlencode({
        "Action": "login", "Issuer": issuer, "Destination": destination, "SigninToken": token,
    })


def _dashboard(key):
    try:
        obj = boto3.client("s3").get_object(Bucket=BUCKET, Key=DASHBOARD_KEY)
    except ClientError:
        return _page(200, "<p>The dashboard has not been uploaded yet.</p>" + _landing(key))
    body = obj["Body"].read().decode("utf-8")
    button = f'<a class="btn" href="?key={html.escape(key)}&amp;go=console">AWS console &#8599;</a>'
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
        "body": body.replace(CONSOLE_BUTTON, button, 1),
    }


def _landing(key):
    dash = f'<li><a href="?key={html.escape(key)}">Dashboard</a> <span>the one-page audit briefing, stored in S3</span></li>'
    rows = dash + "".join(
        f'<li><a href="?key={html.escape(key)}&go={name}">{title}</a> <span>{html.escape(note)}</span></li>'
        for name, (title, note, _) in PAGES.items()
    )
    return f"""
<h1>ifta-audit: AWS workspace</h1>
<p>Each link below opens the AWS console in region us-east-2 (Ohio) with a <b>read-only</b> session
that lasts one hour. You can look at everything and run the saved Athena queries, but you can't
change or delete anything. When the session ends, come back to this page for a new one.</p>
<ul>{rows}</ul>
<p class="tip">Suggested path: Step Functions (a full run) &rarr; S3 (the four zones) &rarr; Athena, query
<i>1 audit priorities</i>.</p>
"""


def _page(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
        "body": f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>ifta-audit reviewer access</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:680px;margin:48px auto;padding:0 20px;color:#16191f}}
li{{margin:10px 0}}a{{font-weight:600;color:#0b5cad}}span,.tip{{color:#545b64}}</style></head>
<body>{body}</body></html>""",
    }

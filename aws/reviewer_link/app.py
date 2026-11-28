"""Reviewer link: opens the audit dashboard and hands out one-hour, read-only AWS console sessions.

The link first shows a start page: a notice that console sessions last one hour, a card that opens
the dashboard (read from the evidence bucket, dashboard/dashboard.html) and the console links. The
dashboard gets an "AWS console" button in its header that leads back to the start page.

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
REPO_URL = os.environ.get("REPO_URL", "https://github.com/sadeghianmr/ifta-audit")
CONSOLE_BUTTON = "<!--AWS_CONSOLE_BUTTON-->"   # placeholder in the dashboard's header

CONSOLE = f"https://{REGION}.console.aws.amazon.com"
PAGES = {
    "pipeline": ("Step Functions", "Pipeline runs, step by step, with the inputs and outputs of each step",
                 f"{CONSOLE}/states/home?region={REGION}#/statemachines"),
    "s3": ("S3", "The evidence bucket: raw, bronze, silver and gold zones, and the dashboard",
           f"https://s3.console.aws.amazon.com/s3/buckets/{BUCKET}?region={REGION}"),
    "athena": ("Athena", "Query editor: choose workgroup ifta-audit, then Saved queries",
               f"{CONSOLE}/athena/home?region={REGION}#/query-editor"),
    "glue": ("Glue", "The catalogue tables and the two jobs",
             f"{CONSOLE}/glue/home?region={REGION}#/v2/data-catalog/tables"),
    "lambda": ("Lambda", "The ingest, extract and reviewer-link functions",
               f"{CONSOLE}/lambda/home?region={REGION}#/functions"),
}


def handler(event, _context):
    params = event.get("queryStringParameters") or {}
    key = params.get("key", "")
    if not hmac.compare_digest(key, LINK_KEY):
        return _html(403, _doc("Link not valid", "", "<main><h2>This link is not valid.</h2></main>"))

    go = params.get("go", "")
    if go == "dashboard":
        return _dashboard(key)
    page = PAGES.get(go)
    if page is None:                        # no go (the link itself), or anything unknown: the start page
        return _html(200, _console_page(key))

    home = f"https://{event['requestContext']['domainName']}/?key={key}"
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


def _read_dashboard():
    try:
        return boto3.client("s3").get_object(Bucket=BUCKET, Key=DASHBOARD_KEY)["Body"].read().decode("utf-8")
    except ClientError:
        return None


def _dashboard(key):
    body = _read_dashboard()
    if body is None:
        return _html(200, _console_page(key, note="The dashboard has not been uploaded yet."))
    button = f'<a class="btn" href="?key={html.escape(key)}">AWS console &#8599;</a>'
    return _html(200, body.replace(CONSOLE_BUTTON, button, 1))


def _console_page(key, note=""):
    k = html.escape(key)
    dashboard = _read_dashboard() or ""
    fonts = "\n".join(re.findall(r"@font-face\s*\{[^}]*\}", dashboard))   # the dashboard's own fonts
    cards = "".join(
        f'<a class="card" href="?key={k}&amp;go={name}" target="_blank" rel="noopener">'
        f'<h3>{html.escape(title)}</h3><p>{html.escape(desc)}</p><span class="open">Open &#8599;</span></a>'
        for name, (title, desc, _) in PAGES.items()
    )
    actions = (f'<a class="btn pri" href="?key={k}&amp;go=dashboard">Dashboard</a>'
               f'<a class="btn" href="{html.escape(REPO_URL)}" target="_blank" rel="noopener">GitHub &#8599;</a>')
    note_html = f'<p class="warn">{html.escape(note)}</p>' if note else ""
    main = f"""<main>{note_html}
<div class="notice" role="note">
  <div class="badge">1 h</div>
  <div>
    <h2>Each console visit lasts one hour</h2>
    <p>The links below open the AWS console with a <b>read-only</b> session. You can look at everything
    and run the saved Athena queries, but you can't change or delete anything.</p>
    <ol>
      <li>Click a page below. The AWS console opens in a new tab, signed in for <b>one hour</b>.</li>
      <li>When the hour is up, the console signs you out.</li>
      <li>For another hour, copy this page's address (or the link in the email) into a <b>new private
      window</b> and open it again. You can do this as often as you like.</li>
      <li>The dashboard below has no time limit.</li>
    </ol>
  </div>
</div>
<h2 class="sec">Start with the dashboard</h2>
<a class="hero" href="?key={k}&amp;go=dashboard">
  <div><h3>Audit briefing dashboard</h3>
  <p>One page: the 3 cases to audit first, the money at stake and how far the data can be trusted.
  Stored in S3 in this account. It has no time limit and a short guided tour.</p></div>
  <span class="go">Open the dashboard &rarr;</span>
</a>
<h2 class="sec">Open the AWS console</h2>
<div class="grid">{cards}</div>
<p class="tip"><b>Suggested path:</b> Step Functions (a full run) &rarr; S3 (the four zones) &rarr; Athena,
saved query <i>1 audit priorities</i>.</p>
</main>
<footer>Region us-east-2 (Ohio) &middot; read-only role <code>ifta-audit-reviewer-role</code> &middot;
every visit is logged in AWS CloudTrail &middot; code: <a href="{html.escape(REPO_URL)}" target="_blank" rel="noopener">{html.escape(REPO_URL.split('://')[-1])}</a></footer>"""
    return _doc("AWS workspace", actions, main, fonts)


CSS = """
:root { --teal: #0F7FA8; --teal-d: #0A6585; --tint: #E3F1F5; --amber: #F2A541; --amber-t: #FDF0DB;
  --ink: #1A1A1A; --muted: #55636A; --line: #D5E3E7; --bg: #F6F8F9; --card: #FFFFFF;
  --head: Rockwell, "Dash Slab", Georgia, serif;
  --body: Calibri, "Dash Sans", "Segoe UI", -apple-system, BlinkMacSystemFont, "Helvetica Neue", Arial, sans-serif; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 17px/1.45 var(--body); }
h1, h2, h3 { font-family: var(--head); font-weight: 400; margin: 0; }
a { color: var(--teal-d); }
header.top { position: sticky; top: 0; z-index: 2; background: var(--teal-d); color: #fff; box-shadow: 0 2px 8px rgba(0,0,0,.15); }
.top-inner { max-width: 1100px; margin: 0 auto; padding: 9px 18px; display: flex; align-items: center; gap: 18px; flex-wrap: wrap; }
.brand h1 { font-size: 22px; letter-spacing: .3px; }
.brand .sub { font-size: 13px; opacity: .85; }
.actions { margin-left: auto; display: flex; gap: 8px; flex-wrap: wrap; }
.btn { border: 1.5px solid rgba(255,255,255,.7); color: #fff; border-radius: 18px; padding: 6px 14px; font-size: 15px; text-decoration: none; }
.btn:hover { background: rgba(255,255,255,.15); }
.btn.pri { background: #fff; color: var(--teal-d); border-color: #fff; font-weight: 700; }
main { max-width: 1100px; margin: 0 auto; padding: 22px 18px 34px; }
.warn { background: #fff; border: 1.5px solid var(--line); border-radius: 10px; padding: 10px 14px; }
.notice { display: flex; gap: 20px; align-items: flex-start; background: var(--amber-t); border: 2px solid var(--amber);
  border-radius: 14px; padding: 20px 24px; }
.notice .badge { flex: none; width: 68px; height: 68px; border-radius: 50%; background: var(--amber);
  display: flex; align-items: center; justify-content: center; font: 700 22px/1 var(--body); }
.notice h2 { font-size: 30px; margin-bottom: 6px; }
.notice p { margin: 0; }
.notice ol { margin: 10px 0 0; padding-left: 22px; }
.notice li { margin: 6px 0; }
.sec { font-size: 22px; color: var(--teal-d); margin: 28px 0 12px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; }
.card { display: flex; flex-direction: column; background: var(--card); border: 1.5px solid var(--line); border-radius: 14px; padding: 16px;
  color: var(--ink); text-decoration: none; transition: border-color .15s, box-shadow .15s; }
.card:hover { border-color: var(--teal); box-shadow: 0 2px 10px rgba(10,101,133,.15); }
.card h3 { font-size: 21px; color: var(--teal-d); }
.card p { flex: 1; margin: 6px 0 12px; color: var(--muted); font-size: 15px; }
.card .open { font-weight: 700; color: var(--teal); }
.tip { color: var(--muted); margin-top: 18px; }
.hero { display: flex; align-items: center; gap: 24px; flex-wrap: wrap; background: var(--teal-d); color: #fff;
  border-radius: 14px; padding: 20px 24px; text-decoration: none; box-shadow: 0 2px 10px rgba(10,101,133,.25); }
.hero:hover { background: var(--teal); }
.hero > div { flex: 1 1 420px; }
.hero h3 { font-size: 26px; }
.hero p { margin: 6px 0 0; opacity: .92; }
.hero .go { flex: none; background: #fff; color: var(--teal-d); font-weight: 700; border-radius: 20px; padding: 9px 18px; }
footer { max-width: 1100px; margin: 0 auto; padding: 14px 18px 40px; color: var(--muted); font-size: 14px; border-top: 1px solid var(--line); }
"""


def _doc(title, actions, main, fonts=""):
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>IFTA audit: {html.escape(title)}</title>
<style>{fonts}{CSS}</style></head><body>
<header class="top"><div class="top-inner">
  <div class="brand"><h1>IFTA audit &middot; {html.escape(title)}</h1><div class="sub">Read-only access for the review panel</div></div>
  <div class="actions">{actions}</div>
</div></header>
{main}
</body></html>"""


def _html(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
        "body": body,
    }

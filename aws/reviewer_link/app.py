"""Reviewer link: opens the audit dashboard, records reviewer decisions and hands out one-hour,
read-only AWS console sessions.

The link first shows a start page: a notice that console sessions last one hour, a card that opens
the dashboard (read from the evidence bucket, dashboard/dashboard.html) and the console links. The
dashboard gets an "AWS console" button in its header that leads back to the start page.

Accounts on the new AWS sign-up experience can't give IAM users a console password,
so this follows AWS's "custom identity broker" pattern instead: assume a read-only
role, swap the temporary credentials for a sign-in token at the federation endpoint,
and redirect the browser to the console. Reviewers need no AWS account of their own.

Review decisions (go=review): the dashboard posts each decision (confirm or dismiss a flag, confirm or
correct a value, undo) here. Each one is written once to s3://<bucket>/review/decisions/, one JSON
file per decision, never overwritten or deleted, with the time it arrived and the caller's IP. The
pipeline applies them on its next run; GET returns them so every reviewer sees the same log.
"""
import base64
import hmac
import html
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, ParamValidationError

ROLE_ARN = os.environ["REVIEWER_ROLE_ARN"]
LINK_KEY = os.environ["REVIEWER_LINK_KEY"]
BUCKET = os.environ["IFTA_BUCKET"]
REGION = os.environ["AWS_REGION"]
FEDERATION = "https://signin.aws.amazon.com/federation"
DASHBOARD_KEY = os.environ.get("DASHBOARD_KEY", "dashboard/dashboard.html")
REPO_URL = os.environ.get("REPO_URL", "https://github.com/sadeghianmr/ifta-audit")
CONSOLE_BUTTON = "<!--AWS_CONSOLE_BUTTON-->"   # placeholder in the dashboard's header
REVIEW_API = "<!--REVIEW_API-->"               # placeholder in the dashboard's <head>
REVIEW_PREFIX = "review/decisions/"
REVIEW_ACTIONS = {"confirm_flag", "dismiss_flag", "correct_value", "confirm_value", "undo", "reset"}
REVIEW_FIELDS = ["id", "ts", "reviewer", "action", "record_id", "field", "flag_id", "code", "old_value", "new_value",
                 "source", "reason", "ref", "run_id"]
MAX_DECISIONS = 5000
DOCS_PREFIX = "dashboard/docs/"                  # uploaded by scripts/publish.sh

# The submission's documents, grouped for reviewers: (category, [(id, title, note, file)])
DOCS = [
    ("Presentation and briefing", [
        ("slides", "Presentation slides", "24 slides, as PDF", "ifta-audit_slides.pdf"),
        ("d7", "7 · Executive briefing", "1 page: findings, observations, actions", "7_executive_briefing.pdf"),
    ]),
    ("How it was built", [
        ("d1", "1 · Solution architecture", "Diagram, components, data flow, scaling", "1_solution_architecture.pdf"),
        ("d2", "2 · Implementation", "Folders, pipeline steps, where to find each part", "2_implementation.pdf"),
    ]),
    ("The data", [
        ("d3", "3 · Data quality assessment", "Issues, handling, assumptions, limits", "3_data_quality_assessment.pdf"),
        ("d4", "4 · ML-ready dataset", "Schema, lineage, confidence scoring", "4_ml_ready_dataset.pdf"),
        ("d5", "5 · Feature engineering", "Features and why they matter for IFTA", "5_feature_engineering.pdf"),
    ]),
    ("Results", [
        ("d6", "6 · Analytics and ML results", "Methods, findings, recommendations", "6_analytics_ml_results.pdf"),
        ("d8", "8 · Audit prioritization", "The three cases to audit first, and why", "8_audit_prioritization.pdf"),
    ]),
]
DOC_FILES = {i: (t, f) for _, items in DOCS for i, t, _, f in items}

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
    if go == "review":
        return _review(event)
    if go == "dashboard":
        return _dashboard(key)
    if go == "doc" and params.get("id") in DOC_FILES:
        return _document(params["id"], download=params.get("dl") == "1")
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


def _document(doc_id, download=False):
    """Redirect to a short-lived S3 link, so the PDF opens straight from the bucket."""
    _, name = DOC_FILES[doc_id]
    s3 = boto3.client("s3", region_name=REGION, config=Config(signature_version="s3v4"))
    url = s3.generate_presigned_url("get_object", ExpiresIn=3600, Params={
        "Bucket": BUCKET, "Key": DOCS_PREFIX + name, "ResponseContentType": "application/pdf",
        "ResponseContentDisposition": f'{"attachment" if download else "inline"}; filename="{name}"'})
    return {"statusCode": 302, "headers": {"Location": url, "Cache-Control": "no-store"}, "body": ""}


def _dashboard(key):
    body = _read_dashboard()
    if body is None:
        return _html(200, _console_page(key, note="The dashboard has not been uploaded yet."))
    k = html.escape(key)
    button = f'<a class="btn" href="?key={k}">AWS console and documents</a>'
    api = f"<script>window.REVIEW_API = {json.dumps('?key=' + key + '&go=review')};</script>"
    return _html(200, body.replace(CONSOLE_BUTTON, button, 1).replace(REVIEW_API, api, 1))


def _review(event):
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    s3 = boto3.client("s3")
    if method == "GET":
        keys = []
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=REVIEW_PREFIX):
            keys += [o["Key"] for o in page.get("Contents", []) if o["Key"].endswith(".json")]
        decisions = [json.loads(s3.get_object(Bucket=BUCKET, Key=k)["Body"].read()) for k in sorted(keys)[-MAX_DECISIONS:]]
        return _json(200, {"decisions": decisions})
    if method != "POST":
        return _json(405, {"error": "use GET or POST"})

    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    if len(body) > 20_000:
        return _json(413, {"error": "decision too large"})
    try:
        d = json.loads(body)
    except ValueError:
        return _json(400, {"error": "not JSON"})
    problem = _check_decision(d)
    if problem:
        return _json(400, {"error": problem})

    clean = {k: d.get(k) for k in REVIEW_FIELDS if d.get(k) is not None}
    now = datetime.now(timezone.utc)
    clean["received_at"] = now.isoformat(timespec="seconds")
    clean["source_ip"] = event.get("requestContext", {}).get("http", {}).get("sourceIp", "unknown")
    run = re.sub(r"[^\w-]", "", str(d.get("run_id") or "unknown"))[:40]
    key = f"{REVIEW_PREFIX}run={run}/{now:%Y%m%dT%H%M%S}_{d['id']}.json"
    data = json.dumps(clean, ensure_ascii=False).encode("utf-8")
    try:   # write once: S3 refuses to replace an object that already exists
        s3.put_object(Bucket=BUCKET, Key=key, Body=data, ContentType="application/json", IfNoneMatch="*")
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in ("PreconditionFailed", "ConditionalRequestConflict"):
            raise
    except ParamValidationError:   # an older boto3 without conditional writes: the key is unique per decision anyway
        s3.put_object(Bucket=BUCKET, Key=key, Body=data, ContentType="application/json")
    return _json(201, {"ok": True, "key": key})


def _check_decision(d):
    if not isinstance(d, dict):
        return "a decision is a JSON object"
    if d.get("action") not in REVIEW_ACTIONS:
        return "unknown action"
    if not re.fullmatch(r"[\w-]{8,64}", str(d.get("id") or "")):
        return "missing or bad id"
    try:
        datetime.fromisoformat(str(d.get("ts")).replace("Z", "+00:00"))
    except ValueError:
        return "missing or bad ts"
    if not str(d.get("reviewer") or "").strip():
        return "who decided is required"
    if d["action"] in ("dismiss_flag", "correct_value", "reset") and not str(d.get("reason") or "").strip():
        return "a reason is required"
    if d["action"] in ("confirm_flag", "dismiss_flag") and not d.get("flag_id"):
        return "flag_id is required"
    if d["action"] in ("correct_value", "confirm_value") and not (d.get("record_id") and d.get("field")):
        return "record_id and field are required"
    if d["action"] == "undo" and not d.get("ref"):
        return "ref is required"
    if any(len(str(d.get(k) or "")) > 2000 for k in REVIEW_FIELDS):
        return "a value is too long"
    return None


def _json(status, obj):
    return {"statusCode": status, "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
            "body": json.dumps(obj)}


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
    docs = "".join(
        f'<div class="cat"><h3>{html.escape(cat)}</h3>' + "".join(
            f'<button class="doc" data-id="{i}" data-title="{html.escape(t)}"><b>{html.escape(t)}</b>'
            f'<span>{html.escape(n)}</span></button>' for i, t, n, _ in items) + '</div>'
        for cat, items in DOCS)
    main = f"""<main>{note_html}
<div class="notice" role="note">
  <div class="badge">1 h</div>
  <div>
    <h2>Each console visit lasts one hour</h2>
    <p>The links below open the AWS console with a <b>read-only</b> session. You can look at everything
    and run the saved Athena queries, but you can't change or delete anything.</p>
    <ol>
      <li>Click a page below. The console opens in a new tab, signed in for <b>one hour</b>.</li>
      <li>When the hour is up, the console signs you out.</li>
      <li>For another hour, copy this page's address (or the link in the email) into a <b>new private
      window</b> and open it again. You can do this as often as you like.</li>
      <li>The dashboard and the documents below have no time limit.</li>
    </ol>
  </div>
</div>
<h2 class="sec">Open the AWS console</h2>
<div class="grid">{cards}</div>
<p class="tip"><b>Suggested path:</b> Step Functions (a full run) &rarr; S3 (the four zones) &rarr; Athena,
saved query <i>1 audit priorities</i>.</p>
<h2 class="sec">The dashboard</h2>
<a class="hero" href="?key={k}&amp;go=dashboard">
  <div><h3>Audit briefing dashboard</h3>
  <p>One page: the 3 cases to audit first, the money at stake and how far the data can be trusted.
  Stored in S3 in this account. It has no time limit and a short guided tour.</p></div>
  <span class="go">Open the dashboard &rarr;</span>
</a>
<h2 class="sec">Documents</h2>
<p class="lead">Every deliverable as a short PDF, grouped by topic. Click one to read it here; no time limit.</p>
<div class="docs">{docs}</div>
</main>
<div id="viewer" role="dialog" aria-modal="true" aria-label="Document"><div class="vbox">
  <div class="vbar"><b id="vtitle"></b><span class="vsp"></span>
    <a id="vnew" target="_blank" rel="noopener">Open in new tab &#8599;</a><a id="vdl">Download</a>
    <button id="vx" aria-label="Close">&#10005;</button></div>
  <iframe id="vframe" title="Document"></iframe>
</div></div>
<script>
const K = {json.dumps(key)};
const V = document.getElementById('viewer'), F = document.getElementById('vframe');
function openDoc(id, title) {{
  const u = '?key=' + encodeURIComponent(K) + '&go=doc&id=' + id;
  document.getElementById('vtitle').textContent = title;
  document.getElementById('vnew').href = u; document.getElementById('vdl').href = u + '&dl=1';
  F.src = u; V.classList.add('open'); document.body.style.overflow = 'hidden';
}}
function closeDoc() {{ V.classList.remove('open'); F.src = 'about:blank'; document.body.style.overflow = ''; }}
document.querySelectorAll('.doc').forEach(b => b.addEventListener('click', () => openDoc(b.dataset.id, b.dataset.title)));
document.getElementById('vx').addEventListener('click', closeDoc);
V.addEventListener('click', e => {{ if (e.target === V) closeDoc(); }});
document.addEventListener('keydown', e => {{ if (e.key === 'Escape') closeDoc(); }});
</script>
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
.lead { margin: -4px 0 12px; color: var(--muted); }
.docs { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; }
.cat { background: var(--card); border: 1.5px solid var(--line); border-radius: 14px; padding: 14px 14px 10px; }
.cat h3 { font-size: 18px; color: var(--teal-d); margin-bottom: 8px; }
.doc { display: block; width: 100%; text-align: left; background: #F2F8FA; border: 1px solid var(--line); border-radius: 10px;
  padding: 9px 12px; margin: 0 0 8px; cursor: pointer; font: inherit; color: var(--ink); }
.doc:hover { border-color: var(--teal); background: var(--tint); }
.doc b { display: block; font-size: 16px; } .doc span { display: block; font-size: 13.5px; color: var(--muted); }
#viewer { position: fixed; inset: 0; z-index: 50; background: rgba(10,30,40,.55); display: none; padding: 24px; }
#viewer.open { display: block; }
.vbox { background: #fff; border-radius: 14px; height: 100%; max-width: 1100px; margin: 0 auto; display: flex; flex-direction: column; overflow: hidden; }
.vbar { display: flex; align-items: center; gap: 14px; padding: 10px 16px; background: var(--teal-d); color: #fff; }
.vbar b { font-family: var(--head); font-weight: 400; font-size: 19px; } .vsp { flex: 1; }
.vbar a { color: #fff; font-size: 15px; border: 1.5px solid rgba(255,255,255,.7); border-radius: 18px; padding: 4px 12px; text-decoration: none; }
#vx { background: none; border: 0; color: #fff; font-size: 20px; cursor: pointer; }
#vframe { flex: 1; border: 0; width: 100%; }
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

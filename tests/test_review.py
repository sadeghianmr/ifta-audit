"""Reviewer decisions: the log replay, how silver applies corrections, and the reviewer-link endpoint."""
import importlib
import json
import os
import sys
from pathlib import Path

import pytest

from ifta_audit.review_log import replay
from ifta_audit.silver.model import FieldValue, Flag
from ifta_audit.silver.review import READ_FLAGS, apply_review_decisions


def d(i, ts, action, **kw):
    return {"id": f"decision-{i:03d}", "ts": f"2026-12-06T10:{ts:02d}:00Z", "action": action, "reviewer": "Mo",
            "reason": "checked the image", **kw}


def test_latest_decision_wins_and_undo_cancels():
    log = replay([
        d(1, 1, "dismiss_flag", flag_id="A"),
        d(2, 2, "confirm_flag", flag_id="A"),
        d(3, 3, "dismiss_flag", flag_id="B"),
        d(4, 4, "undo", ref="decision-003"),
    ])
    assert log.flag_status("A") == "confirmed"
    assert log.flag_status("B") is None
    assert log.dismissed() == set()


def test_reset_cancels_everything_before_it_and_bad_entries_are_ignored():
    log = replay([
        d(1, 1, "dismiss_flag", flag_id="A"),
        d(2, 2, "reset"),
        d(3, 3, "dismiss_flag", flag_id="C"),
        {**d(4, 4, "dismiss_flag", flag_id="D"), "reason": ""},   # a dismissal needs a reason
        d(3, 5, "dismiss_flag", flag_id="E"),                      # same id twice: the first one counts
    ])
    assert log.dismissed() == {"C"}


def test_a_correction_goes_into_the_record_and_keeps_the_original_reading():
    txn = {"transaction_id": "r10", "doc_id": "fuel_invoices#img10", "txn_date": None, "litres": 46.4}
    fv = FieldValue("r10", "txn_date", "2016- 33 16", "2016- 33 16", 74.4, "fuel_invoices#img10", "p1", "expense")
    log = replay([d(1, 1, "correct_value", record_id="r10", field="txn_date", old_value="2016- 33 16",
                    new_value="2016-03-16")])
    fields = [fv]
    flags, reviewed = apply_review_decisions(log, [], [txn], fields)
    assert txn["txn_date"] == "2016-03-16"
    assert fv.raw_text == "2016- 33 16" and fv.value == "2016- 33 16"      # the reading is kept
    assert fv.resolved_value == "2016-03-16" and fv.confidence == 100.0
    assert "decision-001" in fv.resolution_rule
    assert reviewed == {"r10": {"txn_date"}}
    assert [f.code for f in flags] == ["REVIEWER_CORRECTION"]
    assert "DATE_UNPARSEABLE" in READ_FLAGS


def test_a_numeric_correction_is_stored_as_a_number():
    trip = {"trip_id": "t1", "doc_id": "distance_log_2#p2", "km_bc": 200.0}
    log = replay([d(1, 1, "correct_value", record_id="t1", field="km_bc", new_value="680")])
    flags, _ = apply_review_decisions(log, [trip], [], [])
    assert trip["km_bc"] == 680.0
    assert isinstance(flags[0], Flag)


# ---------- the reviewer-link endpoint, with a stand-in for S3 ----------

class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType=None, IfNoneMatch=None):
        if IfNoneMatch == "*" and Key in self.objects:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        self.objects[Key] = Body

    def get_object(self, Bucket, Key):
        import io
        return {"Body": io.BytesIO(self.objects[Key])}

    def get_paginator(self, _name):
        s3 = self

        class P:
            def paginate(self, Bucket, Prefix):
                yield {"Contents": [{"Key": k} for k in s3.objects if k.startswith(Prefix)]}
        return P()


@pytest.fixture
def app(monkeypatch):
    os.environ.update({"REVIEWER_ROLE_ARN": "arn:aws:iam::1:role/r", "REVIEWER_LINK_KEY": "k" * 36,
                       "IFTA_BUCKET": "bucket", "AWS_REGION": "us-east-2"})
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "aws" / "reviewer_link"))
    mod = importlib.import_module("app")
    fake = FakeS3()
    monkeypatch.setattr(mod.boto3, "client", lambda *a, **k: fake)
    return mod, fake


def call(mod, method, body=None, key="k" * 36):
    return mod.handler({"queryStringParameters": {"key": key, "go": "review"}, "body": body,
                        "requestContext": {"http": {"method": method, "sourceIp": "203.0.113.9"}}}, None)


def test_endpoint_writes_each_decision_once_and_returns_the_log(app):
    mod, fake = app
    decision = d(1, 1, "dismiss_flag", flag_id="A", run_id="20261128T044315Z")
    assert call(mod, "POST", json.dumps(decision))["statusCode"] == 201
    assert len(fake.objects) == 1
    key, = fake.objects
    assert key.startswith("review/decisions/run=20261128T044315Z/") and key.endswith("_decision-001.json")
    stored = json.loads(fake.objects[key])
    assert stored["source_ip"] == "203.0.113.9" and stored["received_at"]
    got = json.loads(call(mod, "GET")["body"])["decisions"]
    assert [x["id"] for x in got] == ["decision-001"]


def test_endpoint_refuses_bad_decisions_and_bad_keys(app):
    mod, fake = app
    assert call(mod, "POST", json.dumps({**d(1, 1, "dismiss_flag", flag_id="A"), "reason": ""}))["statusCode"] == 400
    assert call(mod, "POST", json.dumps(d(2, 1, "delete_everything")))["statusCode"] == 400
    assert call(mod, "POST", "not json")["statusCode"] == 400
    assert call(mod, "GET", key="wrong")["statusCode"] == 403
    assert fake.objects == {}


def test_a_number_field_corrected_to_text_is_ignored():
    trip = {"trip_id": "t1", "doc_id": "distance_log_2#p2", "km_bc": 200.0}
    log = replay([d(1, 1, "correct_value", record_id="t1", field="km_bc", new_value="abc")])
    flags, reviewed = apply_review_decisions(log, [trip], [], [])
    assert trip["km_bc"] == 200.0 and flags == [] and reviewed == {}

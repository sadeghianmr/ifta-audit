"""Reviewer decisions: read the append-only log and replay it into the decisions in force.

A reviewer confirms or dismisses a flag, or confirms or corrects a value. Each decision is one
JSON object, written once and never changed (review/decisions/ in S3, behind the reviewer link;
an export from the dashboard can go in data/review/ in local mode). An undo is a new decision
that points at the one it cancels; a reset cancels everything before it.

The pipeline applies the decisions in force on every run:
  silver  corrected values replace the reading (the original stays in bronze and in raw_text),
          confirmed and corrected fields count as fully read, and each correction adds a
          REVIEWER_CORRECTION context flag so the change shows in the lineage
  gold    dismissed business flags no longer count towards risk or case scores; every flag keeps
          its review_status, and the log and a per-rule scorecard are written as gold tables

Record and flag ids are stable between runs, so a decision made on one run applies to the next.
The dashboard replays the same log in the browser (analysis/review_engine.js).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from .storage import Store

PREFIX = "review/"
ACTIONS = {"confirm_flag", "dismiss_flag", "correct_value", "confirm_value", "undo", "reset"}
NEEDS_REASON = {"dismiss_flag", "correct_value", "reset"}


@dataclass
class Decisions:
    log: list[dict] = field(default_factory=list)               # every valid decision, oldest first
    flags: dict[str, dict] = field(default_factory=dict)        # flag_id -> decision in force
    values: dict[tuple[str, str], dict] = field(default_factory=dict)   # (record_id, field) -> decision
    undone: set[str] = field(default_factory=set)

    def flag_status(self, flag_id: str) -> str | None:
        d = self.flags.get(flag_id)
        return None if d is None else ("confirmed" if d["action"] == "confirm_flag" else "dismissed")

    def dismissed(self) -> set[str]:
        return {k for k, d in self.flags.items() if d["action"] == "dismiss_flag"}


def valid(d: dict) -> bool:
    if not isinstance(d, dict) or d.get("action") not in ACTIONS or not d.get("id") or not d.get("ts"):
        return False
    if d["action"] in NEEDS_REASON and not str(d.get("reason") or "").strip():
        return False
    if d["action"] in ("confirm_flag", "dismiss_flag") and not d.get("flag_id"):
        return False
    if d["action"] in ("correct_value", "confirm_value") and not (d.get("record_id") and d.get("field")):
        return False
    return d["action"] not in ("undo",) or bool(d.get("ref"))


def replay(decisions: list[dict]) -> Decisions:
    seen, log = set(), []
    for d in decisions:
        if valid(d) and d["id"] not in seen:
            seen.add(d["id"])
            log.append(d)
    log.sort(key=lambda d: d["ts"])
    out = Decisions(log=log)
    for i, d in enumerate(log):
        if d["action"] == "undo":
            out.undone.add(d["ref"])
        elif d["action"] == "reset":
            out.undone.update(p["id"] for p in log[:i])
    for d in log:
        if d["id"] in out.undone or d["action"] in ("undo", "reset"):
            continue
        if d["action"] in ("confirm_flag", "dismiss_flag"):
            out.flags[d["flag_id"]] = d
        else:
            out.values[(d["record_id"], d["field"])] = d
    return out


def load(store: Store) -> Decisions:
    """Every decision file under review/: one JSON object per .json file, one per line in .jsonl."""
    raw = []
    for key in store.list_keys(PREFIX):
        text = store.read_bytes(key).decode("utf-8")
        if key.endswith(".jsonl"):
            raw += [json.loads(line) for line in text.splitlines() if line.strip()]
        elif key.endswith(".json"):
            obj = json.loads(text)
            raw += obj if isinstance(obj, list) else [obj]
    return replay(raw)

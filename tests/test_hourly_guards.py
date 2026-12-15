"""Regression tests for the hourly job's duplicate-send guards.

The bug these lock down: Gmail search without `-in:sent` returns our OWN
outgoing replies, which then look like new inbound mail and get answered again.
"""

from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

spec = importlib.util.spec_from_file_location(
    "hourly_scan", ROOT / "scripts" / "ops" / "hourly_scan.py")
hourly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hourly)


def test_norm_subj_strips_reply_prefixes():
    assert hourly._norm_subj("Re: Hello") == "hello"
    assert hourly._norm_subj("RE: Fwd: Hello ") == "hello"
    assert hourly._norm_subj("Hello") == "hello"


def test_already_replied_same_thread(conn):
    conn.execute(
        "INSERT INTO send_ledger(sent_at,to_addr,thread_id,gmail_message_id,subject,body_hash)"
        " VALUES (?,?,?,?,?,?)",
        (time.time(), "cai@goodwinrecruiting.com", "t1", "", 
         "Re: Lead Product Engineer opportunity", "h1"))
    assert hourly.already_replied(
        conn, "cai@goodwinrecruiting.com", "Lead Product Engineer opportunity")


def test_already_replied_within_cooldown(conn):
    conn.execute(
        "INSERT INTO send_ledger(sent_at,to_addr,thread_id,gmail_message_id,subject,body_hash)"
        " VALUES (?,?,?,?,?,?)",
        (time.time(), "a@b.com", "t1", "", "Re: Different subject", "h2"))
    # Different subject, but same person inside the cooldown window.
    assert hourly.already_replied(conn, "a@b.com", "Brand new topic")


def test_allows_new_person(conn):
    assert hourly.already_replied(conn, "nobody@new.com", "Hello") == ""


def test_allows_same_person_after_cooldown(conn):
    old = time.time() - 30 * 3600
    conn.execute(
        "INSERT INTO send_ledger(sent_at,to_addr,thread_id,gmail_message_id,subject,body_hash)"
        " VALUES (?,?,?,?,?,?)",
        (old, "a@b.com", "t1", "", "Re: Old subject", "h3"))
    assert hourly.already_replied(conn, "a@b.com", "New subject") == ""


def test_search_query_excludes_sent_and_drafts():
    """The scraping URL must never include Sent/Drafts/own mail."""
    src = (ROOT / "scripts" / "ops" / "hourly_scan.py").read_text()
    assert "-in%3Asent" in src, "hourly search must exclude Sent"
    assert "-in%3Adrafts" in src, "hourly search must exclude Drafts"

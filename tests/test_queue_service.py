import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.models.audit import AuditLog
from app.models.queue import QueueEntry
from app.services import queue
from app.services.errors import InvalidTransition, NotFound


# Wrapper passing default name and entries to add_entry
def add(session, user, name="Asha", **kw):
    return queue.add_entry(
        session,
        user_id=user.id,
        request_id=kw.pop("request_id", str(uuid.uuid4())),
        name=name,
        **kw,
    )


# Helper: get audit rows ordered by id
def audit_rows(session):
    return list(session.scalars(select(AuditLog).order_by(AuditLog.id)))


# add_entry


# Increment tokens per day
# New day new tokens
def test_tokens_increment_per_day(session, user, now):
    assert add(session, user).token_no == 1
    assert add(session, user).token_no == 2
    now["t"] += timedelta(days=1)
    assert add(session, user).token_no == 1


def test_add_trims_name_and_rejects_blank(session, user, now):
    assert add(session, user, name="  Asha  ").name == "Asha"
    with pytest.raises(ValueError):
        add(session, user, name="   ")


# Check for double submit
# Two same submits have same id, and queue only has one entry
def test_double_submit_returns_same_entry(session, user, now):
    rid = str(uuid.uuid4())
    a = add(session, user, request_id=rid)
    b = add(session, user, request_id=rid)
    assert a.id == b.id
    assert session.scalar(select(func.count()).select_from(QueueEntry)) == 1
    assert len(audit_rows(session)) == 1


# Concurrent duplicate submissions
def test_concurrent_duplicate_submission(session_factory, user):
    request_id = str(uuid.uuid4())

    def work():
        with session_factory() as s:
            return queue.add_entry(
                s,
                user_id=user.id,
                request_id=request_id,
                name="Asha",
            )

    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(lambda _: work(), range(2)))

    assert results[0].id == results[1].id


# Revision numbers correctly  (for synchronisation)
def test_add_bumps_rev_strictly(session, user, now):
    revs = [add(session, user).rev for _ in range(3)]
    assert revs == sorted(set(revs))


def test_blank_name_creates_nothing(session, user):
    with pytest.raises(ValueError):
        add(session, user, name="   ")

    assert session.scalar(select(func.count()).select_from(QueueEntry)) == 0

    assert len(audit_rows(session)) == 0


# Ensure add queue_entry creates an audit record
def test_add_writes_audit(session, user, now):
    e = add(session, user, name="Asha")
    (row,) = audit_rows(session)
    assert (row.entity, row.entity_id, row.action) == ("queue_entry", e.id, "create")
    assert row.user_id == user.id
    assert row.before_json is None
    assert json.loads(row.after_json)["name"] == "Asha"


# Create workers, who in their seperate sessions add a en entry to the queue
# Ensure all of them get different token numbers
def test_concurrent_adds_get_unique_tokens(session_factory, user, now):
    def work(i):
        with session_factory() as s:
            return add(s, user, name=f"P{i}").token_no

    with ThreadPoolExecutor(8) as ex:
        tokens = list(ex.map(work, range(20)))
    assert sorted(tokens) == list(range(1, 21))


# List_waiting


# If cancelled or completed, tasks no longer in waiting_queue
def test_list_waiting_filters_and_orders(session, user, now):
    a, b, c = (add(session, user, name=n) for n in "ABC")
    queue.mark_completed(session, entry_id=a.id, user_id=user.id)
    queue.cancel(session, entry_id=c.id, user_id=user.id)
    assert [e.id for e in queue.list_waiting(session)] == [b.id]


# Only today's waiting patients in queue
def test_list_waiting_only_today(session, user, now):
    add(session, user)
    now["t"] += timedelta(days=1)
    assert queue.list_waiting(session) == []


# mark_completed / cancel


# Mark_completed time is correct and rev_no updates
def test_mark_completed(session, user, now):
    e = add(session, user)
    rev_before = e.rev
    now["t"] += timedelta(minutes=30)
    done = queue.mark_completed(session, entry_id=e.id, user_id=user.id)
    assert done.status == "completed"
    assert done.completed_at == now["t"]
    assert done.rev > rev_before
    last = audit_rows(session)[-1]
    assert last.action == "complete"
    assert json.loads(last.before_json)["status"] == "waiting"
    assert json.loads(last.after_json)["status"] == "completed"


# No completed time for cancelled + status update
def test_cancel(session, user, now):
    e = add(session, user)
    c = queue.cancel(session, entry_id=e.id, user_id=user.id)
    assert c.status == "cancelled"
    assert c.completed_at is None
    assert audit_rows(session)[-1].action == "cancel"


def test_repeat_transition_is_noop(session, user, now):
    e = add(session, user)
    first = queue.mark_completed(session, entry_id=e.id, user_id=user.id)
    rev, n_audit = first.rev, len(audit_rows(session))
    again = queue.mark_completed(session, entry_id=e.id, user_id=user.id)
    assert again.rev == rev
    assert len(audit_rows(session)) == n_audit


def test_cannot_cross_terminal_states(session, user, now):
    a, b = add(session, user), add(session, user)
    queue.mark_completed(session, entry_id=a.id, user_id=user.id)
    queue.cancel(session, entry_id=b.id, user_id=user.id)
    with pytest.raises(InvalidTransition):
        queue.cancel(session, entry_id=a.id, user_id=user.id)
    with pytest.raises(InvalidTransition):
        queue.mark_completed(session, entry_id=b.id, user_id=user.id)


def test_unknown_entry(session, user, now):
    with pytest.raises(NotFound):
        queue.mark_completed(session, entry_id="nope", user_id=user.id)
    with pytest.raises(NotFound):
        queue.cancel(session, entry_id="nope", user_id=user.id)


def test_cancel_audit_snapshots(session, user):
    e = add(session, user)

    queue.cancel(session, entry_id=e.id, user_id=user.id)

    row = audit_rows(session)[-1]

    assert json.loads(row.before_json)["status"] == "waiting"
    assert json.loads(row.after_json)["status"] == "cancelled"

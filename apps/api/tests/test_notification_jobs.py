# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

"""The checkout notification job: what it sends, records, and where it runs."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import create_test_data, engine
from sqlalchemy import event
from sqlalchemy.orm.attributes import set_committed_value
from sqlmodel import Session, select

from humancompiler_api.database import db as database
from humancompiler_api.models import PushSubscription, Task, WorkSession
from humancompiler_api.scheduler import notification_scheduler


@pytest.fixture
def aware_checkout_times():
    """SQLite drops the time zone that PostgreSQL returns."""

    def add_utc(target, *_):
        value = target.__dict__.get("planned_checkout_at")
        if value is not None and value.tzinfo is None:
            set_committed_value(
                target, "planned_checkout_at", value.replace(tzinfo=UTC)
            )

    event.listen(WorkSession, "load", add_utc)
    event.listen(WorkSession, "refresh", add_utc)
    yield
    event.remove(WorkSession, "load", add_utc)
    event.remove(WorkSession, "refresh", add_utc)


@pytest.fixture
def start_session(session, test_user_id, aware_checkout_times, monkeypatch):
    monkeypatch.setattr(database, "_engine", engine)
    goal = create_test_data(session, test_user_id)["goal"]
    task = Task(id=uuid4(), goal_id=goal.id, title="Write the report", estimate_hours=1)
    subscription = PushSubscription(
        id=uuid4(),
        user_id=test_user_id,
        endpoint="https://push.example.com/1",
        p256dh_key="key",
        auth_key="auth",
    )
    session.add_all([task, subscription])
    session.commit()

    def start(checkout_in: timedelta) -> UUID:
        work_session = WorkSession(
            id=uuid4(),
            user_id=test_user_id,
            task_id=task.id,
            planned_checkout_at=datetime.now(UTC) + checkout_in,
        )
        session.add(work_session)
        session.commit()
        return work_session.id

    return start


@pytest.fixture
def sent(monkeypatch):
    """Messages sent over WebSocket, to one connected client."""
    messages = []

    async def send_to_user(user_id, message):
        messages.append((user_id, message))
        return 1

    monkeypatch.setattr(
        notification_scheduler.connection_manager, "send_to_user", send_to_user
    )
    return messages


def _stored(work_session_id: UUID) -> tuple[WorkSession, PushSubscription]:
    with Session(engine) as fresh:
        return (
            fresh.get(WorkSession, work_session_id),
            fresh.exec(select(PushSubscription)).one(),
        )


@pytest.mark.asyncio
async def test_light_notification_goes_to_the_websocket_once(
    start_session, sent, test_user_id
):
    work_session_id = start_session(timedelta(minutes=3))

    await notification_scheduler.check_and_send_notifications()
    await notification_scheduler.check_and_send_notifications()

    assert len(sent) == 1
    user_id, message = sent[0]
    assert user_id == str(test_user_id)
    assert message["level"] == "light"
    assert message["session_id"] == str(work_session_id)
    assert "Write the report" in message["body"]
    stored, subscription = _stored(work_session_id)
    assert stored.notification_5min_sent is True
    assert stored.marked_unresponsive_at is None
    assert subscription.last_successful_push is None


@pytest.mark.asyncio
async def test_overdue_notification_also_pushes_and_marks_unresponsive(
    start_session, sent
):
    work_session_id = start_session(timedelta(minutes=-30))

    await notification_scheduler.check_and_send_notifications()

    assert [message["level"] for _, message in sent] == ["overdue"]
    stored, subscription = _stored(work_session_id)
    assert stored.notification_overdue_sent is True
    assert stored.marked_unresponsive_at is not None
    assert subscription.last_successful_push is not None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "job",
    [
        notification_scheduler.check_and_send_notifications,
        notification_scheduler.check_and_send_deadline_emails,
        notification_scheduler.send_daily_digest_emails,
        notification_scheduler.generate_due_triage_suggestions,
        notification_scheduler.purge_expired_agent_audit_logs,
        notification_scheduler.interrupt_expired_agent_runs,
        notification_scheduler.sweep_note_attachments,
    ],
)
async def test_jobs_open_their_database_session_off_the_event_loop(job, monkeypatch):
    on_loop = []

    def open_session(*_args):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        raise RuntimeError("no database in this test")

    monkeypatch.setattr(notification_scheduler, "Session", open_session)
    monkeypatch.setattr(
        notification_scheduler.agent_audit, "session_factory", open_session
    )
    monkeypatch.setattr(database, "_engine", engine)
    monkeypatch.setattr(
        notification_scheduler.settings, "email_notifications_enabled", True
    )
    monkeypatch.setattr(
        notification_scheduler,
        "get_email_service",
        lambda: type("Enabled", (), {"is_enabled": True})(),
    )

    await job()

    assert on_loop == [False]

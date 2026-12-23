# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2024-2025 Masato Fukushima <masa1063fuk@gmail.com>
#
# This file is part of HumanCompiler.
# For commercial licensing, see COMMERCIAL-LICENSE.md or contact masa1063fuk@gmail.com

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from humancompiler_api import auth
from humancompiler_api.auth import AuthUser, get_current_user
from humancompiler_api.database import get_session
from humancompiler_api.main import app
from humancompiler_api.models import (
    AgentAuditLog,
    AgentScope,
    AgentToken,
    User,
)
from humancompiler_api.services import agent_token_service

client = TestClient(app)

TEST_USER_ID = UUID("12345678-1234-1234-1234-123456789012")
OTHER_USER_ID = UUID("87654321-4321-4321-4321-210987654321")
BASE_URL = "/api/user/agent-tokens"


@pytest.fixture(autouse=True)
def reset_dependency_overrides():
    clear_overrides()
    yield
    clear_overrides()


def seed_user(session: Session, user_id: UUID = TEST_USER_ID) -> None:
    session.add(User(id=user_id, email=f"agent-user-{user_id}@example.com"))
    session.commit()


def install_overrides(session: Session, user_id: UUID = TEST_USER_ID) -> None:
    def override_session():
        yield session

    def override_user():
        return AuthUser(user_id=str(user_id), email="agent-user@example.com")

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_current_user] = override_user


def clear_overrides() -> None:
    app.dependency_overrides.pop(get_session, None)
    app.dependency_overrides.pop(get_current_user, None)


def setup_user(session: Session) -> None:
    seed_user(session)
    install_overrides(session)


def create_token_via_api(session: Session, scopes: list[str], name: str = "agent"):
    response = client.post(BASE_URL, json={"name": name, "scopes": scopes})
    assert response.status_code == 201
    return response.json()


def insert_token(session: Session, user_id: UUID, scopes: list[str]) -> AgentToken:
    token, _ = agent_token_service.create_token(
        session, user_id, "seeded", [AgentScope(s) for s in scopes]
    )
    session.commit()
    return token


def insert_audit_rows(
    session: Session,
    token: AgentToken,
    count: int,
    start: datetime | None = None,
) -> list[AgentAuditLog]:
    start = start or datetime(2026, 1, 1, tzinfo=UTC)
    rows = []
    for index in range(count):
        row = AgentAuditLog(
            id=uuid4(),
            token_id=token.id,
            user_id=token.user_id,
            token_prefix=token.token_prefix,
            method="GET",
            route=f"/api/agent/v1/route-{index}",
            required_scope="tasks:read",
            status_code=200,
            duration_ms=index,
            client_ip="203.0.113.7",
            created_at=start + timedelta(seconds=index),
        )
        session.add(row)
        rows.append(row)
    session.commit()
    return rows


def test_create_returns_secret_once_and_list_hides_it(session: Session):
    setup_user(session)

    response = client.post(
        BASE_URL,
        json={
            "name": " laptop ",
            "description": "MacBook",
            "scopes": ["tasks:read", "projects:read"],
        },
    )
    list_response = client.get(BASE_URL)

    assert response.status_code == 201
    data = response.json()
    assert data["token"].startswith("hc_agent_")
    assert data["name"] == "laptop"
    assert data["description"] == "MacBook"
    assert data["scopes"] == ["projects:read", "tasks:read"]
    assert data["token"].startswith(f"{data['token_prefix']}_")
    assert "token_hash" not in data

    assert list_response.status_code == 200
    listed = list_response.json()
    assert len(listed) == 1
    assert listed[0]["id"] == data["id"]
    assert "token" not in listed[0]
    assert "token_hash" not in listed[0]


def test_create_blank_description_is_stored_as_none(session: Session):
    setup_user(session)

    response = client.post(
        BASE_URL,
        json={"name": "agent", "description": "   ", "scopes": ["tasks:read"]},
    )

    assert response.status_code == 201
    assert response.json()["description"] is None


def test_trailing_slash_routes_work(session: Session):
    setup_user(session)

    created = client.post(
        BASE_URL + "/", json={"name": "agent", "scopes": ["tasks:read"]}
    )
    listed = client.get(BASE_URL + "/")

    assert created.status_code == 201
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_create_rejects_unknown_or_empty_scopes(session: Session):
    setup_user(session)

    unknown = client.post(
        BASE_URL, json={"name": "agent", "scopes": ["proposals:admin"]}
    )
    empty = client.post(BASE_URL, json={"name": "agent", "scopes": []})

    assert unknown.status_code == 422
    assert empty.status_code == 422
    assert session.exec(select(AgentToken)).all() == []


def test_create_rejects_blank_name_and_long_description(session: Session):
    setup_user(session)

    blank_name = client.post(BASE_URL, json={"name": "  ", "scopes": ["tasks:read"]})
    long_description = client.post(
        BASE_URL,
        json={"name": "agent", "description": "x" * 501, "scopes": ["tasks:read"]},
    )

    assert blank_name.status_code == 422
    assert long_description.status_code == 422
    assert session.exec(select(AgentToken)).all() == []


def test_revoke_makes_token_invalid_immediately(session: Session):
    setup_user(session)
    created = create_token_via_api(session, ["quick_tasks:write"])
    secret = created["token"]

    revoke = client.delete(f"{BASE_URL}/{created['id']}")
    hook_response = client.post(
        "/api/hooks/quick-tasks",
        headers={"Authorization": f"Bearer {secret}"},
        json={"title": "Should be rejected"},
    )
    list_response = client.get(BASE_URL)

    assert revoke.status_code == 204
    assert hook_response.status_code == 401
    assert list_response.json() == []


def test_revoke_other_users_token_returns_404(session: Session):
    seed_user(session, OTHER_USER_ID)
    other_token = insert_token(session, OTHER_USER_ID, ["tasks:read"])
    setup_user(session)

    response = client.delete(f"{BASE_URL}/{other_token.id}")

    assert response.status_code == 404
    session.refresh(other_token)
    assert other_token.revoked_at is None


def test_revoke_invalid_or_missing_token_id(session: Session):
    setup_user(session)

    missing = client.delete(f"{BASE_URL}/{uuid4()}")
    malformed = client.delete(f"{BASE_URL}/not-a-uuid")

    assert missing.status_code == 404
    assert malformed.status_code in (400, 422)


def test_scopes_lists_every_scope_with_description(session: Session):
    setup_user(session)

    response = client.get(f"{BASE_URL}/scopes")

    assert response.status_code == 200
    body = response.json()
    assert [item["scope"] for item in body["scopes"]] == [
        scope.value for scope in AgentScope
    ]
    assert all(item["description"] for item in body["scopes"])
    descriptions = {item["scope"]: item["description"] for item in body["scopes"]}
    assert "広い読み取り権限" in descriptions["context:read"]
    assert {"proposals:read", "proposals:write"} <= set(descriptions)


def test_scopes_lists_the_write_scopes_with_exact_copy(session: Session):
    setup_user(session)

    body = client.get(f"{BASE_URL}/scopes").json()

    descriptions = {item["scope"]: item["description"] for item in body["scopes"]}
    assert descriptions["goals:write"] == "Goal の作成・更新"
    assert descriptions["tasks:write"] == "Task の作成・更新と依存関係の追加・削除"
    assert (
        descriptions["notes:write"]
        == "Project / Goal / Task のノートへの追記と書き換え"
    )
    assert descriptions["logs:write"] == "作業ログ（Log：作業時間と作業内容）の記録"
    assert descriptions["writes:unconfirmed"] == (
        "中止・書き換え・移動・依存関係の削除を、承認なしで実行する（強い権限）"
    )


def test_scopes_marks_only_context_read_and_unconfirmed_writes_as_broad(
    session: Session,
):
    setup_user(session)

    body = client.get(f"{BASE_URL}/scopes").json()

    assert [i["scope"] for i in body["scopes"] if i["broad"]] == [
        "context:read",
        "writes:unconfirmed",
    ]


def test_scopes_returns_presets_from_the_spec(session: Session):
    setup_user(session)

    presets = {p["key"]: p for p in client.get(f"{BASE_URL}/scopes").json()["presets"]}

    assert list(presets) == [
        "quick_task_hook",
        "read_only",
        "proposing_agent",
        "working_agent_confirmed",
        "working_agent_unconfirmed",
        "worker",
    ]
    assert presets["quick_task_hook"]["label"] == "Quick task hook"
    assert presets["quick_task_hook"]["scopes"] == ["quick_tasks:write"]
    assert presets["read_only"]["label"] == "読み取り専用エージェント"
    assert presets["read_only"]["scopes"] == [
        "projects:read",
        "goals:read",
        "tasks:read",
        "quick_tasks:read",
        "logs:read",
        "work_sessions:read",
        "notes:read",
        "daily_plans:read",
        "weekly_notes:read",
        "context:read",
        "attachments:read",
        "proposals:read",
    ]
    assert presets["proposing_agent"]["label"] == "提案するエージェント"
    assert presets["proposing_agent"]["scopes"] == [
        *presets["read_only"]["scopes"],
        "proposals:write",
    ]
    confirmed = presets["working_agent_confirmed"]
    assert confirmed["label"] == "作業するエージェント（確認あり）"
    assert confirmed["description"] == (
        "Agent API の読み取りすべてと、Goal・Task・ノート・作業ログの書き込み、"
        "画像の添付、提案の送信を許可する。"
        "中止・書き換え・移動などの消える操作は、承認が必要"
        "（承認の仕組みは今後の更新で追加。それまでは拒否される）"
    )
    assert confirmed["scopes"] == [
        *presets["read_only"]["scopes"],
        "goals:write",
        "tasks:write",
        "notes:write",
        "logs:write",
        "attachments:write",
        "proposals:write",
    ]
    unconfirmed = presets["working_agent_unconfirmed"]
    assert unconfirmed["label"] == "作業するエージェント（確認なし）"
    assert unconfirmed["description"] == (
        "上と同じ権限に加えて、消える操作（中止・書き換え・移動・依存関係の削除）を"
        "承認なしで実行する（強い権限）"
    )
    assert unconfirmed["scopes"] == [*confirmed["scopes"], "writes:unconfirmed"]
    # Nothing but the worker API: a worker never reads notes or tasks.
    assert presets["worker"]["label"] == "ワーカー"
    assert presets["worker"]["scopes"] == ["runs:execute"]
    assert all(p["description"] for p in presets.values())


def test_preset_scopes_are_all_grantable(session: Session):
    setup_user(session)

    body = client.get(f"{BASE_URL}/scopes").json()

    grantable = {item["scope"] for item in body["scopes"]}
    assert all(set(p["scopes"]) <= grantable for p in body["presets"])


def test_audit_logs_returns_newest_rows_for_own_token(session: Session):
    setup_user(session)
    token_a = insert_token(session, TEST_USER_ID, ["tasks:read"])
    token_b = insert_token(session, TEST_USER_ID, ["tasks:read"])
    rows_a = insert_audit_rows(session, token_a, 3)
    insert_audit_rows(session, token_b, 1)

    response = client.get(f"{BASE_URL}/{token_a.id}/audit-logs?limit=2")

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body] == [str(rows_a[2].id), str(rows_a[1].id)]
    assert body[0]["route"] == "/api/agent/v1/route-2"
    assert body[0]["client_ip"] == "203.0.113.7"
    assert body[0]["token_id"] == str(token_a.id)
    assert {
        "method",
        "required_scope",
        "status_code",
        "duration_ms",
        "token_prefix",
        "created_at",
    } <= set(body[0])
    assert "user_id" not in body[0]


def test_audit_logs_limit_bounds(session: Session):
    setup_user(session)
    token = insert_token(session, TEST_USER_ID, ["tasks:read"])
    insert_audit_rows(session, token, 55)

    zero = client.get(f"{BASE_URL}/{token.id}/audit-logs?limit=0")
    too_many = client.get(f"{BASE_URL}/{token.id}/audit-logs?limit=201")
    default = client.get(f"{BASE_URL}/{token.id}/audit-logs")

    assert zero.status_code == 422
    assert too_many.status_code == 422
    assert default.status_code == 200
    assert len(default.json()) == 50


def test_audit_logs_for_revoked_own_token_are_listed(session: Session):
    setup_user(session)
    created = create_token_via_api(session, ["tasks:read"])
    token = session.exec(select(AgentToken)).one()
    insert_audit_rows(session, token, 2)
    assert client.delete(f"{BASE_URL}/{created['id']}").status_code == 204

    response = client.get(f"{BASE_URL}/{created['id']}/audit-logs")

    assert response.status_code == 200
    assert len(response.json()) == 2


def test_audit_logs_for_other_users_token_returns_404(session: Session):
    seed_user(session, OTHER_USER_ID)
    other_token = insert_token(session, OTHER_USER_ID, ["tasks:read"])
    insert_audit_rows(session, other_token, 2)
    setup_user(session)

    response = client.get(f"{BASE_URL}/{other_token.id}/audit-logs")
    missing = client.get(f"{BASE_URL}/{uuid4()}/audit-logs")

    assert response.status_code == 404
    assert missing.status_code == 404


def test_management_api_rejects_agent_tokens(
    session: Session, monkeypatch: pytest.MonkeyPatch
):
    # No get_current_user override: the real dependency runs. It asks Supabase
    # to verify the bearer token, so only that network client is replaced
    # (Supabase answers "no user" for a token that is not one of its JWTs).
    seed_user(session)
    _, agent_secret = agent_token_service.create_token(
        session, TEST_USER_ID, "agent", [AgentScope.TASKS_READ]
    )
    session.commit()
    lookups: list[str] = []

    def get_user(token: str):
        lookups.append(token)
        return SimpleNamespace(user=None)

    fake_client = SimpleNamespace(auth=SimpleNamespace(get_user=get_user))
    monkeypatch.setattr(auth.db, "get_client", lambda: fake_client)

    def override_session():
        yield session

    app.dependency_overrides[get_session] = override_session

    headers = {"Authorization": f"Bearer {agent_secret}"}
    responses = [
        client.get(BASE_URL, headers=headers),
        client.post(
            BASE_URL, headers=headers, json={"name": "x", "scopes": ["tasks:read"]}
        ),
    ]

    for response in responses:
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
        assert agent_secret not in response.text

    assert lookups == [agent_secret, agent_secret]

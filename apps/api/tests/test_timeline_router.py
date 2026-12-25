"""Tests for timeline router endpoints"""

import pytest
from datetime import datetime, timedelta, UTC
from decimal import Decimal
from uuid import uuid4, UUID
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from humancompiler_api.main import app
from humancompiler_api.models import (
    Commitment,
    User,
    Project,
    Goal,
    Task,
    Log,
    TaskStatus,
    GoalStatus,
    ProjectStatus,
    TriageCapacitySettings,
    WorkType,
)
from humancompiler_api.auth import AuthUser, get_current_user
from humancompiler_api.database import get_session


# Test helper functions
def create_test_user(session: Session, email: str = "test@example.com") -> User:
    """Create a test user"""
    user = User(
        id=uuid4(),
        email=email,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def create_test_project(
    session: Session, owner_id: UUID, title: str = "Test Project"
) -> Project:
    """Create a test project"""
    project = Project(
        id=uuid4(),
        owner_id=owner_id,
        title=title,
        description="Test project description",
        status=ProjectStatus.PENDING,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    session.add(project)
    session.commit()
    session.refresh(project)
    return project


def create_test_goal(
    session: Session,
    project_id: UUID,
    title: str = "Test Goal",
    estimate_hours: float = 8.0,
    status: GoalStatus = GoalStatus.PENDING,
    due_date: datetime | None = None,
) -> Goal:
    """Create a test goal"""
    goal = Goal(
        id=uuid4(),
        project_id=project_id,
        title=title,
        description="Test goal description",
        estimate_hours=estimate_hours,
        due_date=due_date,
        status=status,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    session.add(goal)
    session.commit()
    session.refresh(goal)
    return goal


def create_test_task(
    session: Session,
    goal_id: UUID,
    title: str = "Test Task",
    estimate_hours: float = 4.0,
    status: TaskStatus = TaskStatus.PENDING,
    due_date: datetime = None,
) -> Task:
    """Create a test task"""
    task = Task(
        id=uuid4(),
        goal_id=goal_id,
        title=title,
        description="Test task description",
        estimate_hours=estimate_hours,
        due_date=due_date,
        status=status,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    session.add(task)
    session.commit()
    session.refresh(task)
    return task


def create_test_log(
    session: Session,
    task_id: UUID,
    actual_minutes: int = 60,
    comment: str = "Test log entry",
) -> Log:
    """Create a test log"""
    log = Log(
        id=uuid4(),
        task_id=task_id,
        actual_minutes=actual_minutes,
        comment=comment,
        work_type=WorkType.FOCUSED_WORK,
        created_at=datetime.now(UTC),
    )
    session.add(log)
    session.commit()
    session.refresh(log)
    return log


@pytest.fixture
def test_session():
    """Create a test database session"""
    from sqlmodel import SQLModel, create_engine
    from sqlalchemy.pool import StaticPool

    # Create in-memory SQLite database for testing
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    session = Session(engine)
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    """Create a test client"""
    return TestClient(app)


@pytest.fixture(autouse=True)
def reset_dependency_overrides():
    """Reset dependency overrides after each test"""
    yield
    app.dependency_overrides.clear()


class TestTimelineRouter:
    """Test timeline router endpoints"""

    def test_get_project_timeline_success(
        self, client: TestClient, test_session: Session
    ):
        """Test successful project timeline retrieval"""
        # Create test data
        user = create_test_user(test_session)
        project = create_test_project(test_session, user.id)
        due_date = datetime(2026, 9, 30, tzinfo=UTC)
        goal = create_test_goal(test_session, project.id, due_date=due_date)
        task = create_test_task(test_session, goal.id)
        log = create_test_log(test_session, task.id)

        # Mock dependencies
        def mock_get_current_user():
            return AuthUser(user_id=str(user.id), email=user.email)

        def mock_get_session():
            return test_session

        app.dependency_overrides[get_current_user] = mock_get_current_user
        app.dependency_overrides[get_session] = mock_get_session

        # Test endpoint
        response = client.get(f"/api/timeline/projects/{project.id}")

        assert response.status_code == 200
        data = response.json()

        # Verify response structure
        assert "project" in data
        assert "timeline" in data
        assert "goals" in data

        # Verify project data
        assert data["project"]["id"] == str(project.id)
        assert data["project"]["title"] == project.title

        # Verify goals data
        assert len(data["goals"]) == 1
        assert data["goals"][0]["id"] == str(goal.id)
        assert data["goals"][0]["title"] == goal.title
        assert data["goals"][0]["end_date"] is None
        response_due_date = datetime.fromisoformat(data["goals"][0]["due_date"])
        if response_due_date.tzinfo is None:
            response_due_date = response_due_date.replace(tzinfo=UTC)
        assert response_due_date.astimezone(UTC) == due_date

        # Verify tasks data
        assert len(data["goals"][0]["tasks"]) == 1
        task_data = data["goals"][0]["tasks"][0]
        assert task_data["id"] == str(task.id)
        assert task_data["title"] == task.title
        assert task_data["logs_count"] == 1

    def test_get_project_timeline_not_found(
        self, client: TestClient, test_session: Session
    ):
        """Test project timeline with non-existent project"""
        user = create_test_user(test_session)

        # Mock dependencies
        def mock_get_current_user():
            return AuthUser(user_id=str(user.id), email=user.email)

        def mock_get_session():
            return test_session

        app.dependency_overrides[get_current_user] = mock_get_current_user
        app.dependency_overrides[get_session] = mock_get_session

        # Test with random UUID
        random_id = str(uuid4())
        response = client.get(f"/api/timeline/projects/{random_id}")

        assert response.status_code == 404
        assert "Project not found" in response.json()["detail"]

    def test_get_project_timeline_access_denied(
        self, client: TestClient, test_session: Session
    ):
        """Test project timeline access with different user"""
        # Create test data with user1
        user1 = create_test_user(test_session)
        project = create_test_project(test_session, user1.id)

        # Create different user
        user2 = create_test_user(test_session, email="other@example.com")

        # Mock dependencies with user2
        def mock_get_current_user():
            return AuthUser(user_id=str(user2.id), email=user2.email)

        def mock_get_session():
            return test_session

        app.dependency_overrides[get_current_user] = mock_get_current_user
        app.dependency_overrides[get_session] = mock_get_session

        # Test endpoint - should fail due to ownership check
        response = client.get(f"/api/timeline/projects/{project.id}")

        assert response.status_code == 404
        assert "Project not found" in response.json()["detail"]

    def test_get_timeline_overview_success(
        self, client: TestClient, test_session: Session
    ):
        """Test successful timeline overview retrieval"""
        # Create test data
        user = create_test_user(test_session)
        project1 = create_test_project(test_session, user.id, title="Project 1")
        project2 = create_test_project(test_session, user.id, title="Project 2")

        # Add goals and tasks to projects
        goal1 = create_test_goal(test_session, project1.id)
        goal2 = create_test_goal(test_session, project2.id, status=GoalStatus.COMPLETED)

        task1 = create_test_task(test_session, goal1.id)
        task2 = create_test_task(test_session, goal2.id, status=TaskStatus.COMPLETED)

        # Mock dependencies
        def mock_get_current_user():
            return AuthUser(user_id=str(user.id), email=user.email)

        def mock_get_session():
            return test_session

        app.dependency_overrides[get_current_user] = mock_get_current_user
        app.dependency_overrides[get_session] = mock_get_session

        # Test endpoint
        response = client.get("/api/timeline/overview")

        assert response.status_code == 200
        data = response.json()

        # Verify response structure
        assert "timeline" in data
        assert "projects" in data

        # Verify projects data
        assert len(data["projects"]) == 2

        project_titles = [p["title"] for p in data["projects"]]
        assert "Project 1" in project_titles
        assert "Project 2" in project_titles

        # Verify statistics
        for project_data in data["projects"]:
            assert "statistics" in project_data
            stats = project_data["statistics"]
            assert "total_goals" in stats
            assert "completed_goals" in stats
            assert "total_tasks" in stats
            assert "completed_tasks" in stats
            assert "goals_completion_rate" in stats
            assert "tasks_completion_rate" in stats

    def test_get_timeline_overview_empty(
        self, client: TestClient, test_session: Session
    ):
        """Test timeline overview with no projects"""
        user = create_test_user(test_session)

        # Mock dependencies
        def mock_get_current_user():
            return AuthUser(user_id=str(user.id), email=user.email)

        def mock_get_session():
            return test_session

        app.dependency_overrides[get_current_user] = mock_get_current_user
        app.dependency_overrides[get_session] = mock_get_session

        # Test endpoint
        response = client.get("/api/timeline/overview")

        assert response.status_code == 200
        data = response.json()

        # Verify response structure
        assert "timeline" in data
        assert "projects" in data
        assert len(data["projects"]) == 0

    def test_project_timeline_date_filters(
        self, client: TestClient, test_session: Session
    ):
        """Test project timeline with date range filters"""
        user = create_test_user(test_session)
        project = create_test_project(test_session, user.id)
        goal = create_test_goal(test_session, project.id)
        task = create_test_task(test_session, goal.id)

        # Mock dependencies
        def mock_get_current_user():
            return AuthUser(user_id=str(user.id), email=user.email)

        def mock_get_session():
            return test_session

        app.dependency_overrides[get_current_user] = mock_get_current_user
        app.dependency_overrides[get_session] = mock_get_session

        # Test with date filters
        start_date = datetime.now(UTC) - timedelta(days=30)
        end_date = datetime.now(UTC) + timedelta(days=30)

        response = client.get(
            f"/api/timeline/projects/{project.id}",
            params={
                "start_date": start_date.isoformat(),
                "end_date": end_date.isoformat(),
                "time_unit": "week",
            },
        )

        assert response.status_code == 200
        data = response.json()

        # Verify timeline dates are set correctly
        assert data["timeline"]["start_date"] == start_date.isoformat()
        assert data["timeline"]["end_date"] == end_date.isoformat()
        assert data["timeline"]["time_unit"] == "week"

    def test_timeline_progress_calculation(
        self, client: TestClient, test_session: Session
    ):
        """Test timeline progress percentage calculation"""
        user = create_test_user(test_session)
        project = create_test_project(test_session, user.id)
        goal = create_test_goal(test_session, project.id, estimate_hours=10.0)
        task = create_test_task(test_session, goal.id, estimate_hours=5.0)

        # Create logs with total 150 minutes (2.5 hours)
        create_test_log(test_session, task.id, actual_minutes=90)
        create_test_log(test_session, task.id, actual_minutes=60)

        # Mock dependencies
        def mock_get_current_user():
            return AuthUser(user_id=str(user.id), email=user.email)

        def mock_get_session():
            return test_session

        app.dependency_overrides[get_current_user] = mock_get_current_user
        app.dependency_overrides[get_session] = mock_get_session

        response = client.get(f"/api/timeline/projects/{project.id}")

        assert response.status_code == 200
        data = response.json()

        task_data = data["goals"][0]["tasks"][0]

        # Expected: 150 minutes / (5 hours * 60) = 150/300 = 50%
        assert task_data["progress_percentage"] == 50.0
        assert task_data["actual_hours"] == 2.5
        assert task_data["logs_count"] == 2

    def test_timeline_exposes_logged_work_dates(
        self, client: TestClient, test_session: Session
    ):
        """Goals and tasks expose when work was actually logged"""
        user = create_test_user(test_session)
        project = create_test_project(test_session, user.id)
        goal = create_test_goal(test_session, project.id)
        first_task = create_test_task(test_session, goal.id)
        second_task = create_test_task(test_session, goal.id)
        idle_task = create_test_task(test_session, goal.id)

        early = create_test_log(test_session, first_task.id)
        early.created_at = datetime(2026, 5, 1, 9, 0, tzinfo=UTC)
        middle = create_test_log(test_session, first_task.id)
        middle.created_at = datetime(2026, 5, 3, 9, 0, tzinfo=UTC)
        late = create_test_log(test_session, second_task.id)
        late.created_at = datetime(2026, 5, 8, 18, 0, tzinfo=UTC)
        test_session.add_all([early, middle, late])
        test_session.commit()

        app.dependency_overrides[get_current_user] = lambda: AuthUser(
            user_id=str(user.id), email=user.email
        )
        app.dependency_overrides[get_session] = lambda: test_session

        response = client.get(f"/api/timeline/projects/{project.id}")

        assert response.status_code == 200
        goal_data = response.json()["goals"][0]

        def parse(value: str) -> datetime:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

        # Work starts `actual_minutes` (60 by default) before a log is recorded
        early_start = early.created_at - timedelta(minutes=early.actual_minutes)
        assert parse(goal_data["actual_start_date"]) == early_start
        assert parse(goal_data["actual_end_date"]) == late.created_at

        tasks_by_id = {task["id"]: task for task in goal_data["tasks"]}
        first = tasks_by_id[str(first_task.id)]
        assert parse(first["first_logged_at"]) == early_start
        assert parse(first["last_logged_at"]) == middle.created_at
        idle = tasks_by_id[str(idle_task.id)]
        assert idle["first_logged_at"] is None
        assert idle["last_logged_at"] is None

    def test_timeline_exposes_commitment(
        self, client: TestClient, test_session: Session
    ):
        """Goals and tasks carry their own commitment, required by default"""
        user = create_test_user(test_session)
        project = create_test_project(test_session, user.id)
        goal = create_test_goal(test_session, project.id)
        create_test_task(test_session, goal.id, title="Default")
        extra = create_test_task(test_session, goal.id, title="Extra")
        extra.commitment = Commitment.OPTIONAL
        goal.commitment = Commitment.STRETCH
        test_session.add_all([goal, extra])
        test_session.commit()

        app.dependency_overrides[get_current_user] = lambda: AuthUser(
            user_id=str(user.id), email=user.email
        )
        app.dependency_overrides[get_session] = lambda: test_session

        response = client.get(f"/api/timeline/projects/{project.id}")

        assert response.status_code == 200
        goal_data = response.json()["goals"][0]
        assert goal_data["commitment"] == "stretch"
        assert {task["title"]: task["commitment"] for task in goal_data["tasks"]} == {
            "Default": "required",
            "Extra": "optional",
        }

    def test_timeline_weekly_hours_from_triage_settings(
        self, client: TestClient, test_session: Session
    ):
        """Weekly hours = (working hours - buffer) x the project's effort ratio"""
        user = create_test_user(test_session)
        project = create_test_project(test_session, user.id)
        other_project = create_test_project(test_session, user.id, "Other")
        test_session.add(
            TriageCapacitySettings(
                user_id=user.id,
                weekly_capacity_hours=Decimal("40.00"),
                meeting_buffer_hours=Decimal("5.00"),
                project_allocations_json={
                    str(project.id): 30,
                    str(other_project.id): 50,
                },
                inbox_allocation_percent=20,
            )
        )
        test_session.commit()

        app.dependency_overrides[get_current_user] = lambda: AuthUser(
            user_id=str(user.id), email=user.email
        )
        app.dependency_overrides[get_session] = lambda: test_session

        response = client.get(f"/api/timeline/projects/{project.id}")

        assert response.status_code == 200
        project_data = response.json()["project"]
        assert project_data["weekly_work_hours"] == 10.5
        assert project_data["capacity"] == {
            "weekly_capacity_hours": 40.0,
            "meeting_buffer_hours": 5.0,
            "effective_capacity_hours": 35.0,
            "effort_percent": 30,
            "weekly_work_hours": 10.5,
            "configured": True,
        }

    def test_timeline_weekly_hours_without_triage_settings(
        self, client: TestClient, test_session: Session
    ):
        """Without saved settings the project has no effort ratio yet"""
        user = create_test_user(test_session)
        project = create_test_project(test_session, user.id)

        app.dependency_overrides[get_current_user] = lambda: AuthUser(
            user_id=str(user.id), email=user.email
        )
        app.dependency_overrides[get_session] = lambda: test_session

        response = client.get(f"/api/timeline/projects/{project.id}")

        assert response.status_code == 200
        capacity = response.json()["project"]["capacity"]
        assert capacity["configured"] is False
        assert capacity["effort_percent"] == 0
        assert capacity["effective_capacity_hours"] == 35.0
        assert capacity["weekly_work_hours"] == 0.0
        # The GET must not create a settings row as a side effect
        assert test_session.exec(select(TriageCapacitySettings)).first() is None

    def test_timeline_status_colors(self, client: TestClient, test_session: Session):
        """Test timeline status color assignment"""
        user = create_test_user(test_session)
        project = create_test_project(test_session, user.id)
        goal = create_test_goal(test_session, project.id)

        # Create tasks with different statuses
        task_pending = create_test_task(
            test_session, goal.id, title="Pending Task", status=TaskStatus.PENDING
        )
        task_in_progress = create_test_task(
            test_session,
            goal.id,
            title="In Progress Task",
            status=TaskStatus.IN_PROGRESS,
        )
        task_completed = create_test_task(
            test_session, goal.id, title="Completed Task", status=TaskStatus.COMPLETED
        )

        # Mock dependencies
        def mock_get_current_user():
            return AuthUser(user_id=str(user.id), email=user.email)

        def mock_get_session():
            return test_session

        app.dependency_overrides[get_current_user] = mock_get_current_user
        app.dependency_overrides[get_session] = mock_get_session

        response = client.get(f"/api/timeline/projects/{project.id}")

        assert response.status_code == 200
        data = response.json()

        tasks = data["goals"][0]["tasks"]

        # Find tasks by title and verify colors
        for task in tasks:
            if task["title"] == "Pending Task":
                assert task["status_color"] == "#6b7280"  # Gray
            elif task["title"] == "In Progress Task":
                assert task["status_color"] == "#3b82f6"  # Blue
            elif task["title"] == "Completed Task":
                assert task["status_color"] == "#22c55e"  # Green

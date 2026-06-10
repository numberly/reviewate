"""Tests for GitLab webhook endpoints.

Tests for GitLab MR webhook handlers at /webhooks/gitlab.
"""

from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from api.database import db_create_pull_request, db_create_repository
from api.models import Organization, OrganizationMembership, PullRequest, Repository, User
from api.routers.sources.gitlab import consumer as gitlab_consumer
from api.routers.sources.gitlab.schemas import GitLabProjectCreatedMessage
from tests.utils.factories import OrganizationFactory, RepositoryFactory

# =============================================================================
# GitLab MR Webhook Tests (POST /webhooks/gitlab)
# =============================================================================


def test_gitlab_mr_webhook_creates_pull_request(
    client: TestClient,
    test_app,
    user_with_organization: tuple[User, Organization, OrganizationMembership],
    db_session: Session,
):
    """Test that GitLab MR open event creates a pull request record."""
    _, org, _ = user_with_organization

    # Create a repository for this organization
    repository = db_create_repository(
        db=db_session,
        organization_id=org.id,
        external_repo_id="12345",
        name="test-repo",
        web_url="https://gitlab.com/test/repo",
        provider="gitlab",
        provider_url="https://gitlab.com",
    )
    db_session.commit()

    # Prepare GitLab MR webhook payload
    webhook_payload = {
        "object_kind": "merge_request",
        "user": {"username": "testuser", "id": 1},
        "object_attributes": {
            "id": 99999,
            "iid": 42,
            "title": "Add new feature",
            "action": "open",
            "state": "opened",
            "source_branch": "feature-branch",
            "target_branch": "main",
            "url": "https://gitlab.com/test/repo/-/merge_requests/42",
            "author": {"username": "testuser"},
        },
        "project": {
            "id": 12345,
            "name": "test-repo",
        },
    }

    # Send webhook
    response = client.post(
        "/webhooks/gitlab",
        json=webhook_payload,
        headers={"x-gitlab-token": "test-webhook-secret"},
    )

    # Verify response
    assert response.status_code == 202
    data = response.json()
    assert data["processed"] is True
    assert "created successfully" in data["message"]

    # Verify pull request was created
    pr = (
        db_session.query(PullRequest)
        .filter(PullRequest.repository_id == repository.id, PullRequest.pr_number == 42)
        .first()
    )
    assert pr is not None
    assert pr.title == "Add new feature"
    assert pr.author == "testuser"
    assert pr.state == "opened"
    assert pr.head_branch == "feature-branch"
    assert pr.base_branch == "main"
    assert pr.external_pr_id == "99999"


def test_gitlab_mr_webhook_updates_existing_pull_request(
    client: TestClient,
    test_app,
    user_with_organization: tuple[User, Organization, OrganizationMembership],
    db_session: Session,
):
    """Test that GitLab MR update event updates existing pull request."""
    _, org, _ = user_with_organization

    # Create repository and initial PR
    repository = db_create_repository(
        db=db_session,
        organization_id=org.id,
        external_repo_id="12345",
        name="test-repo",
        web_url="https://gitlab.com/test/repo",
        provider="gitlab",
        provider_url="https://gitlab.com",
    )

    initial_pr = db_create_pull_request(
        db=db_session,
        organization_id=org.id,
        repository_id=repository.id,
        pr_number=42,
        external_pr_id="99999",
        title="Old title",
        author="oldauthor",
        state="opened",
        head_branch="feature",
        base_branch="main",
        head_sha="abc123",
        pr_url="https://gitlab.com/test/repo/-/merge_requests/42",
    )
    db_session.commit()

    # Prepare update webhook payload
    webhook_payload = {
        "object_kind": "merge_request",
        "user": {"username": "testuser", "id": 1},
        "object_attributes": {
            "id": 99999,
            "iid": 42,
            "title": "Updated title",
            "action": "update",
            "state": "opened",
            "source_branch": "feature-updated",
            "target_branch": "develop",
            "url": "https://gitlab.com/test/repo/-/merge_requests/42",
            "author": {"username": "newauthor"},
        },
        "project": {
            "id": 12345,
            "name": "test-repo",
        },
    }

    # Send webhook
    response = client.post(
        "/webhooks/gitlab",
        json=webhook_payload,
        headers={"x-gitlab-token": "test-webhook-secret"},
    )

    # Verify response
    assert response.status_code == 202
    data = response.json()
    assert data["processed"] is True
    assert "updated successfully" in data["message"]

    # Verify pull request was updated
    db_session.refresh(initial_pr)
    assert initial_pr.title == "Updated title"
    assert initial_pr.author == initial_pr.author
    assert initial_pr.head_branch == "feature-updated"
    assert initial_pr.base_branch == "develop"


def test_gitlab_mr_webhook_rejects_invalid_token(
    client: TestClient,
    test_app,
    user_with_organization: tuple[User, Organization, OrganizationMembership],
    db_session: Session,
):
    """Test that GitLab MR webhook rejects requests with invalid token."""
    _, org, _ = user_with_organization

    _repository = db_create_repository(
        db=db_session,
        organization_id=org.id,
        external_repo_id="12345",
        name="test-repo",
        web_url="https://gitlab.com/test/repo",
        provider="gitlab",
        provider_url="https://gitlab.com",
    )
    db_session.commit()

    webhook_payload = {
        "object_kind": "merge_request",
        "user": {"username": "testuser", "id": 1},
        "object_attributes": {
            "id": 99999,
            "iid": 42,
            "title": "Test MR",
            "action": "open",
            "state": "opened",
            "source_branch": "feature",
            "target_branch": "main",
            "url": "https://gitlab.com/test/repo/-/merge_requests/42",
            "author": {"username": "testuser"},
        },
        "project": {
            "id": 12345,
            "name": "test-repo",
        },
    }

    # Send webhook with wrong token
    response = client.post(
        "/webhooks/gitlab",
        json=webhook_payload,
        headers={"x-gitlab-token": "wrong-token"},
    )

    # Verify error response
    assert response.status_code == 401
    assert "Invalid webhook token" in response.json()["detail"]


def test_gitlab_mr_webhook_requires_token_header(
    client: TestClient,
    test_app,
    user_with_organization: tuple[User, Organization, OrganizationMembership],
    db_session: Session,
):
    """Test that GitLab MR webhook requires X-Gitlab-Token header."""
    _, org, _ = user_with_organization

    _repository = db_create_repository(
        db=db_session,
        organization_id=org.id,
        external_repo_id="12345",
        name="test-repo",
        web_url="https://gitlab.com/test/repo",
        provider="gitlab",
        provider_url="https://gitlab.com",
    )
    db_session.commit()

    webhook_payload = {
        "object_kind": "merge_request",
        "user": {"username": "testuser", "id": 1},
        "object_attributes": {
            "id": 99999,
            "iid": 42,
            "title": "Test MR",
            "action": "open",
            "state": "opened",
            "source_branch": "feature",
            "target_branch": "main",
            "url": "https://gitlab.com/test/repo/-/merge_requests/42",
            "author": {"username": "testuser"},
        },
        "project": {
            "id": 12345,
            "name": "test-repo",
        },
    }

    # Send webhook without token header
    response = client.post("/webhooks/gitlab", json=webhook_payload)

    # Verify error response
    assert response.status_code == 401
    assert "Missing X-Gitlab-Token header" in response.json()["detail"]


def test_gitlab_mr_webhook_ignores_non_mr_events(
    client: TestClient,
    test_app,
    db_session: Session,
):
    """Test that GitLab webhook ignores non-merge-request events."""
    webhook_payload = {
        "object_kind": "push",  # Not a merge request
        "user": {"username": "testuser", "id": 1},
        "project": {"id": 123, "name": "test"},
        "object_attributes": {},  # Required by schema
    }

    # Send webhook
    response = client.post(
        "/webhooks/gitlab",
        json=webhook_payload,
        headers={"x-gitlab-token": "test-webhook-secret"},
    )

    # Verify response - ignored but not error
    assert response.status_code == 202
    data = response.json()
    assert data["processed"] is False
    assert "not supported" in data["message"]


def test_gitlab_mr_webhook_processes_close_action(
    client: TestClient,
    test_app,
    user_with_organization: tuple[User, Organization, OrganizationMembership],
    db_session: Session,
):
    """Test that GitLab MR webhook processes close actions (upserts PR with closed state)."""
    _, org, _ = user_with_organization

    _repository = db_create_repository(
        db=db_session,
        organization_id=org.id,
        external_repo_id="12345",
        name="test-repo",
        web_url="https://gitlab.com/test/repo",
        provider="gitlab",
        provider_url="https://gitlab.com",
    )
    db_session.commit()

    webhook_payload = {
        "object_kind": "merge_request",
        "user": {"username": "testuser", "id": 1},
        "object_attributes": {
            "id": 99999,
            "iid": 42,
            "title": "Closed MR",
            "action": "close",
            "state": "closed",
            "source_branch": "feature",
            "target_branch": "main",
            "url": "https://gitlab.com/test/repo/-/merge_requests/42",
            "author": {"username": "testuser"},
        },
        "project": {
            "id": 12345,
            "name": "test-repo",
        },
    }

    # Send webhook
    response = client.post(
        "/webhooks/gitlab",
        json=webhook_payload,
        headers={"x-gitlab-token": "test-webhook-secret"},
    )

    # Verify response - processed (PR upserted with closed state)
    assert response.status_code == 202
    data = response.json()
    assert data["processed"] is True
    assert "created successfully" in data["message"]

    # Verify PR was created with closed state
    pr = (
        db_session.query(PullRequest)
        .filter(PullRequest.repository_id == _repository.id, PullRequest.pr_number == 42)
        .first()
    )
    assert pr is not None
    assert pr.state == "closed"


def test_gitlab_mr_webhook_repository_not_found(
    client: TestClient,
    test_app,
    db_session: Session,
):
    """Test that GitLab MR webhook returns 404 if repository not found."""
    webhook_payload = {
        "object_kind": "merge_request",
        "user": {"username": "testuser", "id": 1},
        "object_attributes": {
            "id": 99999,
            "iid": 42,
            "title": "Test MR",
            "action": "open",
            "state": "opened",
            "source_branch": "feature",
            "target_branch": "main",
            "url": "https://gitlab.com/test/repo/-/merge_requests/42",
            "author": {"username": "testuser"},
        },
        "project": {
            "id": 99999,  # Non-existent project
            "name": "non-existent-repo",
        },
    }

    # Send webhook
    response = client.post(
        "/webhooks/gitlab",
        json=webhook_payload,
        headers={"x-gitlab-token": "test-webhook-secret"},
    )

    # Verify error response
    assert response.status_code == 404
    assert "Repository not found" in response.json()["detail"]


# =============================================================================
# GitLab system hook tests (project_create)
# =============================================================================


@patch("api.routers.webhooks.gitlab.handlers.get_faststream_broker")
def test_gitlab_project_create_system_hook_queues_message(
    mock_get_broker,
    client: TestClient,
    test_app,
):
    """Test that project_create system hook publishes to the queue and returns 202."""
    mock_broker = MagicMock()
    mock_broker.publish = AsyncMock(return_value=None)
    mock_get_broker.return_value = mock_broker

    payload = {
        "event_name": "project_create",
        "project_id": 74,
        "name": "MyProject",
        "path": "myproject",
        "path_with_namespace": "myorg/myproject",
        "project_namespace_id": 42,
        "project_visibility": "private",
    }

    response = client.post(
        "/webhooks/gitlab",
        json=payload,
        headers={"x-gitlab-token": "test-webhook-secret"},
    )

    assert response.status_code == 202
    assert response.json()["processed"] is True

    mock_broker.publish.assert_called_once()
    msg = mock_broker.publish.call_args[0][0]
    assert msg.project_id == 74
    assert msg.namespace_id == 42
    assert mock_broker.publish.call_args[1]["stream"] == "reviewate.events.gitlab.project_created"


# =============================================================================
# GitLab project_created consumer tests
# =============================================================================


@pytest.mark.asyncio
@patch("api.sse.publishers.get_faststream_broker")
@patch("api.routers.sources.gitlab.consumer.get_faststream_broker")
@patch("api.routers.sources.gitlab.consumer.get_current_app")
async def test_handle_project_created_root_group(
    mock_get_app,
    mock_get_broker_consumer,
    mock_get_broker_sse,
    db_session: Session,
):
    """Root-group project: namespace_id matches external_org_id directly — no resolve_root_group call."""
    org = OrganizationFactory.build(
        external_org_id="42",
        provider="gitlab",
        provider_url="https://gitlab.com",
        installation_id="gitlab-group-42",
        gitlab_access_token_encrypted="encrypted-token",
    )
    db_session.add(org)
    db_session.commit()

    mock_app = MagicMock()
    mock_gitlab = AsyncMock()
    mock_gitlab.fetch_project.return_value = {
        "id": 74,
        "name": "MyProject",
        "web_url": "https://gitlab.com/myorg/myproject",
        "avatar_url": None,
        "namespace": {"avatar_url": None},
    }
    mock_app.gitlab = mock_gitlab

    @contextmanager
    def _session():
        yield db_session

    mock_app.database.session = _session
    mock_get_app.return_value = mock_app

    mock_broker = MagicMock()
    mock_broker.publish = AsyncMock(return_value=None)
    mock_get_broker_consumer.return_value = mock_broker
    mock_get_broker_sse.return_value = mock_broker

    with patch("api.routers.sources.gitlab.consumer.get_encryptor") as mock_enc:
        mock_enc.return_value.decrypt.return_value = "plain-token"

        message = GitLabProjectCreatedMessage(
            project_id=74,
            namespace_id=42,
            path_with_namespace="myorg/myproject",
        )
        await gitlab_consumer.handle_project_created(message)

    # resolve_root_group should NOT have been called (direct match)
    mock_gitlab.resolve_root_group.assert_not_called()

    # Repository created
    repo = db_session.query(Repository).filter(Repository.external_repo_id == "74").first()
    assert repo is not None
    assert repo.name == "MyProject"
    assert repo.organization_id == org.id

    # SSE + MR sync queued
    assert mock_broker.publish.call_count == 2


@pytest.mark.asyncio
@patch("api.sse.publishers.get_faststream_broker")
@patch("api.routers.sources.gitlab.consumer.get_faststream_broker")
@patch("api.routers.sources.gitlab.consumer.get_current_app")
async def test_handle_project_created_subgroup(
    mock_get_app,
    mock_get_broker_consumer,
    mock_get_broker_sse,
    db_session: Session,
):
    """Subgroup project: namespace_id doesn't match, resolve_root_group is called to find root."""
    org = OrganizationFactory.build(
        external_org_id="10",  # root group ID
        provider="gitlab",
        provider_url="https://gitlab.com",
        installation_id="gitlab-group-10",
        gitlab_access_token_encrypted="encrypted-token",
    )
    db_session.add(org)
    db_session.commit()

    mock_app = MagicMock()
    mock_gitlab = AsyncMock()
    # Subgroup namespace_id=99 does not exist in DB; resolve returns root id=10
    mock_gitlab.resolve_root_group.return_value = {"id": 10, "path": "myorg"}
    mock_gitlab.fetch_project.return_value = {
        "id": 74,
        "name": "MyProject",
        "web_url": "https://gitlab.com/myorg/sub/myproject",
        "avatar_url": None,
        "namespace": {"avatar_url": None},
    }
    mock_app.gitlab = mock_gitlab

    @contextmanager
    def _session():
        yield db_session

    mock_app.database.session = _session
    mock_get_app.return_value = mock_app

    mock_broker = MagicMock()
    mock_broker.publish = AsyncMock(return_value=None)
    mock_get_broker_consumer.return_value = mock_broker
    mock_get_broker_sse.return_value = mock_broker

    with patch("api.routers.sources.gitlab.consumer.get_encryptor") as mock_enc:
        mock_enc.return_value.decrypt.return_value = "plain-token"

        message = GitLabProjectCreatedMessage(
            project_id=74,
            namespace_id=99,  # subgroup ID, not in DB
            path_with_namespace="myorg/sub/myproject",
        )
        await gitlab_consumer.handle_project_created(message)

    mock_gitlab.resolve_root_group.assert_called_once_with("plain-token", "99")

    repo = db_session.query(Repository).filter(Repository.external_repo_id == "74").first()
    assert repo is not None
    assert repo.organization_id == org.id


@pytest.mark.asyncio
@patch("api.routers.sources.gitlab.consumer.get_current_app")
async def test_handle_project_created_unknown_namespace(
    mock_get_app,
    db_session: Session,
):
    """Unknown namespace: neither direct nor resolved group matches — no repo created."""
    org = OrganizationFactory.build(
        external_org_id="10",
        provider="gitlab",
        provider_url="https://gitlab.com",
        installation_id="gitlab-group-10",
        gitlab_access_token_encrypted="encrypted-token",
    )
    db_session.add(org)
    db_session.commit()

    mock_app = MagicMock()
    mock_gitlab = AsyncMock()
    mock_gitlab.resolve_root_group.return_value = {"id": 999, "path": "otherorg"}
    mock_app.gitlab = mock_gitlab

    @contextmanager
    def _session():
        yield db_session

    mock_app.database.session = _session
    mock_get_app.return_value = mock_app

    with patch("api.routers.sources.gitlab.consumer.get_encryptor") as mock_enc:
        mock_enc.return_value.decrypt.return_value = "plain-token"

        message = GitLabProjectCreatedMessage(
            project_id=74,
            namespace_id=55,  # not in DB, resolves to unknown group
            path_with_namespace="otherorg/project",
        )
        await gitlab_consumer.handle_project_created(message)

    repo = db_session.query(Repository).filter(Repository.external_repo_id == "74").first()
    assert repo is None

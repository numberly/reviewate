"""GitLab webhook handlers.

This module handles all GitLab webhook events, including system hooks.
"""

import json
import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from api.database import get_session
from api.plugins.faststream import get_faststream_broker
from api.plugins.faststream.config import STREAM_MAXLEN
from api.routers.sources.gitlab.schemas import GitLabProjectCreatedMessage

from ..utils import WebhookResponse
from .dependencies import verify_gitlab_webhook
from .feedback import handle_note_event
from .merge_requests import handle_merge_request_event
from .schemas import (
    GitLabMergeRequestEvent,
    GitLabNoteEvent,
    GitLabProjectCreatedSystemHookEvent,
)

logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/gitlab", tags=["Webhooks", "GitLab"], dependencies=[Depends(verify_gitlab_webhook)]
)


@router.post(
    "",
    operation_id="gitlab_webhook",
    name="gitlab_webhook",
    summary="GitLab webhook router",
    description=(
        "Unified webhook endpoint for all GitLab events. Handles merge request events, "
        "note events, and system hook events (project_create)."
    ),
    response_model=WebhookResponse,
    status_code=202,
)
async def gitlab_webhook(
    request: Request,
    db: Session = Depends(get_session),
) -> WebhookResponse:
    """Handle GitLab webhook events and route to appropriate handlers.

    Supports both group/project webhooks (object_kind-based) and system hooks
    (event_name-based). System hooks are admin-configured and fire globally.

    Args:
        request: FastAPI request object
        db: Database session

    Returns:
        WebhookResponse confirmation (202 Accepted)

    Raises:
        HTTPException: 401 if token invalid, 404 if not configured
    """
    body = await request.body()

    # Parse event to determine type
    event_data = json.loads(body)
    object_kind = event_data.get("object_kind", "")
    event_name = event_data.get("event_name", "")

    # System hooks use event_name instead of object_kind
    if event_name == "project_create":
        event = GitLabProjectCreatedSystemHookEvent(**event_data)
        try:
            broker = get_faststream_broker()
            msg = GitLabProjectCreatedMessage(
                project_id=event.project_id,
                namespace_id=event.project_namespace_id,
                path_with_namespace=event.path_with_namespace,
            )
            await broker.publish(
                msg,
                stream="reviewate.events.gitlab.project_created",
                maxlen=STREAM_MAXLEN,
            )
            logger.info(
                f"Queued project_create sync for {event.path_with_namespace} (id={event.project_id})"
            )
        except Exception as e:
            logger.error(f"Failed to queue project_create sync: {e}", exc_info=True)
        return WebhookResponse(
            message=f"Project creation queued for sync: {event.path_with_namespace}",
            processed=True,
        )

    # Group/project webhooks use object_kind
    if object_kind == "merge_request":
        event = GitLabMergeRequestEvent(**event_data)
        return await handle_merge_request_event(event, db)
    elif object_kind == "note":
        note_event = GitLabNoteEvent(**event_data)
        return await handle_note_event(note_event, db)
    else:
        return WebhookResponse(
            message=f"Event type '{object_kind or event_name}' not supported",
            processed=False,
        )

"""
Auditing and Notifications Service.
Provides asynchronous, decoupled logging designed for FastAPI BackgroundTasks,
with backwards-compatible sync log_event helper.
"""
import uuid
import logging
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy.orm import Session
from core.database import AsyncSessionLocal
from models.audit import AuditEvent

logger = logging.getLogger(__name__)

def log_event(
    db: Session,
    user_id: uuid.UUID,
    action: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None
) -> AuditEvent:
    """Synchronous fallback logger for sync routes."""
    event = AuditEvent(
        id=uuid.uuid4(),
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        timestamp=datetime.now(timezone.utc)
    )
    db.add(event)
    return event

async def background_log_event(
    user_id: uuid.UUID,
    action: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    notification_webhook_url: Optional[str] = None
) -> None:
    """
    Non-blocking background task:
    1. Persists an audit log event in an isolated AsyncSession without delaying client responses.
    2. Optionally fires external webhook alerts (Discord / Telegram) if configured.
    """
    try:
        async with AsyncSessionLocal() as session:
            event = AuditEvent(
                id=uuid.uuid4(),
                user_id=user_id,
                action=action,
                entity_type=entity_type,
                entity_id=entity_id,
                timestamp=datetime.now(timezone.utc)
            )
            session.add(event)
            await session.commit()
            logger.info(f"Background audit logged: user={user_id} action={action} entity={entity_type}:{entity_id}")

    except Exception as exc:
        logger.error(f"Failed to record background audit event: {exc}")

    if notification_webhook_url:
        try:
            import httpx
            async with httpx.AsyncClient(timeout=3.0) as client:
                await client.post(
                    notification_webhook_url,
                    json={
                        "event": action,
                        "entity": f"{entity_type}:{entity_id}",
                        "timestamp": datetime.now(timezone.utc).isoformat()
                    }
                )
        except Exception as exc:
            logger.warning(f"Failed to deliver external webhook notification: {exc}")

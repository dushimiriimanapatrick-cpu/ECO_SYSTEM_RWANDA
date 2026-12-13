import logging

from .middleware import get_request_context
from .models import AuditLog

logger = logging.getLogger("ecosmart.audit")


def audit(action, actor=None, obj=None, changes=None, actor_label=None):
    """Write an audit entry. Never raises: auditing must not break the business operation."""
    try:
        ctx = get_request_context()
        if actor_label is None:
            actor_label = actor.username if actor is not None and getattr(actor, "pk", None) else "system"
        AuditLog.objects.create(
            actor=actor if actor is not None and getattr(actor, "pk", None) else None,
            actor_label=actor_label[:150],
            action=action,
            object_type=type(obj).__name__ if obj is not None else "",
            object_id=str(getattr(obj, "pk", "") or "") if obj is not None else "",
            object_repr=str(obj)[:200] if obj is not None else "",
            changes=_jsonable(changes or {}),
            ip_address=ctx.get("ip_address"),
            user_agent=ctx.get("user_agent", ""),
        )
    except Exception:  # pragma: no cover - defensive
        logger.exception("Failed to write audit log for %s", action)


def _jsonable(value):
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)

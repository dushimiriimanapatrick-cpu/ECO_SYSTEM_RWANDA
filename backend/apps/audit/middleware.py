import threading

_local = threading.local()


def get_request_context():
    return getattr(_local, "context", {})


class AuditContextMiddleware:
    """Captures IP / user-agent for audit entries written during the request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        ip = forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR")
        _local.context = {"ip_address": ip or None, "user_agent": request.META.get("HTTP_USER_AGENT", "")[:255]}
        try:
            return self.get_response(request)
        finally:
            _local.context = {}

"""Development-only CORS for the Flutter web build.

``flutter run -d chrome`` serves the app from http://localhost:<random port>, a different
origin than the API (http://127.0.0.1:8000), so the browser blocks API calls unless the
response carries CORS headers. This middleware adds them in DEBUG for local / private-
network origins only. The API authenticates with JWT in the Authorization header (no
cookies), so credentials are not allowed. In production (DEBUG=False) only the exact origins
listed in CORS_ALLOWED_ORIGINS (e.g. the hosted Flutter web app) are allowed.
"""
import re

from django.conf import settings
from django.http import HttpResponse

LOCAL_ORIGIN = re.compile(
    r"^https?://(localhost|127\.0\.0\.1|\[::1\]|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?$"
)


class DevCorsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = request.headers.get("Origin", "")
        allowed = request.path.startswith("/api/") and bool(origin) and (
            origin in settings.CORS_ALLOWED_ORIGINS or (settings.DEBUG and bool(LOCAL_ORIGIN.match(origin)))
        )
        if allowed and request.method == "OPTIONS" and "Access-Control-Request-Method" in request.headers:
            response = HttpResponse(status=204)  # preflight
        else:
            response = self.get_response(request)
        if allowed:
            response["Access-Control-Allow-Origin"] = origin
            response["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            response["Access-Control-Allow-Headers"] = "Authorization, Content-Type, Accept"
            response["Access-Control-Max-Age"] = "3600"
            response["Vary"] = "Origin"
        return response

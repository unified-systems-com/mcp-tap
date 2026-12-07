"""A test URLconf mounting the plugin's router at ``/api/mcp/``, as ``tap_api`` will (contract #2, M1, M6).

STUB for unmerged ``tap_api`` work: the router hook (``req-tap-api-router-hook``) and its ``CredentialRefused``
exception handler (M6) are on tap-api's branch, not on core's main. This module does the two things the tests
need from them: mount the router at the app label, and answer ``CredentialRefused`` with its status and
``WWW-Authenticate`` challenge and no body.
"""

from __future__ import annotations

from django.http import HttpRequest, HttpResponse
from django.urls import path
from ninja import NinjaAPI
from tap_plugin.mcp.api import router

from tap_auth.ninja_auth import SESSION, CredentialRefused

api = NinjaAPI(auth=SESSION, urls_namespace="mcp-plugin-tests", docs_url=None, openapi_url=None)
api.add_router("/mcp/", router)


def _credential_refused(request: HttpRequest, exc: CredentialRefused) -> HttpResponse:
    response = HttpResponse(status=exc.status)
    response["WWW-Authenticate"] = exc.challenge
    return response


api.add_exception_handler(CredentialRefused, _credential_refused)

urlpatterns = [path("api/", api.urls)]

"""Documented error responses for the OpenAPI schema.

FastAPI only documents the success response and request-validation 422
on its own; the published API reference (site/api.html) should also say
which errors an endpoint can return and what they mean. Every error body
has FastAPI's shape: ``{"detail": "message"}`` or, for errors a client
reacts to programmatically, ``{"detail": {"code": "...", ...}}``.

``tests/test_openapi_contract.py`` keeps these declarations honest: every
endpoint that needs a signed-in user documents 401, every cookie-capable
write documents the CSRF 403.
"""

from typing import Any

from pydantic import BaseModel, Field


class ErrorBody(BaseModel):
    """The body of every error response."""

    detail: str | dict[str, Any] | list[Any] = Field(
        description="A message, or an object with a machine-readable `code`",
        examples=["invalid credentials", {"code": "wrong_password", "message": "wrong password"}],
    )


_DESCRIPTIONS: dict[int, str] = {
    400: "The request refers to something no longer valid, such as an expired or "
    "already used email link (`detail.code` says which).",
    401: "Missing, invalid or revoked API token or session cookie.",
    402: "The plan's monthly allowance or per-file limit does not cover this request "
    "(`detail.code` says which).",
    403: "Forbidden: a cookie session without the matching `X-CSRF-Token`, a wrong "
    "password on re-authentication, or a wrong admin/bot secret.",
    404: "Not found, or not owned by the caller.",
    409: "Conflicts with the current state of the resource.",
    410: "The stored audio was deleted by the retention policy; upload it again.",
    413: "The upload is larger than the server's `MAX_UPLOAD_MB`.",
    429: "Too many requests or failed attempts; wait for `Retry-After` seconds.",
    503: "A dependency (queue, storage, configuration) is unavailable; retry later "
    "(`Retry-After` when known).",
}


def errors(*codes: int, **descriptions: str) -> dict[int | str, dict[str, Any]]:
    """``responses=`` for a route: the given status codes with their meaning.

    A route-specific description can replace the generic one, keyed by the
    code as a string: ``errors(409, **{"409": "email already registered"})``.
    """
    return {
        code: {
            "model": ErrorBody,
            "description": descriptions.get(str(code), _DESCRIPTIONS[code]),
        }
        for code in codes
    }

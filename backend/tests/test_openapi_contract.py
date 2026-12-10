"""The published API reference (site/api.html) documents the real errors."""

import re

import pytest
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from sokhan.api import (
    routes_account,
    routes_admin,
    routes_auth,
    routes_email,
    routes_jobs,
    routes_misc,
    routes_openai,
)
from sokhan.api.deps import get_current_user, require_admin, require_bot

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def _calls(dependant: Dependant, function) -> bool:
    return any(d.call is function or _calls(d, function) for d in dependant.dependencies)


ROUTER_MODULES = (
    routes_account,
    routes_admin,
    routes_auth,
    routes_email,
    routes_jobs,
    routes_misc,
    routes_openai,
)


@pytest.fixture()
def operations(app):
    """(route, method, documented responses) for every API operation.

    Routes come from the project's own routers (not FastAPI internals) and
    are matched to the OpenAPI document by operationId, which FastAPI
    derives from the endpoint name. Every operation in the document must
    be matched, so these tests cannot pass vacuously.
    """
    schema = app.openapi()
    documented = {
        op["operationId"]: (path, method, op["responses"])
        for path, methods in schema["paths"].items()
        for method, op in methods.items()
    }
    found, matched = [], set()
    for module in ROUTER_MODULES:
        for route in module.router.routes:
            if not isinstance(route, APIRoute) or not route.include_in_schema:
                continue
            for method in route.methods:
                # FastAPI's generate_unique_id: name + full path, non-word
                # characters as "_", then the method. The full path may carry
                # an include prefix (e.g. /v1), so match on the suffix.
                ids = [
                    op_id
                    for op_id, (path, op_method, _) in documented.items()
                    if op_method == method.lower()
                    and path.endswith(route.path_format)
                    and op_id == re.sub(r"\W", "_", f"{route.name}{path}") + f"_{op_method}"
                ]
                assert len(ids) == 1, f"{method} {route.path}: {ids}"
                matched.add(ids[0])
                found.append((route, method, documented[ids[0]][2]))
    unmatched = set(documented) - matched - {"root__get"}
    assert unmatched == set(), unmatched
    return found


def test_every_signed_in_endpoint_documents_401(operations):
    missing = [
        f"{method} {route.path}"
        for route, method, responses in operations
        if _calls(route.dependant, get_current_user) and "401" not in responses
    ]
    assert missing == []


def test_every_cookie_capable_write_documents_the_csrf_403(operations):
    missing = [
        f"{method} {route.path}"
        for route, method, responses in operations
        if method in UNSAFE and _calls(route.dependant, get_current_user) and "403" not in responses
    ]
    assert missing == []


@pytest.mark.parametrize("guard", [require_admin, require_bot])
def test_secret_guarded_endpoints_document_403_and_503(operations, guard):
    guarded = [
        (route, method, responses)
        for route, method, responses in operations
        if _calls(route.dependant, guard)
    ]
    assert guarded
    for route, method, responses in guarded:
        assert {"403", "503"} <= set(responses), f"{method} {route.path}"


def test_documented_errors_declare_their_body(app, operations):
    """Errors use the shared ErrorBody; /readyz reports its checks instead."""
    for route, method, responses in operations:
        for code, response in responses.items():
            if code.isdigit() and int(code) >= 400 and code != "422":
                schema = response["content"]["application/json"]["schema"]
                expected = "ReadinessOut" if route.path == "/readyz" else "ErrorBody"
                assert schema == {"$ref": f"#/components/schemas/{expected}"}, (
                    f"{method} {route.path} {code}"
                )


def test_documented_401_and_404_happen(client, auth_headers_for):
    """Spot-check that the documentation describes real behaviour."""
    assert client.get("/jobs").status_code == 401
    headers = auth_headers_for(client)
    missing = client.get("/jobs/00000000-0000-0000-0000-000000000000", headers=headers)
    assert missing.status_code == 404
    assert "detail" in missing.json()

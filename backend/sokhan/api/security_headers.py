"""Headers every API response carries unless the route already set them.

The API returns personal data - transcripts, summaries, the full account
export and, at sign-in, the bearer token itself - to browsers (through the
dashboard's ``/api`` proxy) and to API clients. Without cache directives a
browser or shared proxy may store such responses; without ``nosniff`` an old
browser may render a transcript served as ``text/plain`` as HTML. The
framing headers cover the HTML pages the API serves (``/docs``) without
restricting their scripts.
"""

from starlette.types import ASGIApp, Message, Receive, Scope, Send

DEFAULT_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"cache-control", b"no-store"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"content-security-policy", b"frame-ancestors 'none'"),
)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers.extend(item for item in DEFAULT_HEADERS if item[0] not in present)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)

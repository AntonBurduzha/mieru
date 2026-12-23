from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from mieru.core.errors import BadOrigin, error_response

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class OriginCheckMiddleware:
  """Refuse a write that a browser sent from another site (CSRF): 403 bad_origin.

  Only writes with an Origin header are checked. A request without one (curl, Bruno, a
  same-origin GET) passes: browsers send Origin on every cross-site POST.
  """

  def __init__(self, app: ASGIApp, *, allowed_origin: str) -> None:
    self.app = app
    self.allowed_origin = allowed_origin

  async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
    if scope["type"] == "http" and scope["method"] in UNSAFE_METHODS:
      origin = Headers(scope=scope).get("origin")
      if origin is not None and origin != self.allowed_origin:
        # Middleware sits outside the app's exception handlers, so it answers itself
        response = error_response(
          BadOrigin.status_code, BadOrigin.code, "Request from another origin"
        )
        await response(scope, receive, send)
        return
    await self.app(scope, receive, send)

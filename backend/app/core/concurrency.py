"""How many requests are worked on at once.

A request holds a database connection from its first query until its answer
is sent, and gives it back in the thread pool. If more requests than there
are connections are let in, those without one occupy the threads that the
others need to finish, and the whole process stands still until the pool
gives up. So requests take a slot here first, and there are fewer slots than
connections: one that has to wait does so in the event loop, where waiting
costs neither a thread nor a connection.

Questions to the language model can take a minute each and have slots of
their own, so that they never take the ones the workshop needs. What is left
of the pool is for work outside a request's own session, such as storing the
answer to an idempotency key."""

import asyncio
import logging

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import settings


logger = logging.getLogger("faltkoll.concurrency")

# The longest a request waits for a slot before it is told to try again.
MAX_WAIT_SECONDS = 30
BUSY = "Many people are using the system right now, try again in a moment"

# These do not use the pool of a request; a health check that waits in line
# would report a busy server as a broken one.
_EXEMPT = ("/health",)


def _is_model_call(scope: Scope) -> bool:
    """Whether the request may wait for the language model."""
    path = scope["path"]
    if path.endswith("/assistant/briefing/summary"):
        return True
    return scope["method"] == "POST" and (
        path.endswith("/assistant/ask") or path.endswith("/ai/chat")
        or ("/conversations/" in path and path.endswith("/messages"))
    )


class ConcurrencyMiddleware:
    def __init__(self, app: ASGIApp, slots: int | None = None, model_slots: int | None = None,
                 max_wait: float = MAX_WAIT_SECONDS):
        self.app = app
        self.slots = asyncio.Semaphore(slots or settings.request_slots)
        self.model_slots = asyncio.Semaphore(model_slots or settings.AI_MAX_CONCURRENT)
        self.max_wait = max_wait

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] == "OPTIONS" or scope["path"].endswith(_EXEMPT):
            await self.app(scope, receive, send)
            return
        slots = self.model_slots if _is_model_call(scope) else self.slots
        try:
            await asyncio.wait_for(slots.acquire(), self.max_wait)
        except TimeoutError:
            logger.warning("no free slot within %s s", self.max_wait, extra={"path": scope["path"]})
            await JSONResponse(status_code=503, content={"detail": BUSY}, headers={"Retry-After": "5"})(
                scope, receive, send,
            )
            return
        try:
            await self.app(scope, receive, send)
        finally:
            slots.release()

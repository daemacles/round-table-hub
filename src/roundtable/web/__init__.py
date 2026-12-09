"""The browser client: a FastAPI app the hub mounts at /ui beside its MCP endpoint.

The page in `static/` talks to the same three JSON routes as the terminal client, `/status`,
`/human/events` and `/human/line`, so any number of browsers and terminals can follow one
session at once (docs/WEB_UI.md). This module adds only what a browser needs on top: the page
itself, its static files, and a description of the commands and limits for completions and the
settings panel. Every change to the session still goes through `/human/line`, so command
parsing and limit validation stay in one place, `human_commands.py`.
"""

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from roundtable.engine import HUMAN
from roundtable.human_commands import COMMANDS
from roundtable.limits import DEFAULTS, LIMIT_INFO
from roundtable.tasks import MAX_TITLE_CHARS

if TYPE_CHECKING:
    from roundtable.engine import Engine

STATIC_DIR = Path(__file__).parent / "static"

# Mount point inside the hub's Starlette app; the console prints it and the tests use it.
MOUNT_PATH = "/ui"


def create_web_app(engine: Engine) -> FastAPI:
    """Builds the browser client's app for one session.

    Args:
        engine: The session whose limits the settings panel shows. Read only; the app never
            changes it.

    Returns:
        An app to mount at `MOUNT_PATH`. It serves the page at its root, the files under
        `static/`, and `GET /api/meta`. The bare mount path without its trailing slash is
        redirected by `add_web_client`, because the page loads its files by relative URL.
    """
    # The interactive API docs would sit beside the page under /ui; the hub has no use for them.
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def add_cache_revalidation(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Marks non-vendor web assets for revalidation on every browser reload.

        Static bundles served after an in-place hub restart can otherwise skew against a newer HTML
        document when heuristic caching serves stale scripts or stylesheets.

        Args:
            request: Incoming HTTP request scoped to the web sub-application.
            call_next: ASGI handler that produces the downstream response.

        Returns:
            The downstream response with `Cache-Control: no-cache` applied unless the path targets
            `/static/vendor/`.
        """
        response = await call_next(request)
        if not request.url.path.startswith(f"{MOUNT_PATH}/static/vendor/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.get("/")
    async def page() -> Any:
        index = STATIC_DIR / "index.html"
        if not index.is_file():
            return PlainTextResponse(
                "The web client's files are missing from this install.", status_code=503
            )
        return FileResponse(index)

    @app.get("/api/meta")
    async def meta() -> dict[str, Any]:
        current = engine.limits.as_dict()
        return {
            "human": HUMAN,
            "max_task_title_chars": MAX_TITLE_CHARS,
            "commands": [
                {"name": c.name, "usage": c.usage, "help": c.help} for c in COMMANDS
            ],
            "limits": {
                name: {
                    "value": current[name],
                    "default": getattr(DEFAULTS, name),
                    "help": info.help,
                    "runtime": info.runtime,
                    "type": "bool"
                    if isinstance(getattr(DEFAULTS, name), bool)
                    else "int",
                    "minimum": info.minimum,
                }
                for name, info in LIMIT_INFO.items()
            },
        }

    # check_dir=False lets the hub start before the page's files exist in a source checkout.
    app.mount(
        "/static", StaticFiles(directory=STATIC_DIR, check_dir=False), name="static"
    )
    return app


def add_web_client(app: Any, engine: Engine) -> None:
    """Mounts the browser client into the hub's Starlette app.

    Args:
        app: The hub's Starlette app, which already serves `/mcp` and the human routes.
        engine: The session the client follows.

    Side effects:
        Adds a mount at `MOUNT_PATH` and a redirect from the bare path to the mount's root.
    """
    from starlette.responses import RedirectResponse
    from starlette.routing import Route

    async def to_slash(_request: Any) -> RedirectResponse:
        return RedirectResponse(MOUNT_PATH + "/", status_code=307)

    # The redirect must come before the mount, or the mount would answer the bare path itself.
    app.router.routes.append(Route(MOUNT_PATH, to_slash, methods=["GET"]))
    app.mount(MOUNT_PATH, create_web_app(engine))

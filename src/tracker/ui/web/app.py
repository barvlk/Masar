"""The FastAPI application: creates the app, serves static files, and plugs in the routes.

Run it locally with:
    uvicorn tracker.ui.web.app:app --reload
"""

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from tracker.ui.web.routes import design, settings
from tracker.ui.web.templating import STATIC_DIR


def create_app() -> FastAPI:
    """Build and return the web app.

    A function (not just a global) so tests can build a fresh app each time.
    """
    # The automatic API docs pages (/docs, /redoc, /openapi.json) are switched off:
    # this is a website, not a public API, so there is no reason to list our routes.
    app = FastAPI(title="Masar", docs_url=None, redoc_url=None, openapi_url=None)
    # Files in static/ (CSS, fonts, icons, htmx) are served as they are, under /static/...
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(design.router)
    app.include_router(settings.router)
    return app


app = create_app()

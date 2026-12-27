import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import router
from app.db import prepare_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    prepare_database()
    yield


app = FastAPI(
    title="CareMigration Validator API",
    version="0.1.0",
    description=(
        "Runs, issues, ingested source records, expectation snapshots, and an "
        "append-only audit log are stored in PostgreSQL. Create parses a CSV and "
        "runs source-readiness checks. Migrate transforms eligible records, stores "
        "an expectation snapshot, and loads that snapshot into the simulated "
        "destination. A run that was already transformed is loaded without "
        "transforming again. Verification compares the stored snapshot with a "
        "separate read-only destination read. Export downloads the stored issues. "
        "Fixture runs still use the canned migrate and verify results."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


def attach_frontend(application: FastAPI) -> None:
    """Serve the built client when FRONTEND_DIST points at it.

    Development and tests leave the variable unset, so this process has no
    page at ``/``. The packaged process sets it and serves the client and the
    API on one origin. API routes are registered first.
    """
    configured = os.environ.get("FRONTEND_DIST", "").strip()
    if not configured:
        return
    root = Path(configured)
    if not (root / "index.html").is_file():
        raise RuntimeError(
            f"FRONTEND_DIST is {root}, but index.html is not there. "
            "The production image must contain the built frontend. "
            "The application was not started."
        )
    application.mount(
        "/",
        StaticFiles(directory=root, html=True),
        name="frontend",
    )


attach_frontend(app)

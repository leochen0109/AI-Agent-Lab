"""FastAPI entry: API + the prebuilt Next.js UI (web/)."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import api
from .api.posttrain_routes import v6 as v6_api
from .api.v6line_routes import line as line_api
from .core import config
from .core.db import init_db, session
from .services import recovery


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if recovery.claim_data_dir(config.DATA_DIR / "server.lock"):
        with session() as s:
            from .services.v6line import recover_runs
            recover_runs(s)
            recovery.recover(s)      # nothing is running yet: close what the last process left open
    yield


init_db()
from .core.versions import PLATFORM_VERSION  # noqa: E402

app = FastAPI(title="Agent Eval Studio (LLM Data Processing Solution)", version=PLATFORM_VERSION, lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"], allow_methods=["*"], allow_headers=["*"])
app.include_router(api)
app.include_router(v6_api)
app.include_router(line_api)

if (config.WEB_DIR / "index.html").exists():
    app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")
else:
    @app.get("/", response_class=HTMLResponse)
    def _no_ui():
        return "<h3>UI not built.</h3><p>Run <code>cd frontend && npm install && npm run build</code>, or use the API at <a href='/docs'>/docs</a>.</p>"

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lib.db import ensure_indexes
from routers.briefs import router as briefs_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await ensure_indexes()
    yield


app = FastAPI(title="BriefReady scopeGuard API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "https://briefready-frontend-siva.onrender.com",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.include_router(briefs_router, prefix="/api")


@app.get("/api/health")
async def health():
    from lib import analyzer
    return {
        "ok": True,
        "engine": analyzer.ENGINE_VERSION,
        "analyzer_file": analyzer.__file__,
    }
"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import router as api_v1_router
from app.core.config import get_settings
from app.core.database import init_db
from app.skills.loader import load_skill

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: initialise DB and load skill files."""
    logger.info("Initialising database…")
    await init_db()

    logger.info("Loading Jaarvis skill files…")
    bundle = load_skill()
    if bundle.missing_files:
        logger.warning("Missing skill reference files: %s", bundle.missing_files)
    else:
        logger.info("All skill reference files loaded.")

    yield
    logger.info("Shutting down.")


settings = get_settings()

app = FastAPI(
    title="Jaarvis Case Study Agent API",
    version="1.0.0",
    description="Conversational AI agent for generating SEO-optimised Jaarvis Technologies case studies.",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_v1_router)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}

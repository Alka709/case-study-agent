"""API v1 router registration."""

from fastapi import APIRouter

from app.api.v1 import checkpoint, documents, generation, messages, sessions, seo

router = APIRouter(prefix="/api/v1")
router.include_router(sessions.router)
router.include_router(messages.router)
router.include_router(documents.router)
router.include_router(checkpoint.router)
router.include_router(generation.router)
router.include_router(seo.router)

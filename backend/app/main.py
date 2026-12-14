import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.scheduler import email_retry_loop
from app.services.email_service import get_smtp_configuration_status


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    stop_event = asyncio.Event()
    worker_task: asyncio.Task | None = None
    if settings.ENABLE_BACKGROUND_SCHEDULER:
        worker_task = asyncio.create_task(email_retry_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if worker_task is not None:
            await worker_task


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)

    @app.get("/health", tags=["health"])
    def health_check():
        smtp_status = get_smtp_configuration_status()
        return {
            "status": "ok",
            "app": settings.APP_NAME,
            "ollama_model": settings.OLLAMA_MODEL,
            "smtp_configured": smtp_status["configured"],
            "email_delivery_configured": settings.email_delivery_configured,
            "resend_configured": settings.resend_configured,
            "resend_fallback_configured": settings.resend_fallback_configured,
        }

    return app


app = create_app()

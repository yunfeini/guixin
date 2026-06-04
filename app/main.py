from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.core.config import get_settings
from app.routers import health, sandbox, search


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "FastAPI framework for Guixin L9 dynamic sandbox agents, "
            "OpenAI-compatible DeepSeek calls, and mock hybrid retrieval."
        ),
    )
    app.include_router(health.router)
    app.include_router(sandbox.router)
    app.include_router(search.router)
    app.mount("/pipeline", StaticFiles(directory="app/static/pipeline", html=True), name="pipeline")
    return app


app = create_app()

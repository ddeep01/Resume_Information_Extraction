import os
import logging
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.app.logging_utils import setup_terminal_file_logging

# Create a new terminal log .txt file on every run before configuring logging
setup_terminal_file_logging()

# Configure standard terminal logging format
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)

from backend.app.config import settings
from backend.app.models.database import init_db
from backend.app.api.router import api_router

from backend.app.services.session_service import SessionService

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Init DB and sync results
    init_db(settings.DB_PATH)
    try:
        SessionService().sync_sessions_from_results()
    except Exception as e:
        print(f"[STARTUP] Warning during session sync: {e}")
    yield
    # Shutdown logic if any


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Recruiter-Based Resume Shortlisting & Ranking System API",
    lifespan=lifespan
)

# Enable CORS for Recruiter Web UI
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_origin_regex=r".*",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)

@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "healthy",
        "app": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "llm_provider": settings.LLM_PROVIDER
    }

# Mount Frontend static files if directory exists
frontend_dir = Path(__file__).resolve().parents[2] / "frontend"
if (frontend_dir / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")

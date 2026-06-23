"""FinMemAgent Backend — FastAPI application.

Provides REST API for chat, PDF upload, session management, and evaluation.
Serves the frontend static files at /.
"""

import sys
from pathlib import Path

# Ensure the parent directory is on sys.path for agent imports
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from backend.routes import chat, upload, session, eval as eval_routes

app = FastAPI(
    title="FinMemAgent API",
    description="Financial Memory Agent for AFAC2026 — Long-document QA with dynamic memory compression",
    version="2.0.0",
)

# CORS for local development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API routes
app.include_router(chat.router, prefix="/api/v1", tags=["chat"])
app.include_router(upload.router, prefix="/api/v1", tags=["upload"])
app.include_router(session.router, prefix="/api/v1", tags=["session"])
app.include_router(eval_routes.router, prefix="/api/v1", tags=["eval"])

# Serve frontend static files
frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")


@app.get("/api/v1/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "ok", "version": "2.0.0"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)

"""Create the FastAPI application and expose its first endpoint."""

from fastapi import FastAPI

from backend.app.config import Settings


# Configuration is read once when Uvicorn imports this module.
settings = Settings()
app = FastAPI(title=settings.app_name)


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    """Confirm that the HTTP application can handle a request."""
    return {"status": "ok"}

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from app.db import create_tables
from app.extraction import DocumentRejected, ExtractionError
from app.routers import auth, orders, users

STATIC_DIR = Path(__file__).parent / "static"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_tables()
    yield


app = FastAPI(
    title="Order Intake API",
    description=(
        "CRUD on DME orders, plus PDF upload that extracts patient and ordering-provider "
        "fields. Create a user with POST /users, then send the returned key as X-API-Key."
    ),
    lifespan=lifespan,
)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(orders.router)


@app.exception_handler(ExtractionError)
def extraction_error_handler(request: Request, error: ExtractionError) -> JSONResponse:
    # 422: this document cannot be processed. 502: the model call did not
    # produce a usable result, and the same document may work on a retry.
    status_code = 422 if isinstance(error, DocumentRejected) else 502
    return JSONResponse(
        status_code=status_code, content={"detail": error.message, "code": error.code}
    )


@app.get("/", include_in_schema=False)
def review_page() -> FileResponse:
    # A single static page. It calls this API with X-API-Key like any other client.
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    # Deliberately does not touch the database, so the host's health check
    # reports the process, not the database.
    return {"status": "ok"}

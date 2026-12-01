import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import create_tables
from app.routers import orders, users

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
app.include_router(users.router)
app.include_router(orders.router)


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    # Deliberately does not touch the database, so the host's health check
    # reports the process, not the database.
    return {"status": "ok"}

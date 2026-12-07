"""ProductSpy Pro API — Daily Winners.

Mounted at /api/v1 to match NEXT_PUBLIC_API_URL in the frontend.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from . import config, db, migrate
from .routers import admin, billing, events, images, partners, quotes, research, users, watchlist, winners


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    # Bring the schema up to date before serving. Idempotent and
    # ledger-tracked, so this is a no-op when current. A failure aborts
    # startup; Render then keeps the previous version live.
    if config.MIGRATE_ON_START and db.is_connected():
        await migrate.apply_all()
    yield
    await db.disconnect()


app = FastAPI(
    title="ProductSpy Pro API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs",
)

app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-PS-Fbc", "X-PS-Consent"],
    expose_headers=["Content-Disposition"],   # download file names (CSV exports)
)

for r in (users.router, winners.router, research.router, partners.router, watchlist.router, billing.router,
          quotes.router, images.router, events.router, admin.router):
    app.include_router(r, prefix=config.API_PREFIX)


@app.get("/health", tags=["meta"])
async def health() -> dict[str, object]:
    return {"ok": True, "database": await db.healthy()}

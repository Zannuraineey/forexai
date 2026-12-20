from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.logging import logger
from app.core.database import init_db
from app.api import api_router
from app.services.market_data import get_market_data_provider, IngestionWorker
from app.services.notifications import get_economic_event_worker
from app.services.notifications.telegram_bot_worker import get_telegram_bot_worker
from app.services.daily_profile.profile_monitor_worker import get_daily_profile_worker
from app.services.rbp.rbp_monitor_worker import get_rbp_worker

ingestion_worker: IngestionWorker | None = None

def get_ingestion_worker() -> IngestionWorker | None:
    return ingestion_worker

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info(f"Starting {settings.PROJECT_NAME} in [{settings.ENVIRONMENT}] mode...")
    await init_db()

    if settings.ENVIRONMENT != "test":
        provider = get_market_data_provider(settings.DEFAULT_PROVIDER)
        global ingestion_worker
        ingestion_worker = IngestionWorker(provider=provider)
        await ingestion_worker.start()

        # Launch automated economic news & pre-release event notification worker
        event_worker = get_economic_event_worker()
        await event_worker.start()

        # Monitor Asia / London / NY daily profiles for watchlist signals
        profile_worker = get_daily_profile_worker()
        await profile_worker.start()

        # Monitor all added instruments for RBP (Key Level Rejected + BO Formed) -> FCM + Telegram
        rbp_worker = get_rbp_worker()
        await rbp_worker.start()

        # Sync Telegram Bot Menu commands & listen for /rbp, /profile, /news, /session, /status
        tg_bot_worker = get_telegram_bot_worker()
        await tg_bot_worker.start()

    yield

    # Shutdown
    logger.info("Initiating graceful shutdown...")
    tg_bot_worker = get_telegram_bot_worker()
    await tg_bot_worker.stop()
    rbp_worker = get_rbp_worker()
    await rbp_worker.stop()
    profile_worker = get_daily_profile_worker()
    await profile_worker.stop()
    event_worker = get_economic_event_worker()
    await event_worker.stop()
    if ingestion_worker:
        await ingestion_worker.stop()
    logger.info("Shutdown completed.")

app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Forex AI Market Analysis Platform - Resilient Ingestion Engine",
    version="2.0.0",
    lifespan=lifespan
)

# Cross-Origin Resource Sharing
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_PREFIX)
# Also include health check at root /health for simple container pinging
from app.api.health import router as health_root_router
app.include_router(health_root_router)

@app.get("/")
async def root():
    return {
        "service": settings.PROJECT_NAME,
        "environment": settings.ENVIRONMENT,
        "docs": "/docs",
        "health": "/health"
    }

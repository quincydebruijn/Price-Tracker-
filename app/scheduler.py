"""Background scheduler for daily scraping."""
import asyncio
import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.database import SessionLocal
from app.models.tracked_product import TrackedProduct
from app.models.scrape_job import ScrapeJob
from app.services.scraper_service import ScraperService
from app.services.beam_sync_service import BeamSyncService

logger = logging.getLogger("pricetracker.scheduler")

scheduler = AsyncIOScheduler()


async def daily_scrape():
    """Scrape all active tracked products."""
    logger.info("=== Dagelijkse scrape gestart ===")
    db = SessionLocal()
    try:
        products = db.query(TrackedProduct).filter_by(is_active=True).all()
        if not products:
            logger.info("Geen producten om te scrapen")
            return

        job = ScrapeJob(
            status="running",
            total_products=len(products),
            started_at=datetime.utcnow(),
        )
        db.add(job)
        db.commit()

        service = ScraperService(db)
        for product in products:
            try:
                await service.scrape_product(product)
                job.scraped_count += 1
            except Exception as e:
                job.error_count += 1
                logger.error(f"Fout bij scrapen {product.competitor_url}: {e}")
            await asyncio.sleep(3)  # Rate limiting

        job.status = "completed"
        job.completed_at = datetime.utcnow()
        if job.started_at:
            job.duration_seconds = int((job.completed_at - job.started_at).total_seconds())
        db.commit()

        logger.info(
            f"=== Scrape klaar: {job.scraped_count}/{job.total_products} OK, "
            f"{job.error_count} fouten, {job.duration_seconds}s ==="
        )
    except Exception as e:
        logger.error(f"Scheduler fout: {e}")
    finally:
        db.close()


async def daily_beam_sync():
    """Sync articles from Beam."""
    logger.info("Beam sync gestart...")
    db = SessionLocal()
    try:
        service = BeamSyncService(db)
        result = await service.sync_articles()
        logger.info(f"Beam sync: {result}")
    except Exception as e:
        logger.error(f"Beam sync fout: {e}")
    finally:
        db.close()


def start_scheduler():
    """Start the background scheduler."""
    # Daily scrape at 3:00 AM
    scheduler.add_job(
        daily_scrape,
        CronTrigger(hour=3, minute=0),
        id="daily_scrape",
        name="Dagelijkse prijsscrape",
        replace_existing=True,
    )

    # Daily Beam sync at 2:30 AM (before scrape)
    scheduler.add_job(
        daily_beam_sync,
        CronTrigger(hour=2, minute=30),
        id="daily_beam_sync",
        name="Dagelijkse Beam sync",
        replace_existing=True,
    )

    scheduler.start()
    logger.info("Scheduler gestart - scrape elke dag om 03:00, Beam sync om 02:30")

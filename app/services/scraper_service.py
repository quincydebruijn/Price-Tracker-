"""Main scraping service that orchestrates scraping of competitor products."""
import asyncio
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.competitor import Competitor
from app.models.tracked_product import TrackedProduct
from app.models.price_history import PriceHistory
from app.models.scrape_job import ScrapeJob
from app.models.price_alert import PriceAlert
from app.scrapers.jsonld_scraper import JsonLdScraper
from app.scrapers.playwright_scraper import PlaywrightScraper


class ScraperService:
    def __init__(self, db: Session):
        self.db = db
        self.jsonld_scraper = JsonLdScraper()
        self.playwright_scraper = PlaywrightScraper()

    async def scrape_product(self, product: TrackedProduct) -> None:
        """Scrape a single tracked product and store the result."""
        competitor = product.competitor
        config = None
        needs_js = True

        if competitor.scraper_config:
            cfg = competitor.scraper_config
            config = {
                "price_selector": cfg.price_selector,
                "name_selector": cfg.name_selector,
                "stock_selector": cfg.stock_selector,
            }
            needs_js = cfg.needs_javascript

        # Try JSON-LD first (fast, no browser needed)
        if not needs_js:
            result = await self.jsonld_scraper.scrape(product.competitor_url, config)
        else:
            # Try without browser first, fall back to Playwright
            result = await self.jsonld_scraper.scrape(product.competitor_url, config)
            if not result.success or not result.price:
                result = await self.playwright_scraper.scrape(product.competitor_url, config)

        if result.success and result.price:
            # Check if price changed and create alert
            old_price = product.last_price
            product.last_price = result.price
            product.last_currency = result.currency
            product.last_scraped_at = datetime.utcnow()
            product.last_error = None
            product.consecutive_errors = 0

            if result.product_name and not product.competitor_product_name:
                product.competitor_product_name = result.product_name

            # Store price history
            history = PriceHistory(
                tracked_product_id=product.id,
                price=result.price,
                currency=result.currency,
                was_on_sale=result.was_on_sale,
                sale_price=result.sale_price,
                stock_status=result.stock_status,
                scraped_at=datetime.utcnow(),
            )
            self.db.add(history)

            # Check for price alert
            if product.beam_selling_price and result.price < product.beam_selling_price:
                diff = product.beam_selling_price - result.price
                pct = (diff / product.beam_selling_price * 100) if product.beam_selling_price else 0
                alert = PriceAlert(
                    tracked_product_id=product.id,
                    alert_type="competitor_lower",
                    my_price=product.beam_selling_price,
                    competitor_price=result.price,
                    price_difference=diff,
                    percentage_difference=pct,
                )
                self.db.add(alert)
        else:
            product.last_error = result.error
            product.consecutive_errors = (product.consecutive_errors or 0) + 1
            product.last_scraped_at = datetime.utcnow()

        self.db.commit()

    async def scrape_competitor(self, competitor_id: int) -> ScrapeJob:
        """Scrape all active products for a competitor."""
        competitor = self.db.query(Competitor).get(competitor_id)
        if not competitor:
            raise ValueError(f"Concurrent {competitor_id} niet gevonden")

        products = (
            self.db.query(TrackedProduct)
            .filter_by(competitor_id=competitor_id, is_active=True)
            .all()
        )

        job = ScrapeJob(
            competitor_id=competitor_id,
            status="running",
            total_products=len(products),
            started_at=datetime.utcnow(),
        )
        self.db.add(job)
        self.db.commit()

        delay_ms = 3000
        if competitor.scraper_config:
            delay_ms = competitor.scraper_config.request_delay_ms or 3000

        for product in products:
            try:
                await self.scrape_product(product)
                job.scraped_count += 1
            except Exception as e:
                job.error_count += 1
                if job.error_log:
                    job.error_log += f"\n{product.competitor_url}: {str(e)}"
                else:
                    job.error_log = f"{product.competitor_url}: {str(e)}"

            # Rate limiting - wait between requests
            await asyncio.sleep(delay_ms / 1000)

        job.status = "completed"
        job.completed_at = datetime.utcnow()
        if job.started_at:
            job.duration_seconds = int((job.completed_at - job.started_at).total_seconds())

        competitor.last_scraped_at = datetime.utcnow()
        self.db.commit()

        return job

    async def scrape_single_product(self, product_id: int) -> TrackedProduct:
        """Scrape a single product by ID."""
        product = self.db.query(TrackedProduct).get(product_id)
        if not product:
            raise ValueError(f"Product {product_id} niet gevonden")
        await self.scrape_product(product)
        return product

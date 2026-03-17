"""Scraper using Playwright headless browser for JavaScript-heavy sites."""
import json
from decimal import Decimal

from bs4 import BeautifulSoup

from app.scrapers.base_scraper import BaseScraper, ScrapeResult


class PlaywrightScraper(BaseScraper):
    """Uses headless Chromium for sites that require JavaScript."""

    async def scrape(self, url: str, config: dict | None = None) -> ScrapeResult:
        try:
            from playwright.async_api import async_playwright

            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                context = await browser.new_context(
                    locale="nl-NL",
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                )
                page = await context.new_page()

                await page.goto(url, wait_until="networkidle", timeout=30000)
                # Wait a bit for dynamic content
                await page.wait_for_timeout(2000)

                html = await page.content()
                await browser.close()

            # Now parse HTML same as JSON-LD scraper
            from app.scrapers.jsonld_scraper import JsonLdScraper
            jsonld = JsonLdScraper()
            soup = BeautifulSoup(html, "lxml")

            result = jsonld._extract_jsonld(soup, url)
            if result and result.price:
                return result

            result = jsonld._extract_opengraph(soup, url)
            if result and result.price:
                return result

            if config and config.get("price_selector"):
                result = jsonld._extract_css(soup, url, config)
                if result and result.price:
                    return result

            return ScrapeResult(url=url, success=False, error="Geen prijs gevonden (met browser)")

        except Exception as e:
            return ScrapeResult(url=url, success=False, error=f"Browser fout: {str(e)}")

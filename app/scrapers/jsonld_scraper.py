"""Scraper that extracts pricing from JSON-LD structured data.

Most Dutch webshops (Lightspeed, Shopify, WooCommerce) include JSON-LD
for SEO. This is the most reliable scraping method.
"""
import json
import re
from decimal import Decimal

import httpx
from bs4 import BeautifulSoup

from app.scrapers.base_scraper import BaseScraper, ScrapeResult

# Rotate user agents to look like normal browsers
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
]


class JsonLdScraper(BaseScraper):
    """Extracts product data from JSON-LD and Open Graph meta tags."""

    async def scrape(self, url: str, config: dict | None = None) -> ScrapeResult:
        try:
            html = await self._fetch_page(url)
            if not html:
                return ScrapeResult(url=url, success=False, error="Kon pagina niet laden")

            soup = BeautifulSoup(html, "lxml")

            # Try JSON-LD first (most reliable)
            result = self._extract_jsonld(soup, url)
            if result and result.price:
                return result

            # Fallback to Open Graph / meta tags
            result = self._extract_opengraph(soup, url)
            if result and result.price:
                return result

            # Fallback to CSS selectors if config provided
            if config and config.get("price_selector"):
                result = self._extract_css(soup, url, config)
                if result and result.price:
                    return result

            # Auto-detect: try common Dutch webshop price selectors
            result = self._extract_auto_detect(soup, url)
            if result and result.price:
                return result

            return ScrapeResult(url=url, success=False, error="Geen prijs gevonden op deze pagina")

        except Exception as e:
            return ScrapeResult(url=url, success=False, error=str(e))

    async def _fetch_page(self, url: str) -> str | None:
        """Fetch page HTML with httpx (no JS rendering)."""
        import random
        headers = {
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "nl-NL,nl;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        async with httpx.AsyncClient(follow_redirects=True, timeout=30.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                return resp.text
        return None

    def _extract_jsonld(self, soup: BeautifulSoup, url: str) -> ScrapeResult | None:
        """Extract product info from JSON-LD structured data."""
        scripts = soup.find_all("script", type="application/ld+json")
        for script in scripts:
            try:
                data = json.loads(script.string)
                # Handle @graph arrays
                if isinstance(data, list):
                    for item in data:
                        result = self._parse_jsonld_product(item, url)
                        if result:
                            return result
                elif isinstance(data, dict):
                    if data.get("@graph"):
                        for item in data["@graph"]:
                            result = self._parse_jsonld_product(item, url)
                            if result:
                                return result
                    else:
                        result = self._parse_jsonld_product(data, url)
                        if result:
                            return result
            except (json.JSONDecodeError, TypeError):
                continue
        return None

    def _parse_jsonld_product(self, data: dict, url: str) -> ScrapeResult | None:
        """Parse a JSON-LD Product object."""
        if not isinstance(data, dict):
            return None
        schema_type = data.get("@type", "")
        if schema_type not in ("Product", "IndividualProduct"):
            return None

        name = data.get("name")
        offers = data.get("offers", {})

        # Offers can be a list or single object
        if isinstance(offers, list):
            offers = offers[0] if offers else {}

        price = None
        currency = "EUR"
        sale_price = None
        stock_status = None

        if isinstance(offers, dict):
            price_val = offers.get("price") or offers.get("lowPrice")
            if price_val:
                price = ScrapeResult.parse_price(str(price_val))
            currency = offers.get("priceCurrency", "EUR")

            availability = offers.get("availability", "")
            if "InStock" in str(availability):
                stock_status = "in_stock"
            elif "OutOfStock" in str(availability):
                stock_status = "out_of_stock"
            elif "LimitedAvailability" in str(availability):
                stock_status = "limited"

        if price:
            return ScrapeResult(
                url=url,
                product_name=name,
                price=price,
                currency=currency,
                stock_status=stock_status,
                sale_price=sale_price,
            )
        return None

    def _extract_opengraph(self, soup: BeautifulSoup, url: str) -> ScrapeResult | None:
        """Extract product info from Open Graph meta tags."""
        price_tag = (
            soup.find("meta", property="product:price:amount")
            or soup.find("meta", property="og:price:amount")
        )
        if not price_tag:
            return None

        price = ScrapeResult.parse_price(price_tag.get("content", ""))
        if not price:
            return None

        currency_tag = (
            soup.find("meta", property="product:price:currency")
            or soup.find("meta", property="og:price:currency")
        )
        currency = currency_tag.get("content", "EUR") if currency_tag else "EUR"

        name_tag = soup.find("meta", property="og:title")
        name = name_tag.get("content") if name_tag else None

        return ScrapeResult(
            url=url,
            product_name=name,
            price=price,
            currency=currency,
        )

    def _extract_css(self, soup: BeautifulSoup, url: str, config: dict) -> ScrapeResult | None:
        """Extract product info using CSS selectors from config."""
        price_el = soup.select_one(config["price_selector"])
        if not price_el:
            return None

        price = ScrapeResult.parse_price(price_el.get_text())
        if not price:
            return None

        name = None
        if config.get("name_selector"):
            name_el = soup.select_one(config["name_selector"])
            if name_el:
                name = name_el.get_text(strip=True)

        stock_status = None
        if config.get("stock_selector"):
            stock_el = soup.select_one(config["stock_selector"])
            if stock_el:
                text = stock_el.get_text(strip=True).lower()
                if any(w in text for w in ("op voorraad", "in stock", "leverbaar", "beschikbaar")):
                    stock_status = "in_stock"
                elif any(w in text for w in ("uitverkocht", "out of stock", "niet leverbaar")):
                    stock_status = "out_of_stock"

        return ScrapeResult(
            url=url,
            product_name=name,
            price=price,
            stock_status=stock_status,
        )

    def _extract_auto_detect(self, soup: BeautifulSoup, url: str) -> ScrapeResult | None:
        """Auto-detect price using common CSS selectors from Dutch/EU webshops."""
        import re

        # Common price selectors used by Lightspeed, Shopify, WooCommerce, Magento, CCV, etc.
        price_selectors = [
            "[itemprop='price']",
            "[data-price]",
            ".product-price .price",
            ".product-price",
            ".price-new",
            ".current-price",
            ".product__price",
            ".price--current",
            "span.price",
            ".woocommerce-Price-amount",
            ".special-price .price",
            ".offer-price",
            "#product-price",
            ".product-info-price .price",
        ]

        price = None
        for selector in price_selectors:
            el = soup.select_one(selector)
            if el:
                # Check data-price attribute first
                data_price = el.get("data-price") or el.get("content")
                if data_price:
                    price = ScrapeResult.parse_price(str(data_price))
                if not price:
                    price = ScrapeResult.parse_price(el.get_text())
                if price and price > 0:
                    break
                price = None

        # Last resort: find price pattern near product title
        if not price:
            price_pattern = re.compile(r'€\s*(\d+[.,]\d{2})')
            for tag in soup.find_all(string=price_pattern):
                parent = tag.parent
                if parent and parent.name in ('span', 'div', 'p', 'strong', 'b'):
                    match = price_pattern.search(tag)
                    if match:
                        candidate = ScrapeResult.parse_price(match.group(1))
                        if candidate and candidate > 1:  # Skip €0,00
                            price = candidate
                            break

        if not price:
            return None

        # Try to find product name
        name = None
        for sel in ["h1", "[itemprop='name']", ".product-title", ".product-name", ".product__title"]:
            el = soup.select_one(sel)
            if el:
                name = el.get_text(strip=True)
                break

        # Try to find stock status
        stock_status = None
        stock_text = ""
        for sel in [".stock", ".availability", "[itemprop='availability']", ".product-stock"]:
            el = soup.select_one(sel)
            if el:
                stock_text = el.get_text(strip=True).lower()
                break
        if not stock_text:
            # Search for common Dutch stock phrases
            for tag in soup.find_all(string=re.compile(r'(op voorraad|leverbaar|uitverkocht|niet leverbaar)', re.I)):
                stock_text = tag.strip().lower()
                break
        if stock_text:
            if any(w in stock_text for w in ("op voorraad", "in stock", "leverbaar", "beschikbaar")):
                stock_status = "in_stock"
            elif any(w in stock_text for w in ("uitverkocht", "out of stock", "niet leverbaar")):
                stock_status = "out_of_stock"

        return ScrapeResult(
            url=url,
            product_name=name,
            price=price,
            stock_status=stock_status,
        )

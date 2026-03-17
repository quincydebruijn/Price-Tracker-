"""Base scraper class that all scrapers inherit from."""
import re
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class ScrapeResult:
    """Result of scraping a single product page."""
    url: str
    product_name: str | None = None
    price: Decimal | None = None
    currency: str = "EUR"
    was_on_sale: bool = False
    sale_price: Decimal | None = None
    stock_status: str | None = None  # in_stock, out_of_stock, limited, unknown
    error: str | None = None
    success: bool = True

    @staticmethod
    def parse_price(text: str) -> Decimal | None:
        """Parse a price string like '€ 24,95' or '24.95' into Decimal."""
        if not text:
            return None
        # Remove currency symbols and whitespace
        cleaned = re.sub(r'[€$£\s]', '', text.strip())
        # Handle Dutch format: 1.234,56 -> 1234.56
        if ',' in cleaned and '.' in cleaned:
            cleaned = cleaned.replace('.', '').replace(',', '.')
        elif ',' in cleaned:
            cleaned = cleaned.replace(',', '.')
        try:
            return Decimal(cleaned)
        except Exception:
            return None


class BaseScraper:
    """Base class for all scrapers."""

    async def scrape(self, url: str, config: dict | None = None) -> ScrapeResult:
        """Scrape a single product URL. Override in subclasses."""
        raise NotImplementedError

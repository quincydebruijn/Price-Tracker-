"""Google search service - zoekt producten op het internet en ontdekt nieuwe concurrenten."""
import re
import asyncio
from decimal import Decimal
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.config import settings
from app.models.competitor import Competitor
from app.models.scraper_config import ScraperConfig
from app.models.beam_article import BeamArticle
from app.models.tracked_product import TrackedProduct
from app.models.product_suggestion import ProductSuggestion
from app.services.suggestion_service import parse_specs, build_google_query


def _build_specs_description(specs: dict) -> str:
    """Maak een gedetailleerde specs beschrijving voor Gemini prompt."""
    parts = []
    if specs.get("product_type"):
        parts.append("Type: " + specs["product_type"])
    if specs.get("voltage"):
        parts.append("Voltage: " + str(int(specs["voltage"])) + "V")
    if specs.get("wattage"):
        w = specs["wattage"]
        label = "Vermogen: " + str(w) + "W"
        if specs.get("wattage_is_per_meter"):
            label += " per meter"
        parts.append(label)
    if specs.get("led_count"):
        parts.append("LEDs: " + str(int(specs["led_count"])) + " per meter")
    if specs.get("lumen"):
        lm = specs["lumen"]
        label = "Lumen: " + str(int(lm))
        if specs.get("lumen_is_per_meter"):
            label += " per meter"
        parts.append(label)
    if specs.get("ip_rating"):
        parts.append("IP" + str(int(specs["ip_rating"])))
    if specs.get("cri"):
        parts.append("CRI>" + str(int(specs["cri"])))
    if specs.get("color_temp_k"):
        parts.append(str(int(specs["color_temp_k"])) + "K")
    if specs.get("color"):
        parts.append("Kleur: " + specs["color"])
    if specs.get("led_type"):
        parts.append("LED chip: SMD" + str(int(specs["led_type"])))
    if specs.get("length_m"):
        parts.append("Lengte: " + str(specs["length_m"]) + "m")
    return ", ".join(parts) if parts else "Geen specs herkend"


# Sites die we moeten overslaan (geen webshops)
SKIP_DOMAINS = {
    "youtube.com", "facebook.com", "instagram.com", "twitter.com", "x.com",
    "linkedin.com", "pinterest.com", "tiktok.com", "wikipedia.org",
    "reddit.com", "amazon.com", "amazon.nl", "amazon.de",
    "bol.com", "marktplaats.nl", "google.com", "google.nl",
    "led-gigant.nl", "ledgigant.nl",  # Onze eigen sites
}


async def google_search_products(query: str, our_specs: dict, num_results: int = 15) -> list[dict]:
    """Zoek producten via Gemini met Google Search grounding.

    Gemini zoekt zelf op Google en geeft resultaten terug met URLs.
    Returns lijst van {url, title, domain, base_url, score, reason} dicts.
    """
    import httpx
    from app.services.gemini_service import GEMINI_URL, _parse_gemini_response

    if not settings.gemini_api_key:
        return []

    specs_desc = _build_specs_description(our_specs)

    prompt = (
        "Zoek op internet naar webshops die dit product verkopen: " + query + "\n"
        "Specificaties: " + specs_desc + "\n\n"
        "BELANGRIJK voor matching:\n"
        "- Product type MOET kloppen (LED strip zoekt alleen LED strips, geen spots of voedingen)\n"
        "- Voltage MOET kloppen (12V is NIET 24V)\n"
        "- Focus op: vermogen per meter, LEDs per meter, IP waarde, CRI waarde, kleurtemperatuur\n"
        "- Kleine afwijkingen OK: 9W vs 10W, IP20 vs IP22, CRI80 vs CRI90\n\n"
        "Geef per gevonden product: URL, productnaam, domein, prijs en match score.\n"
        "Alleen echte productpagina URLs van webshops (geen bol.com, amazon, ebay, marktplaats).\n"
        "Geen categorieoverzichten, alleen specifieke productpaginas.\n\n"
        'Antwoord in JSON: {"results": [{"url": "https://shop.nl/product/...", "title": "productnaam", '
        '"domain": "shop.nl", "price": 29.95, "score": 85, "reason": "waarom dit matcht"}, ...]}'
    )

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                GEMINI_URL,
                params={"key": settings.gemini_api_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "tools": [{"google_search": {}}],
                },
            )

            if resp.status_code != 200:
                return []

            data = resp.json()
            candidate = data.get("candidates", [{}])[0]
            content = candidate.get("content", {})
            parts = content.get("parts", [])

            # Haal tekst uit parts
            text = ""
            for part in parts:
                if "text" in part:
                    text += part["text"]

            # Parse JSON resultaten
            parsed = _parse_gemini_response(text)
            gemini_results = parsed.get("results", []) if parsed else []

            # Haal ook de grounding chunks (echte URLs van Google)
            grounding = candidate.get("groundingMetadata", {})
            chunks = grounding.get("groundingChunks", [])

            # Combineer: gebruik grounding chunks voor echte URLs
            # en Gemini text voor scores/matching
            results = []
            seen_domains = set()

            # Eerst de Gemini JSON resultaten (als die echte URLs hebben)
            for gr in gemini_results:
                url = gr.get("url", "")
                if not url or "vertexaisearch" in url:
                    continue
                parsed_url = urlparse(url)
                domain = parsed_url.netloc.lower().removeprefix("www.")
                if any(skip in domain for skip in SKIP_DOMAINS):
                    continue
                if domain in seen_domains:
                    continue
                seen_domains.add(domain)
                results.append({
                    "url": url,
                    "title": gr.get("title", ""),
                    "domain": domain,
                    "base_url": parsed_url.scheme + "://" + parsed_url.netloc,
                    "gemini_score": gr.get("score", 50),
                    "gemini_match": True,
                    "gemini_reason": gr.get("reason", "Gevonden via Google"),
                })

            # Aanvullen met grounding chunks (voor domeinen die we misten)
            for ch in chunks:
                web = ch.get("web", {})
                chunk_domain = web.get("title", "").lower()
                chunk_url = web.get("uri", "")

                if not chunk_domain or chunk_domain in seen_domains:
                    continue
                if any(skip in chunk_domain for skip in SKIP_DOMAINS):
                    continue

                seen_domains.add(chunk_domain)
                # We hebben alleen het domein, niet de product-URL
                # Sla op met de redirect URL (die verwijst naar het echte product)
                if chunk_url:
                    results.append({
                        "url": chunk_url,
                        "title": web.get("title", chunk_domain),
                        "domain": chunk_domain,
                        "base_url": "https://" + chunk_domain,
                        "gemini_score": 40,
                        "gemini_match": True,
                        "gemini_reason": "Gevonden via Google (domein: " + chunk_domain + ")",
                    })

            return results[:num_results]

    except Exception:
        return []


class GoogleSearchService:
    def __init__(self, db: Session):
        self.db = db

    async def search_and_suggest(
        self,
        beam_article_id: int,
        on_progress: callable = None,
    ) -> list[ProductSuggestion]:
        """Zoek op Google naar dit product en maak suggesties.

        - Vindt webshops die het product verkopen
        - Maakt automatisch nieuwe concurrenten aan
        - Laat Gemini de resultaten filteren
        """
        article = self.db.query(BeamArticle).filter_by(beam_id=beam_article_id).first()
        if not article:
            return []

        specs = parse_specs(article.article_name, beam_category=article.category_1)
        query = build_google_query(article.article_name, specs)

        if on_progress:
            await on_progress(1, 2, "Google + Gemini AI", "Zoeken op internet: " + query)

        # Stap 1: Gemini zoekt via Google en filtert meteen
        google_results = await google_search_products(query, specs)

        if not google_results:
            if on_progress:
                await on_progress(1, 2, "Google + Gemini AI", "Geen resultaten gevonden")
            return []

        filtered = [r for r in google_results if r.get("gemini_match", False)]

        if on_progress:
            await on_progress(1, 2, "Google + Gemini AI", str(len(filtered)) + " webshops gevonden")

        # Stap 2: Suggesties aanmaken, concurrenten auto-aanmaken
        if on_progress:
            await on_progress(2, 2, "Opslaan", "Suggesties aanmaken...")

        # Bestaande URLs ophalen
        existing_urls = set()
        for tp in self.db.query(TrackedProduct).filter_by(beam_article_id=beam_article_id).all():
            existing_urls.add(tp.competitor_url)
        for ps in self.db.query(ProductSuggestion).filter_by(beam_article_id=beam_article_id).filter(
            ProductSuggestion.status != "rejected"
        ).all():
            existing_urls.add(ps.competitor_url)

        new_suggestions = []

        for result in filtered:
            url = result.get("url", "")
            if url in existing_urls:
                continue

            domain = result.get("domain", "")
            base_url = result.get("base_url", "")

            if not domain:
                parsed = urlparse(url)
                domain = parsed.netloc.lower().removeprefix("www.")
                base_url = parsed.scheme + "://" + parsed.netloc

            competitor = self._get_or_create_competitor(domain, base_url)

            score = result.get("gemini_score", 50)
            reason = result.get("gemini_reason", "Gevonden via Google")
            reasons = [reason] if reason else ["Gevonden via Google"]
            price_val = result.get("price")

            suggestion = ProductSuggestion(
                beam_article_id=beam_article_id,
                beam_article_name=article.article_name,
                competitor_id=competitor.id,
                competitor_url=url,
                competitor_product_name=result.get("title", ""),
                competitor_price=Decimal(str(price_val)) if price_val else None,
                competitor_currency="EUR",
                match_score=Decimal(str(score)),
                match_reasons=reasons,
                status="pending",
            )
            self.db.add(suggestion)
            new_suggestions.append(suggestion)
            existing_urls.add(url)

        self.db.commit()

        if on_progress:
            await on_progress(2, 2, "Klaar", str(len(new_suggestions)) + " nieuwe suggesties")

        return new_suggestions

    def _get_or_create_competitor(self, domain: str, base_url: str) -> Competitor:
        """Haal concurrent op of maak automatisch aan."""
        from sqlalchemy import func

        competitor = (
            self.db.query(Competitor)
            .filter(func.replace(func.lower(Competitor.base_url), "www.", "").like("%" + domain + "%"))
            .first()
        )
        if not competitor:
            competitor = Competitor(
                name=domain,
                base_url=base_url,
                scrape_interval_hours=24,
                notes="Automatisch aangemaakt via Google Search",
            )
            self.db.add(competitor)
            self.db.flush()
            config = ScraperConfig(
                competitor_id=competitor.id,
                config_type="auto",
                needs_javascript=False,
                request_delay_ms=3000,
            )
            self.db.add(config)
            self.db.flush()

        return competitor

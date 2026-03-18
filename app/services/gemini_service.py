"""Gemini AI service voor slimme product matching.

Stuurt productpagina-inhoud naar Gemini om specs te extraheren
en te vergelijken met ons eigen artikel.
"""
import json
import re
import httpx
from decimal import Decimal

from app.config import settings


GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"


async def analyze_product_match(
    our_article_name: str,
    our_specs: dict,
    competitor_page_text: str,
    competitor_url: str,
) -> dict | None:
    """Vraag Gemini om een concurrent-productpagina te analyseren en te vergelijken.

    Returns dict met:
        match: bool - is dit hetzelfde type product?
        score: int 0-100 - hoe goed matcht het?
        product_name: str - productnaam van concurrent
        price: float|None - prijs gevonden op pagina
        specs_found: dict - specs gevonden op de pagina
        reasons: list[str] - waarom het wel/niet matcht
    """
    if not settings.gemini_api_key:
        return None

    # Beperk pagina-tekst tot ~4000 chars om tokens te besparen
    page_text = _clean_page_text(competitor_page_text)

    # Bouw specs beschrijving
    specs_desc = _specs_to_text(our_specs)

    prompt = (
        "Je bent een LED-verlichting product specialist. Vergelijk een productpagina met ons artikel.\n\n"
        "ONS ARTIKEL:\nNaam: " + our_article_name + "\nSpecs: " + specs_desc + "\n\n"
        "CONCURRENT PAGINA (" + competitor_url + "):\n" + page_text + "\n\n"
        "TAAK:\n"
        "1. Is dit HETZELFDE TYPE product? (allebei strips, of allebei voedingen etc). Ander type = score 0.\n"
        "2. Vergelijk specs. Kleine afwijkingen OK (9W vs 10W, IP65 vs IP67).\n"
        "3. Voltage MOET kloppen (12V is NIET 24V).\n\n"
        'Antwoord ALLEEN in JSON: {"match": true, "score": 85, "product_name": "naam", '
        '"price": 45.99, "product_type": "strip", '
        '"specs_found": {"voltage": 24, "wattage": 12, "ip_rating": 67, "led_type": "5050", "color": "rgb", "length_m": 10}, '
        '"reasons": ["reden 1", "reden 2"]}'
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                GEMINI_URL,
                params={"key": settings.gemini_api_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                },
            )

            if resp.status_code != 200:
                return None

            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]

            # Parse JSON uit het antwoord
            return _parse_gemini_response(text)

    except Exception:
        return None


async def analyze_search_results(
    our_article_name: str,
    our_specs: dict,
    search_results: list[dict],
) -> list[dict]:
    """Laat Gemini een lijst zoekresultaten filteren op relevantie.

    Veel sneller dan per pagina analyseren - 1 API call voor alle resultaten.
    Returns gefilterde en gescoorde lijst.
    """
    if not settings.gemini_api_key or not search_results:
        return search_results

    specs_desc = _specs_to_text(our_specs)

    # Maak een genummerde lijst van de resultaten
    lines = []
    for i, r in enumerate(search_results[:20]):
        name = r.get("name", "?")[:100]
        price = "E" + str(r["price"]) if r.get("price") else "?"
        lines.append(str(i + 1) + ". " + name + " - " + price)
    results_text = "\n".join(lines)

    # Bouw prompt zonder f-string om brace-problemen te vermijden
    prompt = (
        "Je bent een LED-verlichting product specialist. Filter zoekresultaten.\n\n"
        "ONS ARTIKEL:\nNaam: " + our_article_name + "\nSpecs: " + specs_desc + "\n\n"
        "ZOEKRESULTATEN:\n" + results_text + "\n\n"
        "TAAK: Beoordeel elk resultaat. Is dit HETZELFDE TYPE product met vergelijkbare specs?\n"
        "- Product type MOET kloppen (LED strip is NIET spot, voeding, profiel, controller etc)\n"
        "- Voltage MOET kloppen (12V is NIET 24V)\n"
        "- Focus op: vermogen per meter, LEDs per meter, IP waarde, CRI, kleurtemperatuur\n"
        "- Kleine spec-afwijkingen zijn OK (9W vs 10W, IP20 vs IP22, CRI80 vs CRI90)\n\n"
        'Antwoord ALLEEN in JSON: {"results": [{"index": 1, "score": 85, "match": true, "reason": "korte reden"}, ...]}\n'
        "Alleen resultaten met score > 20. Laat de rest weg."
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                GEMINI_URL,
                params={"key": settings.gemini_api_key},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                },
            )

            if resp.status_code != 200:
                return search_results

            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]

            parsed = _parse_gemini_response(text)
            if not parsed or "results" not in parsed:
                return search_results

            # Verrijk de originele resultaten met Gemini scores
            gemini_map = {}
            for gr in parsed["results"]:
                idx = gr.get("index", 0) - 1  # 1-indexed naar 0-indexed
                if 0 <= idx < len(search_results):
                    gemini_map[idx] = gr

            enriched = []
            for i, r in enumerate(search_results):
                if i in gemini_map:
                    gm = gemini_map[i]
                    r["gemini_score"] = gm.get("score", 0)
                    r["gemini_match"] = gm.get("match", False)
                    r["gemini_reason"] = gm.get("reason", "")
                    enriched.append(r)

            # Sorteer op Gemini score (hoogste eerst)
            enriched.sort(key=lambda x: x.get("gemini_score", 0), reverse=True)
            return enriched

    except Exception:
        return search_results


async def analyze_product_page(
    our_article_name: str,
    our_specs: dict,
    page_url: str,
) -> dict | None:
    """Bezoek een productpagina en analyseer met Gemini.

    Combinatie van Playwright (pagina ophalen) + Gemini (analyseren).
    """
    if not settings.gemini_api_key:
        return None

    # Haal pagina op
    page_text = await _fetch_page_text(page_url)
    if not page_text:
        return None

    return await analyze_product_match(our_article_name, our_specs, page_text, page_url)


def _specs_to_text(specs: dict) -> str:
    """Maak een leesbare tekst van specs dict."""
    parts = []
    if specs.get("product_type"):
        parts.append(f"Type: {specs['product_type']}")
    if specs.get("voltage"):
        parts.append(f"Voltage: {int(specs['voltage'])}V")
    if specs.get("wattage"):
        parts.append(f"Wattage: {specs['wattage']}W")
    if specs.get("led_type"):
        parts.append(f"LED chip: {int(specs['led_type'])}")
    if specs.get("color"):
        parts.append(f"Kleur: {specs['color']}")
    if specs.get("ip_rating"):
        parts.append(f"IP{int(specs['ip_rating'])}")
    if specs.get("length_m"):
        parts.append(f"Lengte: {specs['length_m']}m")
    if specs.get("color_temp_k"):
        parts.append(f"Kleurtemp: {int(specs['color_temp_k'])}K")
    if specs.get("lumen"):
        parts.append(f"Lumen: {int(specs['lumen'])}lm")
    return ", ".join(parts) if parts else "Geen specs herkend"


def _clean_page_text(html: str) -> str:
    """Haal relevante tekst uit HTML, beperk tot ~4000 chars."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")

    # Verwijder scripts, styles, nav, footer
    for tag in soup.find_all(["script", "style", "nav", "footer", "header", "noscript"]):
        tag.decompose()

    # Haal tekst op
    text = soup.get_text(separator="\n", strip=True)

    # Verwijder lege regels en overmatige whitespace
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    text = "\n".join(lines)

    # Beperk tot ~4000 chars
    if len(text) > 4000:
        text = text[:4000] + "..."

    return text


def _parse_gemini_response(text: str) -> dict | None:
    """Parse JSON uit Gemini response (kan markdown code blocks bevatten)."""
    # Strip markdown code blocks
    text = text.strip()
    if text.startswith("```"):
        # Verwijder ```json en ```
        text = re.sub(r'^```(?:json)?\s*', '', text)
        text = re.sub(r'\s*```$', '', text)

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Probeer JSON te vinden in de tekst
        match = re.search(r'\{[\s\S]*\}', text)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                pass
    return None


async def _fetch_page_text(url: str) -> str | None:
    """Haal paginatekst op met httpx (snel, geen browser)."""
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept-Language": "nl-NL,nl;q=0.9",
            }
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                return _clean_page_text(resp.text)
    except Exception:
        pass
    return None

"""Service voor product suggesties - zoekt soortgelijke producten bij concurrenten."""
import re
import asyncio
from decimal import Decimal
from datetime import datetime
from urllib.parse import urlencode, urlparse

from sqlalchemy.orm import Session

from app.models.beam_article import BeamArticle
from app.models.competitor import Competitor
from app.models.tracked_product import TrackedProduct
from app.models.product_suggestion import ProductSuggestion


# --- SPEC PARSING ---

# LED-specifieke specs die we uit titels halen
SPEC_PATTERNS = {
    "voltage": re.compile(r'\b(\d{1,3})\s*V(?:DC|AC)?\b', re.I),
    "wattage": re.compile(r'\b(\d+(?:[.,]\d+)?)\s*[wW]\b'),
    "length_m": re.compile(r'\b(\d+(?:[.,]\d+)?)\s*(?:m|meter|mtr)\b', re.I),
    "length_cm": re.compile(r'\b(\d+(?:[.,]\d+)?)\s*cm\b', re.I),
    "length_mm": re.compile(r'\b(\d+(?:[.,]\d+)?)\s*mm\b', re.I),
    "ip_rating": re.compile(r'\bIP\s*(\d{2})\b', re.I),
    "led_type": re.compile(r'\b(2835|3528|5050|5630|5730|2216|2110|3014|4014)\b'),
    "color_temp_k": re.compile(r'\b(\d{4})\s*[kK]\b'),
    "lumen": re.compile(r'\b(\d+)\s*(?:lm|lumen)\b', re.I),
    "cri": re.compile(r'\bCRI\s*>?\s*(\d{2})\b', re.I),
    "led_count": re.compile(r'\b(\d+)\s*(?:leds?|LEDs?)\s*/?\s*(?:m|meter)\b', re.I),
}

COLOR_KEYWORDS = {
    "rgb": ["rgb"],
    "rgbw": ["rgbw"],
    "rgbww": ["rgbww"],
    "cct": ["cct", "tunable", "dual white"],
    "warm_wit": ["warm wit", "warm white", "ww", "2700k", "3000k"],
    "neutraal_wit": ["neutraal wit", "neutral white", "nw", "4000k"],
    "koel_wit": ["koel wit", "cool white", "cw", "6000k", "6500k"],
}

PRODUCT_TYPES = {
    "strip": ["strip", "ledstrip", "led strip", "led-strip", "tape", "band"],
    "profiel": ["profiel", "profile", "aluminium profiel", "alu profiel", "extrusion"],
    "controller": ["controller", "dimmer", "driver", "regelaar"],
    "voeding": ["voeding", "adapter", "transformator", "power supply", "trafo", "netdeel"],
    "connector": ["connector", "verbinder", "koppelstuk", "aansluiting"],
    "sensor": ["sensor", "detector", "bewegingssensor"],
    "spot": ["spot", "downlight", "inbouwspot"],
    "paneel": ["paneel", "panel", "led paneel", "led panel"],
    "lamp": ["lamp", "bulb", "gu10", "e27", "e14", "mr16"],
    "neon": ["neon", "neonflex", "neon flex", "flex"],
    "armatuur": ["armatuur", "fixture", "tl", "batten"],
}


def parse_specs(name: str) -> dict:
    """Haal specs uit een producttitel."""
    if not name:
        return {}

    name_lower = name.lower()
    specs = {}

    # Numerieke specs
    for key, pattern in SPEC_PATTERNS.items():
        match = pattern.search(name)
        if match:
            val = match.group(1).replace(",", ".")
            specs[key] = float(val)

    # Kleur
    for color, keywords in COLOR_KEYWORDS.items():
        if any(kw in name_lower for kw in keywords):
            specs["color"] = color
            break

    # Product type
    for ptype, keywords in PRODUCT_TYPES.items():
        if any(kw in name_lower for kw in keywords):
            specs["product_type"] = ptype
            break

    # Dimbaar
    if any(w in name_lower for w in ("dimbaar", "dimmable", "dim")):
        specs["dimmable"] = True

    return specs


def build_search_terms(name: str, specs: dict) -> list[str]:
    """Maak zoektermen op basis van artikelnaam en specs.

    Returns meerdere zoekstrategieën van specifiek naar breed.
    """
    terms = []

    # Strategie 1: Belangrijkste woorden uit de titel (zonder stopwoorden)
    stopwords = {"de", "het", "een", "voor", "met", "van", "en", "of", "in", "per", "led", "-", "/"}
    words = [w for w in name.split() if w.lower() not in stopwords and len(w) > 1]
    # Neem max 6 woorden (te lang = geen resultaten)
    if words:
        terms.append(" ".join(words[:6]))

    # Strategie 2: Product type + belangrijkste specs
    parts = []
    if specs.get("product_type"):
        type_names = {"strip": "LED strip", "profiel": "LED profiel", "controller": "LED controller",
                      "voeding": "LED voeding", "connector": "LED connector", "spot": "LED spot",
                      "paneel": "LED paneel", "neon": "LED neon flex", "lamp": "LED lamp",
                      "armatuur": "LED armatuur", "sensor": "sensor"}
        parts.append(type_names.get(specs["product_type"], specs["product_type"]))

    if specs.get("led_type"):
        parts.append(str(int(specs["led_type"])))
    if specs.get("color"):
        color_names = {"rgb": "RGB", "rgbw": "RGBW", "rgbww": "RGBWW", "cct": "CCT",
                       "warm_wit": "warm wit", "neutraal_wit": "neutraal wit", "koel_wit": "koel wit"}
        parts.append(color_names.get(specs["color"], specs["color"]))
    if specs.get("voltage"):
        parts.append(f"{int(specs['voltage'])}V")
    if specs.get("length_m"):
        parts.append(f"{specs['length_m']}m")
    if specs.get("ip_rating"):
        parts.append(f"IP{int(specs['ip_rating'])}")

    if len(parts) >= 2:
        terms.append(" ".join(parts))

    # Strategie 3: Nog breder - alleen type + een spec
    if specs.get("product_type") and len(parts) > 2:
        terms.append(" ".join(parts[:3]))

    return terms


def calculate_match_score(our_specs: dict, their_name: str) -> tuple[float, list[str]]:
    """Bereken hoe goed een concurrent-product matcht met onze specs.

    Returns (score 0-100, list of match reasons).
    """
    if not our_specs or not their_name:
        return 0, []

    their_specs = parse_specs(their_name)
    reasons = []
    score = 0
    max_score = 0

    # Product type (zwaarste weging)
    if our_specs.get("product_type"):
        max_score += 30
        if their_specs.get("product_type") == our_specs["product_type"]:
            score += 30
            reasons.append(f"Zelfde type: {our_specs['product_type']}")
        elif their_specs.get("product_type"):
            # Ander type = grote penalty
            pass
        else:
            # Type niet herkend bij concurrent, geef halve punten
            score += 10

    # Voltage
    if our_specs.get("voltage"):
        max_score += 20
        if their_specs.get("voltage") == our_specs["voltage"]:
            score += 20
            reasons.append(f"Voltage: {int(our_specs['voltage'])}V")
        elif their_specs.get("voltage"):
            reasons.append(f"Ander voltage: {int(their_specs['voltage'])}V vs {int(our_specs['voltage'])}V")

    # LED type
    if our_specs.get("led_type"):
        max_score += 15
        if their_specs.get("led_type") == our_specs["led_type"]:
            score += 15
            reasons.append(f"LED type: {int(our_specs['led_type'])}")

    # Kleur
    if our_specs.get("color"):
        max_score += 15
        if their_specs.get("color") == our_specs["color"]:
            score += 15
            reasons.append(f"Kleur: {our_specs['color']}")

    # IP rating
    if our_specs.get("ip_rating"):
        max_score += 10
        if their_specs.get("ip_rating") == our_specs["ip_rating"]:
            score += 10
            reasons.append(f"IP{int(our_specs['ip_rating'])}")

    # Lengte
    if our_specs.get("length_m"):
        max_score += 10
        if their_specs.get("length_m") == our_specs["length_m"]:
            score += 10
            reasons.append(f"Lengte: {our_specs['length_m']}m")

    # Wattage (bonus)
    if our_specs.get("wattage") and their_specs.get("wattage"):
        diff_pct = abs(our_specs["wattage"] - their_specs["wattage"]) / our_specs["wattage"]
        if diff_pct < 0.1:
            score += 5
            reasons.append(f"Wattage: ~{our_specs['wattage']}W")

    # Titel overeenkomst (bonus) - hoeveel woorden komen overeen
    our_words = set(re.findall(r'\b\w{3,}\b', our_specs.get("_original_name", "").lower()))
    their_words = set(re.findall(r'\b\w{3,}\b', their_name.lower()))
    common = our_words & their_words
    stopwords = {"led", "strip", "voor", "met", "the", "and", "voor"}
    common -= stopwords
    if len(common) >= 2:
        bonus = min(len(common) * 3, 15)
        score += bonus
        if bonus >= 6:
            reasons.append(f"Titel match: {', '.join(list(common)[:3])}")

    # Normaliseer naar 0-100
    if max_score > 0:
        normalized = (score / (max_score + 15)) * 100  # +15 voor bonus mogelijkheden
    else:
        normalized = min(score, 100)

    return round(min(normalized, 100), 1), reasons


# --- ZOEKEN OP CONCURRENT SITES ---

SEARCH_URL_PATTERNS = [
    "{base}/search?q={q}",
    "{base}/zoeken?q={q}",
    "{base}/?s={q}",                             # WordPress/WooCommerce
    "{base}/catalogsearch/result/?q={q}",         # Magento
    "{base}/search?type=product&q={q}",           # Shopify
    "{base}/search?search={q}",
    "{base}/zoeken/?zoek={q}",
]


async def search_competitor_site(competitor: Competitor, search_terms: list[str], max_results: int = 20) -> list[dict]:
    """Zoek producten op een concurrent-website.

    Returns lijst van {url, name, price} dicts.
    """
    from playwright.async_api import async_playwright

    base = competitor.base_url.rstrip("/")
    all_products = {}

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            locale="nl-NL",
            viewport={"width": 1280, "height": 900},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )

        for terms in search_terms:
            if len(all_products) >= max_results:
                break

            # Probeer verschillende zoek-URL patronen
            found = False
            for pattern in SEARCH_URL_PATTERNS:
                if found or len(all_products) >= max_results:
                    break

                search_url = pattern.format(base=base, q=terms.replace(" ", "+"))

                try:
                    page = await context.new_page()
                    resp = await page.goto(search_url, wait_until="networkidle", timeout=15000)

                    # Check of we op een echte zoekresultaten pagina zijn (niet 404/redirect naar home)
                    if not resp or resp.status >= 400:
                        await page.close()
                        continue

                    await page.wait_for_timeout(1500)

                    # Probeer producten te vinden via veelvoorkomende HTML structuren
                    products = await _extract_search_results(page, base)

                    if products:
                        found = True
                        for prod in products:
                            url = prod["url"]
                            if url not in all_products:
                                all_products[url] = prod

                    await page.close()

                except Exception:
                    try:
                        await page.close()
                    except Exception:
                        pass
                    continue

            # Rate limiting
            await asyncio.sleep(2)

        await browser.close()

    return list(all_products.values())[:max_results]


async def _extract_search_results(page, base_url: str) -> list[dict]:
    """Haal producten uit een zoekresultaten pagina."""
    products = []

    # Methode 1: JSON-LD product listings
    try:
        jsonld_products = await page.evaluate("""
            () => {
                const scripts = document.querySelectorAll('script[type="application/ld+json"]');
                const products = [];
                scripts.forEach(s => {
                    try {
                        const data = JSON.parse(s.textContent);
                        const items = Array.isArray(data) ? data : data['@graph'] || [data];
                        items.forEach(item => {
                            if (item['@type'] === 'Product' || item['@type'] === 'ItemList') {
                                if (item['@type'] === 'ItemList' && item.itemListElement) {
                                    item.itemListElement.forEach(li => {
                                        const prod = li.item || li;
                                        if (prod.name && prod.url) {
                                            const offers = prod.offers || {};
                                            const offer = Array.isArray(offers) ? offers[0] : offers;
                                            products.push({
                                                name: prod.name,
                                                url: prod.url,
                                                price: offer.price || offer.lowPrice || null,
                                            });
                                        }
                                    });
                                } else if (item.name && item.url) {
                                    const offers = item.offers || {};
                                    const offer = Array.isArray(offers) ? offers[0] : offers;
                                    products.push({
                                        name: item.name,
                                        url: item.url,
                                        price: offer.price || offer.lowPrice || null,
                                    });
                                }
                            }
                        });
                    } catch {}
                });
                return products;
            }
        """)
        if jsonld_products:
            for p in jsonld_products[:20]:
                url = p.get("url", "")
                if url and not url.startswith("http"):
                    url = base_url.rstrip("/") + "/" + url.lstrip("/")
                if url and p.get("name"):
                    products.append({
                        "url": url,
                        "name": p["name"],
                        "price": float(p["price"]) if p.get("price") else None,
                    })
    except Exception:
        pass

    if products:
        return products

    # Methode 2: Product links met veelvoorkomende CSS patronen
    try:
        html_products = await page.evaluate("""
            () => {
                // Veelvoorkomende product card selectors
                const selectors = [
                    '.product-item a[href*="/product"]',
                    '.product-card a[href]',
                    '.products-grid .product a',
                    '.product-list .product a',
                    '.collection-products a.product',
                    '.product-grid-item a',
                    'a.product-link',
                    '.product a.title',
                    '.product-name a',
                    '.products .card a',
                    '[data-product-id] a',
                    '.search-results .product a',
                    '.woocommerce-LoopProduct-link',
                    'li.product a.woocommerce-LoopProduct-link',
                    '.product-item-link',
                    '.product-title a',
                    'h2.product-title a',
                    'h3.product-title a',
                    '.grid-product a',
                ];

                const found = new Map();

                for (const sel of selectors) {
                    const links = document.querySelectorAll(sel);
                    links.forEach(a => {
                        const href = a.href;
                        if (!href || href === '#' || found.has(href)) return;
                        // Skip category/filter links
                        if (href.includes('/categorie') || href.includes('/category') || href.includes('/filter') || href.includes('/page/')) return;

                        // Zoek productnaam
                        let name = '';
                        const titleEl = a.querySelector('h2, h3, h4, .title, .name, .product-title, .product-name');
                        if (titleEl) name = titleEl.textContent.trim();
                        if (!name) name = a.textContent.trim().substring(0, 200);

                        // Zoek prijs in of naast het element
                        let price = null;
                        const container = a.closest('.product, .product-item, .product-card, .grid-product, li') || a.parentElement;
                        if (container) {
                            const priceEl = container.querySelector('[itemprop="price"], .price, .product-price, [data-price]');
                            if (priceEl) {
                                const priceText = priceEl.getAttribute('content') || priceEl.getAttribute('data-price') || priceEl.textContent;
                                const match = priceText.match(/[\d]+[.,][\d]{2}/);
                                if (match) price = parseFloat(match[0].replace(',', '.'));
                            }
                        }

                        if (name && name.length > 3) {
                            found.set(href, { url: href, name: name.substring(0, 300), price });
                        }
                    });
                    if (found.size > 0) break;  // Stop als we resultaten hebben
                }

                // Fallback: zoek alle links met productnamen
                if (found.size === 0) {
                    const allLinks = document.querySelectorAll('a[href]');
                    allLinks.forEach(a => {
                        const href = a.href;
                        if (!href || href === '#' || found.has(href)) return;
                        if (href.includes('/product') || href.includes('/p/') || href.includes('.html')) {
                            const name = a.textContent.trim();
                            if (name && name.length > 5 && name.length < 200 && !name.includes('\\n')) {
                                found.set(href, { url: href, name, price: null });
                            }
                        }
                    });
                }

                return Array.from(found.values()).slice(0, 20);
            }
        """)
        if html_products:
            for p in html_products:
                if p.get("url") and p.get("name"):
                    products.append(p)
    except Exception:
        pass

    return products


class SuggestionService:
    def __init__(self, db: Session):
        self.db = db

    async def find_suggestions(
        self,
        beam_article_id: int,
        competitor_ids: list[int] | None = None,
        max_per_competitor: int = 10,
    ) -> list[ProductSuggestion]:
        """Zoek soortgelijke producten bij concurrenten voor een Beam artikel."""
        article = self.db.query(BeamArticle).filter_by(beam_id=beam_article_id).first()
        if not article:
            return []

        # Parse specs uit onze titel
        our_specs = parse_specs(article.article_name)
        our_specs["_original_name"] = article.article_name

        # Maak zoektermen
        search_terms = build_search_terms(article.article_name, our_specs)
        if not search_terms:
            return []

        # Welke concurrenten doorzoeken?
        if competitor_ids:
            competitors = self.db.query(Competitor).filter(
                Competitor.id.in_(competitor_ids),
                Competitor.is_active == True,
            ).all()
        else:
            competitors = self.db.query(Competitor).filter_by(is_active=True).all()

        # Al bestaande koppelingen voor dit artikel
        existing_urls = set()
        existing = self.db.query(TrackedProduct).filter_by(beam_article_id=beam_article_id).all()
        for t in existing:
            existing_urls.add(t.competitor_url)

        # Al bestaande suggesties (pending) ophalen om duplicaten te voorkomen
        existing_suggestions = self.db.query(ProductSuggestion).filter_by(
            beam_article_id=beam_article_id,
            status="pending",
        ).all()
        existing_suggestion_urls = {s.competitor_url for s in existing_suggestions}

        # Zoek bij elke concurrent
        new_suggestions = []

        for competitor in competitors:
            try:
                results = await search_competitor_site(competitor, search_terms, max_per_competitor)
            except Exception:
                continue

            for result in results:
                url = result.get("url", "")
                name = result.get("name", "")

                # Skip als al gekoppeld of al gesuggereerd
                if url in existing_urls or url in existing_suggestion_urls:
                    continue

                # Bereken match score
                score, reasons = calculate_match_score(our_specs, name)

                # Sla suggesties op met score > 15 (minimale relevantie)
                if score >= 15 or not our_specs:
                    suggestion = ProductSuggestion(
                        beam_article_id=beam_article_id,
                        beam_article_name=article.article_name,
                        competitor_id=competitor.id,
                        competitor_url=url,
                        competitor_product_name=name,
                        competitor_price=Decimal(str(result["price"])) if result.get("price") else None,
                        competitor_currency="EUR",
                        match_score=Decimal(str(score)),
                        match_reasons=reasons,
                        status="pending",
                    )
                    self.db.add(suggestion)
                    new_suggestions.append(suggestion)
                    existing_suggestion_urls.add(url)

        self.db.commit()
        return new_suggestions

    def accept_suggestion(self, suggestion_id: int) -> TrackedProduct | None:
        """Accepteer een suggestie en maak er een TrackedProduct van."""
        suggestion = self.db.query(ProductSuggestion).get(suggestion_id)
        if not suggestion or suggestion.status != "pending":
            return None

        # Check of al gekoppeld
        existing = self.db.query(TrackedProduct).filter_by(
            competitor_id=suggestion.competitor_id,
            competitor_url=suggestion.competitor_url,
        ).first()
        if existing:
            suggestion.status = "accepted"
            self.db.commit()
            return existing

        # Haal artikel op voor extra info
        article = self.db.query(BeamArticle).filter_by(beam_id=suggestion.beam_article_id).first()

        product = TrackedProduct(
            competitor_id=suggestion.competitor_id,
            competitor_url=suggestion.competitor_url,
            beam_article_id=suggestion.beam_article_id,
            beam_article_number=article.article_number if article else None,
            beam_article_name=suggestion.beam_article_name,
            beam_selling_price=article.selling_price if article else None,
            competitor_product_name=suggestion.competitor_product_name,
            match_confidence=suggestion.match_score,
            match_confirmed=True,
            category=article.category_1 if article else None,
        )
        self.db.add(product)

        suggestion.status = "accepted"
        self.db.commit()
        return product

    def reject_suggestion(self, suggestion_id: int) -> bool:
        """Wijs een suggestie af."""
        suggestion = self.db.query(ProductSuggestion).get(suggestion_id)
        if not suggestion:
            return False
        suggestion.status = "rejected"
        self.db.commit()
        return True

    def get_suggestions(self, beam_article_id: int, include_rejected: bool = False) -> list[ProductSuggestion]:
        """Haal alle suggesties op voor een artikel."""
        query = self.db.query(ProductSuggestion).filter_by(beam_article_id=beam_article_id)
        if not include_rejected:
            query = query.filter(ProductSuggestion.status != "rejected")
        return query.order_by(ProductSuggestion.match_score.desc()).all()

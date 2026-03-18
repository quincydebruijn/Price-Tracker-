"""PriceTracker - Concurrent prijzen monitoren voor LED-Gigant."""
import base64

from fastapi import FastAPI, Request, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy import desc, func, or_

from urllib.parse import urlparse

from app.config import settings
from app.database import get_db
from app.models import (
    Competitor, ScraperConfig, TrackedProduct, PriceHistory,
    ScrapeJob, PriceAlert, BeamArticle,
)
from app.services.scraper_service import ScraperService
from app.services.beam_sync_service import BeamSyncService

app = FastAPI(title="PriceTracker", version="1.0.0")

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")


# --- DASHBOARD ---

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, filter: str = "", db: Session = Depends(get_db)):
    all_products = (
        db.query(TrackedProduct)
        .filter_by(is_active=True)
        .order_by(TrackedProduct.category, TrackedProduct.beam_article_name)
        .all()
    )

    unread_alerts = db.query(PriceAlert).filter_by(is_read=False).count()
    total_products = len(all_products)
    cheaper_count = sum(
        1 for p in all_products
        if p.last_price and p.beam_selling_price and p.beam_selling_price < p.last_price
    )
    more_expensive_count = sum(
        1 for p in all_products
        if p.last_price and p.beam_selling_price and p.beam_selling_price > p.last_price
    )
    competitors = db.query(Competitor).filter_by(is_active=True).all()

    # Filter producten op basis van stat-klik
    if filter == "cheaper":
        products = [p for p in all_products if p.last_price and p.beam_selling_price and p.beam_selling_price < p.last_price]
    elif filter == "expensive":
        products = [p for p in all_products if p.last_price and p.beam_selling_price and p.beam_selling_price > p.last_price]
    else:
        products = all_products

    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "products": products,
        "unread_alerts": unread_alerts,
        "total_products": total_products,
        "cheaper_count": cheaper_count,
        "more_expensive_count": more_expensive_count,
        "competitors": competitors,
        "active_filter": filter,
    })


# --- ARTIKELEN (Beam overzicht) ---

def apply_token_search(query, search: str):
    """Beam-style token search: all tokens must match in name, or full string matches article_number."""
    tokens = search.strip().split()
    tokens = [t for t in tokens if t]
    if not tokens:
        return query

    normalized_tokens = [t.lower().replace(",", ".") for t in tokens]
    full_search = "%" + search.strip().lower().replace(",", ".") + "%"

    # Build name conditions: all tokens must match
    name_conditions = []
    for token in normalized_tokens:
        like = f"%{token}%"
        name_conditions.append(
            or_(
                func.lower(BeamArticle.article_name).like(like),
                func.replace(func.replace(func.lower(BeamArticle.article_name), ",", "."), " ", "").like(like),
            )
        )

    # Option A: all tokens match name, OR Option B: full string matches article_number
    from sqlalchemy import and_
    query = query.filter(
        or_(
            and_(*name_conditions),
            func.replace(func.lower(BeamArticle.article_number), ",", ".").like(full_search),
        )
    )
    return query


@app.get("/articles", response_class=HTMLResponse)
async def articles_index(
    request: Request,
    q: str = "",
    category: str = "",
    page: int = 1,
    db: Session = Depends(get_db),
):
    per_page = 50
    query = db.query(BeamArticle)

    if q:
        query = apply_token_search(query, q)
    if category:
        query = query.filter(BeamArticle.category_1 == category)

    total = query.count()
    articles = query.order_by(BeamArticle.article_name).offset((page - 1) * per_page).limit(per_page).all()
    total_pages = max(1, (total + per_page - 1) // per_page)

    # Get unique categories for filter
    categories = (
        db.query(BeamArticle.category_1)
        .filter(BeamArticle.category_1.isnot(None))
        .distinct()
        .order_by(BeamArticle.category_1)
        .all()
    )
    categories = [c[0] for c in categories]

    return templates.TemplateResponse("articles/index.html", {
        "request": request,
        "articles": articles,
        "q": q,
        "category": category,
        "page": page,
        "total": total,
        "total_pages": total_pages,
        "categories": categories,
    })


# --- COMPETITORS ---

@app.get("/competitors", response_class=HTMLResponse)
async def competitors_index(request: Request, db: Session = Depends(get_db)):
    competitors = db.query(Competitor).order_by(Competitor.name).all()
    return templates.TemplateResponse("competitors/index.html", {
        "request": request,
        "competitors": competitors,
    })


@app.get("/competitors/create", response_class=HTMLResponse)
async def competitors_create(request: Request):
    return templates.TemplateResponse("competitors/create.html", {
        "request": request,
    })


@app.post("/competitors")
async def competitors_store(
    request: Request,
    name: str = Form(...),
    base_url: str = Form(...),
    scrape_interval_hours: int = Form(24),
    notes: str = Form(""),
    needs_javascript: bool = Form(False),
    price_selector: str = Form(""),
    name_selector: str = Form(""),
    stock_selector: str = Form(""),
    request_delay_ms: int = Form(3000),
    db: Session = Depends(get_db),
):
    if not base_url.startswith("http"):
        base_url = "https://" + base_url

    competitor = Competitor(
        name=name,
        base_url=base_url.rstrip("/"),
        scrape_interval_hours=scrape_interval_hours,
        notes=notes or None,
    )
    db.add(competitor)
    db.flush()

    config = ScraperConfig(
        competitor_id=competitor.id,
        config_type="auto",
        needs_javascript=needs_javascript,
        price_selector=price_selector or None,
        name_selector=name_selector or None,
        stock_selector=stock_selector or None,
        request_delay_ms=max(request_delay_ms, 3000),
    )
    db.add(config)
    db.commit()

    return RedirectResponse(url="/competitors", status_code=303)


@app.get("/competitors/{competitor_id}/edit", response_class=HTMLResponse)
async def competitors_edit(competitor_id: int, request: Request, db: Session = Depends(get_db)):
    competitor = db.query(Competitor).get(competitor_id)
    if not competitor:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse("competitors/edit.html", {
        "request": request,
        "competitor": competitor,
    })


@app.post("/competitors/{competitor_id}")
async def competitors_update(
    competitor_id: int,
    name: str = Form(...),
    base_url: str = Form(...),
    scrape_interval_hours: int = Form(24),
    notes: str = Form(""),
    is_active: bool = Form(False),
    needs_javascript: bool = Form(False),
    price_selector: str = Form(""),
    name_selector: str = Form(""),
    stock_selector: str = Form(""),
    request_delay_ms: int = Form(3000),
    db: Session = Depends(get_db),
):
    competitor = db.query(Competitor).get(competitor_id)
    if not competitor:
        raise HTTPException(status_code=404)

    if not base_url.startswith("http"):
        base_url = "https://" + base_url

    competitor.name = name
    competitor.base_url = base_url.rstrip("/")
    competitor.scrape_interval_hours = scrape_interval_hours
    competitor.notes = notes or None
    competitor.is_active = is_active

    if competitor.scraper_config:
        competitor.scraper_config.needs_javascript = needs_javascript
        competitor.scraper_config.price_selector = price_selector or None
        competitor.scraper_config.name_selector = name_selector or None
        competitor.scraper_config.stock_selector = stock_selector or None
        competitor.scraper_config.request_delay_ms = max(request_delay_ms, 3000)

    db.commit()
    return RedirectResponse(url="/competitors", status_code=303)


@app.post("/competitors/{competitor_id}/delete")
async def competitors_delete(competitor_id: int, db: Session = Depends(get_db)):
    competitor = db.query(Competitor).get(competitor_id)
    if competitor:
        db.delete(competitor)
        db.commit()
    return RedirectResponse(url="/competitors", status_code=303)


# --- SNEL TRACKEN (vanuit artikelen pagina) ---

def get_or_create_competitor(db: Session, url: str) -> Competitor:
    """Haal concurrent op basis van domein, of maak automatisch aan."""
    parsed = urlparse(url)
    domain = parsed.netloc.lower().removeprefix("www.")
    base_url = f"{parsed.scheme}://{parsed.netloc}"

    competitor = (
        db.query(Competitor)
        .filter(func.replace(func.lower(Competitor.base_url), "www.", "").like(f"%{domain}%"))
        .first()
    )
    if not competitor:
        competitor = Competitor(
            name=domain,
            base_url=base_url,
            scrape_interval_hours=24,
        )
        db.add(competitor)
        db.flush()
        config = ScraperConfig(
            competitor_id=competitor.id,
            config_type="auto",
            needs_javascript=False,
            request_delay_ms=3000,
        )
        db.add(config)
        db.flush()

    return competitor


@app.post("/articles/{beam_id}/track")
async def quick_track(
    beam_id: int,
    url: str = Form(...),
    db: Session = Depends(get_db),
):
    """Snel een concurrent-URL koppelen aan een artikel. Concurrent wordt automatisch aangemaakt."""
    article = db.query(BeamArticle).filter_by(beam_id=beam_id).first()
    if not article:
        raise HTTPException(status_code=404)

    if not url.startswith("http"):
        url = "https://" + url

    competitor = get_or_create_competitor(db, url)

    # Check of deze URL al gevolgd wordt
    existing = db.query(TrackedProduct).filter_by(
        competitor_id=competitor.id, competitor_url=url
    ).first()
    if not existing:
        product = TrackedProduct(
            competitor_id=competitor.id,
            competitor_url=url,
            beam_article_id=article.beam_id,
            beam_article_number=article.article_number,
            beam_article_name=article.article_name,
            beam_selling_price=article.selling_price,
            category=article.category_1,
        )
        db.add(product)
        db.commit()

    return RedirectResponse(url=f"/articles/{beam_id}", status_code=303)


@app.get("/articles/{beam_id}", response_class=HTMLResponse)
async def articles_show(beam_id: int, request: Request, db: Session = Depends(get_db)):
    """Detail pagina van een artikel met alle gekoppelde concurrent-URLs."""
    article = db.query(BeamArticle).filter_by(beam_id=beam_id).first()
    if not article:
        raise HTTPException(status_code=404)

    tracked = (
        db.query(TrackedProduct)
        .filter_by(beam_article_id=beam_id)
        .order_by(TrackedProduct.competitor_id)
        .all()
    )

    return templates.TemplateResponse("articles/show.html", {
        "request": request,
        "article": article,
        "tracked": tracked,
    })


@app.post("/scrape/article/{beam_id}")
async def scrape_article_all(beam_id: int, db: Session = Depends(get_db)):
    """Scrape alle gekoppelde concurrenten voor een artikel."""
    products = db.query(TrackedProduct).filter_by(beam_article_id=beam_id, is_active=True).all()
    service = ScraperService(db)
    for product in products:
        try:
            await service.scrape_product(product)
        except Exception:
            pass
    return RedirectResponse(url=f"/articles/{beam_id}", status_code=303)


# --- TRACKED PRODUCTS ---

@app.get("/products", response_class=HTMLResponse)
async def products_index(
    request: Request,
    competitor_id: int = None,
    db: Session = Depends(get_db),
):
    query = db.query(TrackedProduct).order_by(TrackedProduct.beam_article_name)
    if competitor_id:
        query = query.filter_by(competitor_id=competitor_id)
    products = query.all()
    competitors = db.query(Competitor).order_by(Competitor.name).all()
    beam_articles = db.query(BeamArticle).order_by(BeamArticle.article_name).all()

    return templates.TemplateResponse("products/index.html", {
        "request": request,
        "products": products,
        "competitors": competitors,
        "beam_articles": beam_articles,
        "selected_competitor_id": competitor_id,
    })


@app.get("/products/create", response_class=HTMLResponse)
async def products_create(request: Request, db: Session = Depends(get_db)):
    competitors = db.query(Competitor).filter_by(is_active=True).order_by(Competitor.name).all()
    beam_articles = db.query(BeamArticle).order_by(BeamArticle.article_name).all()
    return templates.TemplateResponse("products/create.html", {
        "request": request,
        "competitors": competitors,
        "beam_articles": beam_articles,
    })


@app.post("/products")
async def products_store(
    competitor_id: int = Form(...),
    competitor_url: str = Form(...),
    beam_article_id: int = Form(None),
    db: Session = Depends(get_db),
):
    beam_article = None
    if beam_article_id:
        beam_article = db.query(BeamArticle).filter_by(beam_id=beam_article_id).first()

    product = TrackedProduct(
        competitor_id=competitor_id,
        competitor_url=competitor_url,
        beam_article_id=beam_article.beam_id if beam_article else None,
        beam_article_number=beam_article.article_number if beam_article else None,
        beam_article_name=beam_article.article_name if beam_article else None,
        beam_selling_price=beam_article.selling_price if beam_article else None,
        category=beam_article.category_1 if beam_article else None,
    )
    db.add(product)
    db.commit()

    return RedirectResponse(url="/products", status_code=303)


@app.post("/products/{product_id}/delete")
async def products_delete(product_id: int, db: Session = Depends(get_db)):
    product = db.query(TrackedProduct).get(product_id)
    if product:
        db.delete(product)
        db.commit()
    return RedirectResponse(url="/products", status_code=303)


# --- SCRAPING ---

@app.post("/scrape/all")
async def scrape_all(db: Session = Depends(get_db)):
    """Scrape alle actieve producten."""
    products = db.query(TrackedProduct).filter_by(is_active=True).all()
    service = ScraperService(db)
    for product in products:
        try:
            await service.scrape_product(product)
        except Exception:
            pass
    return RedirectResponse(url="/products", status_code=303)


@app.post("/scrape/competitor/{competitor_id}")
async def scrape_competitor(competitor_id: int, db: Session = Depends(get_db)):
    service = ScraperService(db)
    await service.scrape_competitor(competitor_id)
    return RedirectResponse(url="/competitors", status_code=303)


@app.post("/scrape/product/{product_id}")
async def scrape_product(product_id: int, db: Session = Depends(get_db)):
    service = ScraperService(db)
    await service.scrape_single_product(product_id)
    return RedirectResponse(url="/products", status_code=303)


# --- BEAM SYNC ---

@app.post("/sync/beam")
async def sync_beam(db: Session = Depends(get_db)):
    service = BeamSyncService(db)
    await service.sync_articles()
    return RedirectResponse(url="/", status_code=303)


# --- ALERTS ---

@app.get("/alerts", response_class=HTMLResponse)
async def alerts_index(request: Request, db: Session = Depends(get_db)):
    alerts = (
        db.query(PriceAlert)
        .order_by(desc(PriceAlert.created_at))
        .limit(100)
        .all()
    )
    return templates.TemplateResponse("alerts/index.html", {
        "request": request,
        "alerts": alerts,
    })


@app.post("/alerts/{alert_id}/read")
async def alert_mark_read(alert_id: int, db: Session = Depends(get_db)):
    alert = db.query(PriceAlert).get(alert_id)
    if alert:
        alert.is_read = True
        db.commit()
    return RedirectResponse(url="/alerts", status_code=303)


@app.post("/alerts/read-all")
async def alerts_mark_all_read(db: Session = Depends(get_db)):
    db.query(PriceAlert).filter_by(is_read=False).update({"is_read": True})
    db.commit()
    return RedirectResponse(url="/alerts", status_code=303)


# --- PREVIEW / TEST URL ---

@app.get("/preview", response_class=HTMLResponse)
async def preview_page(request: Request):
    return templates.TemplateResponse("preview.html", {"request": request})


@app.post("/api/preview")
async def api_preview(url: str = Form(...)):
    """Open een URL in Playwright, maak screenshot, en zoek de prijs."""
    if not url.startswith("http"):
        url = "https://" + url

    try:
        from playwright.async_api import async_playwright
        from app.scrapers.jsonld_scraper import JsonLdScraper
        from bs4 import BeautifulSoup

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                locale="nl-NL",
                viewport={"width": 1280, "height": 800},
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            )
            page = await context.new_page()
            await page.goto(url, wait_until="networkidle", timeout=30000)
            await page.wait_for_timeout(2000)

            # Screenshot
            screenshot_bytes = await page.screenshot(full_page=False)
            screenshot_b64 = base64.b64encode(screenshot_bytes).decode()

            # HTML voor prijs detectie
            html = await page.content()
            page_title = await page.title()
            await browser.close()

        # Probeer prijs te vinden
        scraper = JsonLdScraper()
        soup = BeautifulSoup(html, "lxml")

        result = scraper._extract_jsonld(soup, url)
        if not result or not result.price:
            result = scraper._extract_opengraph(soup, url)

        price = str(result.price) if result and result.price else None
        product_name = result.product_name if result else None
        stock = result.stock_status if result else None
        currency = result.currency if result else "EUR"

        return JSONResponse({
            "success": True,
            "screenshot": screenshot_b64,
            "page_title": page_title,
            "price": price,
            "product_name": product_name,
            "stock_status": stock,
            "currency": currency,
            "url": url,
        })

    except Exception as e:
        return JSONResponse({
            "success": False,
            "error": str(e),
            "url": url,
        })


# --- API (voor AJAX) ---

@app.get("/api/beam-articles")
async def api_beam_articles(q: str = "", db: Session = Depends(get_db)):
    query = db.query(BeamArticle)
    if q:
        query = apply_token_search(query, q)
    articles = query.order_by(BeamArticle.article_name).limit(20).all()
    return [
        {
            "beam_id": a.beam_id,
            "article_number": a.article_number,
            "article_name": a.article_name,
            "selling_price": str(a.selling_price) if a.selling_price else None,
            "category_1": a.category_1,
        }
        for a in articles
    ]

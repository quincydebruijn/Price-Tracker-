"""PriceTracker - Concurrent prijzen monitoren voor LED-Gigant."""
from fastapi import FastAPI, Request, Depends, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy import desc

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
async def dashboard(request: Request, db: Session = Depends(get_db)):
    products = (
        db.query(TrackedProduct)
        .filter_by(is_active=True)
        .order_by(TrackedProduct.category, TrackedProduct.beam_article_name)
        .all()
    )

    unread_alerts = db.query(PriceAlert).filter_by(is_read=False).count()
    total_products = len(products)
    cheaper_count = sum(
        1 for p in products
        if p.last_price and p.beam_selling_price and p.last_price < p.beam_selling_price
    )
    more_expensive_count = sum(
        1 for p in products
        if p.last_price and p.beam_selling_price and p.last_price > p.beam_selling_price
    )
    competitors = db.query(Competitor).filter_by(is_active=True).all()

    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "products": products,
        "unread_alerts": unread_alerts,
        "total_products": total_products,
        "cheaper_count": cheaper_count,
        "more_expensive_count": more_expensive_count,
        "competitors": competitors,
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


# --- API (voor AJAX) ---

@app.get("/api/beam-articles")
async def api_beam_articles(q: str = "", db: Session = Depends(get_db)):
    query = db.query(BeamArticle)
    if q:
        query = query.filter(
            BeamArticle.article_name.ilike(f"%{q}%")
            | BeamArticle.article_number.ilike(f"%{q}%")
        )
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

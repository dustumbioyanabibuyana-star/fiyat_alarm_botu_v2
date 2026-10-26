"""
FastAPI Local Web Dashboard for Fiyat Alarm Botu.
Provides local browser monitoring, product search, live charts, and target management on 127.0.0.1:8080.
Runs non-blockingly as a background daemon thread.
"""

import logging
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
import uvicorn

try:
    from .database import Database
    from .chart_generator import generate_price_chart
except (ImportError, ValueError):
    from database import Database
    from chart_generator import generate_price_chart

logger = logging.getLogger("fiyat_alarm_botu.web_dashboard")

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


class AddTargetRequest(BaseModel):
    url: str
    target_price: Optional[float] = None
    category: Optional[str] = ""


def create_app(db: Database, engine: Optional[Any] = None) -> FastAPI:
    """Factory creating configured FastAPI dashboard application."""
    app = FastAPI(title="Fiyat Alarm Botu Dashboard", docs_url="/docs", redoc_url=None)
    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        all_products = db.get_all_products()
        stores = sorted(list({p["store"] for p in all_products if p.get("store")}))
        top_discounts = db.get_top_discounts(limit=10, hours=24)
        stats = {
            "total_products": len(all_products),
            "stores_count": len(stores),
            "top_discounts": top_discounts,
        }
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context={
                "stats": stats,
                "stores": stores,
                "products": all_products[:150],
            },
        )

    @app.get("/api/stats")
    async def get_stats():
        all_products = db.get_all_products()
        stores = sorted(list({p["store"] for p in all_products if p.get("store")}))
        top_discounts = db.get_top_discounts(limit=10, hours=24)
        return {
            "total_products": len(all_products),
            "stores_count": len(stores),
            "top_discounts": top_discounts,
        }

    @app.get("/api/products")
    async def get_products(
        search: Optional[str] = Query(None),
        store: Optional[str] = Query(None),
        limit: int = Query(100, ge=1, le=500),
    ):
        products = db.get_all_products()
        filtered = []
        for p in products:
            if store and p.get("store") != store:
                continue
            if search and search.lower() not in (p.get("title") or "").lower():
                continue
            filtered.append(p)
            if len(filtered) >= limit:
                break
        return filtered

    @app.get("/api/chart/{product_id}")
    async def get_chart(product_id: int):
        product = db.get_product_by_id(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="Ürün bulunamadı")

        history = db.get_product_history(product_id)
        chart_bytes = generate_price_chart(product, history)
        return Response(content=chart_bytes, media_type="image/png")

    @app.post("/api/add")
    async def add_target(req: AddTargetRequest):
        url_clean = req.url.strip()
        if not url_clean:
            raise HTTPException(status_code=400, detail="Geçersiz URL")

        success = db.add_custom_target(
            url=url_clean,
            category=req.category or "",
            target_price=req.target_price,
        )

        if engine:
            try:
                engine.products.append({
                    "url": url_clean,
                    "category": req.category or "Özel Takip",
                    "notify_restock": True,
                })
                if req.target_price:
                    engine.target_alerts.append({
                        "keyword": url_clean,
                        "max_price": req.target_price,
                        "label": "Web Panel Takibi",
                    })
            except Exception as e:
                logger.debug(f"Engine listesine eklenirken hata: {e}")

        return {"success": success, "url": url_clean}

    return app


def start_dashboard_background(
    db: Database,
    engine: Optional[Any] = None,
    host: str = "127.0.0.1",
    port: int = 8080,
) -> Optional[threading.Thread]:
    """Launches FastAPI web dashboard as a daemon thread."""
    try:
        app = create_app(db=db, engine=engine)
        config = uvicorn.Config(app=app, host=host, port=port, log_level="warning", access_log=False)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True, name="WebDashboardServer")
        thread.start()
        logger.info(f"🌐 Yerel Web Paneli başlatıldı: http://{host}:{port}")
        return thread
    except Exception as e:
        logger.warning(f"Web paneli başlatılamadı ({e})")
        return None

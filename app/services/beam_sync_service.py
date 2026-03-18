"""Service to sync articles from Beam's API into the local cache."""
from datetime import datetime

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models.beam_article import BeamArticle


class BeamSyncService:
    def __init__(self, db: Session):
        self.db = db

    async def sync_articles(self) -> dict:
        """Fetch articles from Beam API and update local cache."""
        try:
            async with httpx.AsyncClient(timeout=30.0, verify=False) as client:
                resp = await client.get(
                    f"{settings.beam_api_url}/articles",
                    headers={"X-API-Key": settings.beam_api_key},
                )
                if resp.status_code != 200:
                    return {"success": False, "error": f"Beam API fout: {resp.status_code}"}

                data = resp.json()
                articles = data.get("articles", [])

                synced = 0
                for art in articles:
                    existing = (
                        self.db.query(BeamArticle)
                        .filter_by(beam_id=art["id"])
                        .first()
                    )
                    if existing:
                        existing.article_number = art.get("article_number")
                        existing.article_name = art.get("article_name")
                        existing.selling_price = art.get("selling_price")
                        existing.purchase_price = art.get("purchase_price")
                        existing.currency = art.get("currency", "EUR")
                        existing.category_1 = art.get("category_1")
                        existing.category_2 = art.get("category_2")
                        existing.category_3 = art.get("category_3")
                        existing.supplier_name = art.get("supplier")
                        existing.last_synced_at = datetime.utcnow()
                    else:
                        new_article = BeamArticle(
                            beam_id=art["id"],
                            article_number=art.get("article_number"),
                            article_name=art.get("article_name"),
                            selling_price=art.get("selling_price"),
                            purchase_price=art.get("purchase_price"),
                            currency=art.get("currency", "EUR"),
                            category_1=art.get("category_1"),
                            category_2=art.get("category_2"),
                            category_3=art.get("category_3"),
                            supplier_name=art.get("supplier"),
                            last_synced_at=datetime.utcnow(),
                        )
                        self.db.add(new_article)
                    synced += 1

                self.db.commit()
                return {"success": True, "synced": synced}

        except httpx.ConnectError:
            return {"success": False, "error": "Kan Beam niet bereiken. Draait Beam?"}
        except Exception as e:
            return {"success": False, "error": str(e)}

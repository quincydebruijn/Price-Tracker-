from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, Numeric

from app.database import Base


class BeamArticle(Base):
    __tablename__ = "beam_articles"

    id = Column(Integer, primary_key=True, index=True)
    beam_id = Column(Integer, unique=True, nullable=False)
    article_number = Column(String(100), nullable=True)
    article_name = Column(String(500), nullable=True)
    selling_price = Column(Numeric(10, 2), nullable=True)
    purchase_price = Column(Numeric(10, 2), nullable=True)
    currency = Column(String(3), default="EUR")
    category_1 = Column(String(100), nullable=True)
    category_2 = Column(String(100), nullable=True)
    category_3 = Column(String(100), nullable=True)
    supplier_name = Column(String(200), nullable=True)
    last_synced_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

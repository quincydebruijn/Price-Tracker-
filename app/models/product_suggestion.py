from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, ForeignKey, Numeric, JSON
from sqlalchemy.orm import relationship

from app.database import Base


class ProductSuggestion(Base):
    __tablename__ = "product_suggestions"

    id = Column(Integer, primary_key=True, index=True)
    beam_article_id = Column(Integer, nullable=False, index=True)
    beam_article_name = Column(String(500), nullable=True)
    competitor_id = Column(Integer, ForeignKey("competitors.id", ondelete="CASCADE"), nullable=False)
    competitor_url = Column(String(2000), nullable=False)
    competitor_product_name = Column(String(500), nullable=True)
    competitor_price = Column(Numeric(10, 2), nullable=True)
    competitor_currency = Column(String(3), default="EUR")
    match_score = Column(Numeric(5, 2), default=0)  # 0-100
    match_reasons = Column(JSON, nullable=True)  # ["voltage match", "length match", ...]
    status = Column(String(20), default="pending")  # pending, accepted, rejected
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    competitor = relationship("Competitor")

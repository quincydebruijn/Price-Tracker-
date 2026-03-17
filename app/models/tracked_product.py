from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, ForeignKey, Numeric, UniqueConstraint
from sqlalchemy.orm import relationship

from app.database import Base


class TrackedProduct(Base):
    __tablename__ = "tracked_products"

    id = Column(Integer, primary_key=True, index=True)
    competitor_id = Column(Integer, ForeignKey("competitors.id", ondelete="CASCADE"), nullable=False)
    beam_article_id = Column(Integer, nullable=True)
    beam_article_number = Column(String(100), nullable=True)
    beam_article_name = Column(String(500), nullable=True)
    beam_selling_price = Column(Numeric(10, 2), nullable=True)
    competitor_url = Column(String(2000), nullable=False)
    competitor_product_name = Column(String(500), nullable=True)
    competitor_sku = Column(String(200), nullable=True)
    match_confidence = Column(Numeric(5, 2), default=0)
    match_confirmed = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    last_price = Column(Numeric(10, 2), nullable=True)
    last_currency = Column(String(3), default="EUR")
    last_scraped_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    consecutive_errors = Column(Integer, default=0)
    category = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("competitor_id", "competitor_url", name="uq_competitor_url"),
    )

    # Relationships
    competitor = relationship("Competitor", back_populates="tracked_products")
    price_history = relationship("PriceHistory", back_populates="tracked_product", cascade="all, delete-orphan")
    alerts = relationship("PriceAlert", back_populates="tracked_product", cascade="all, delete-orphan")

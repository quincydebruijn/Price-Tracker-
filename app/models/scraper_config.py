from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text, ForeignKey, JSON
from sqlalchemy.orm import relationship

from app.database import Base


class ScraperConfig(Base):
    __tablename__ = "scraper_configs"

    id = Column(Integer, primary_key=True, index=True)
    competitor_id = Column(Integer, ForeignKey("competitors.id", ondelete="CASCADE"), nullable=False, unique=True)
    config_type = Column(String(50), default="auto")  # auto, css_selector, json_ld, custom
    price_selector = Column(String(500), nullable=True)
    sale_price_selector = Column(String(500), nullable=True)
    name_selector = Column(String(500), nullable=True)
    stock_selector = Column(String(500), nullable=True)
    needs_javascript = Column(Boolean, default=True)
    request_delay_ms = Column(Integer, default=3000)
    custom_headers = Column(JSON, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    competitor = relationship("Competitor", back_populates="scraper_config")

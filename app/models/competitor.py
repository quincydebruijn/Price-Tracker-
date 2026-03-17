from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Text
from sqlalchemy.orm import relationship

from app.database import Base


class Competitor(Base):
    __tablename__ = "competitors"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    base_url = Column(String(500), nullable=False)
    is_active = Column(Boolean, default=True)
    scrape_interval_hours = Column(Integer, default=24)
    last_scraped_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    scraper_config = relationship("ScraperConfig", back_populates="competitor", uselist=False, cascade="all, delete-orphan")
    tracked_products = relationship("TrackedProduct", back_populates="competitor", cascade="all, delete-orphan")
    scrape_jobs = relationship("ScrapeJob", back_populates="competitor", cascade="all, delete-orphan")

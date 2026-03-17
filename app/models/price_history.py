from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Numeric

from app.database import Base
from sqlalchemy.orm import relationship


class PriceHistory(Base):
    __tablename__ = "price_history"

    id = Column(Integer, primary_key=True, index=True)
    tracked_product_id = Column(Integer, ForeignKey("tracked_products.id", ondelete="CASCADE"), nullable=False)
    price = Column(Numeric(10, 2), nullable=False)
    currency = Column(String(3), default="EUR")
    was_on_sale = Column(Boolean, default=False)
    sale_price = Column(Numeric(10, 2), nullable=True)
    stock_status = Column(String(50), nullable=True)  # in_stock, out_of_stock, limited, unknown
    scraped_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    scrape_job_id = Column(Integer, ForeignKey("scrape_jobs.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    tracked_product = relationship("TrackedProduct", back_populates="price_history")
    scrape_job = relationship("ScrapeJob", back_populates="price_records")

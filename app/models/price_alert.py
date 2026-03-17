from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Numeric

from app.database import Base
from sqlalchemy.orm import relationship


class PriceAlert(Base):
    __tablename__ = "price_alerts"

    id = Column(Integer, primary_key=True, index=True)
    tracked_product_id = Column(Integer, ForeignKey("tracked_products.id", ondelete="CASCADE"), nullable=False)
    alert_type = Column(String(50))  # competitor_lower, competitor_higher, price_drop, out_of_stock
    my_price = Column(Numeric(10, 2), nullable=True)
    competitor_price = Column(Numeric(10, 2), nullable=True)
    price_difference = Column(Numeric(10, 2), nullable=True)
    percentage_difference = Column(Numeric(5, 2), nullable=True)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    tracked_product = relationship("TrackedProduct", back_populates="alerts")

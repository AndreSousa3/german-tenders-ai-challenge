from sqlalchemy import Column, String, DateTime, JSON, Text
from sqlalchemy.dialects.postgresql import UUID
from backend.src.db import Base
import uuid
from datetime import datetime


class Organization(Base):
    """
    Organization model - represents companies/businesses that query for tenders.
    
    Fields:
    - id: UUID primary key
    - vat_id: Tax identifier starting with DE (unique)
    - name: Company name
    - url_address: Company website
    - extra_data: JSON with additional fields relevant in German context
    - searchable_text: AI generated text summary for RAG
    - created_at: Timestamp when row was inserted in DB
    """
    __tablename__ = "organizations"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    vat_id = Column(String(50), nullable=False, unique=True)
    name = Column(String(255), nullable=False)
    url_address = Column(String(500), nullable=True)
    extra_data = Column(JSON, nullable=True, default=dict)
    searchable_text = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<Organization(id={self.id}, name={self.name}, vat_id={self.vat_id})>"


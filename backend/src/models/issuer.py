from sqlalchemy import Column, String, DateTime, JSON, Text
from sqlalchemy.dialects.postgresql import UUID
from backend.src.db import Base
import uuid
from datetime import datetime


class Issuer(Base):
    """
    Issuer model - represents public entities that create tenders.
    
    Fields:
    - id: UUID primary key
    - name: Name of the public entity (Point of Contact for the tender)
    - vat_id: Tax identifier starting with DE (unique)
    - address: Postal address
    - postal_code: Location code
    - nut_iii: Region code (European standard)
    - city: City name
    - district: District (optional)
    - municipality: Municipality (optional)
    - url_address: Website of the issuer (optional)
    - phone: Phone number (optional)
    - email_address: Email of the issuer
    - review_body_phone: Alternative phone for review body (optional)
    - review_body_email: Alternative email for review body (optional)
    - extra_data: JSON with additional fields relevant in German context
    - searchable_text: AI generated text summary for RAG
    - created_at: Timestamp when row was inserted in DB
    """
    __tablename__ = "issuers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    vat_id = Column(String(200), nullable=False, unique=True)  # Can be long registry numbers
    address = Column(Text, nullable=True)  # May be missing in old format XMLs
    postal_code = Column(String(20), nullable=True)  # May be missing
    nut_iii = Column(String(10), nullable=True)  # May be missing
    city = Column(String(100), nullable=True)  # May be missing
    email_address = Column(String(255), nullable=True)  # May be missing
    district = Column(String(100), nullable=True)
    municipality = Column(String(100), nullable=True)
    url_address = Column(String(500), nullable=True)
    phone = Column(String(50), nullable=True)
    review_body_phone = Column(String(50), nullable=True)
    review_body_email = Column(String(255), nullable=True)
    extra_data = Column(JSON, nullable=True, default=dict)
    searchable_text = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<Issuer(id={self.id}, name={self.name}, vat_id={self.vat_id})>"
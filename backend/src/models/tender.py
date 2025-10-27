from sqlalchemy import Column, String, Integer, Boolean, DateTime, Date, JSON, Text, ForeignKey, Numeric, ARRAY
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from backend.src.db import Base
import uuid
from datetime import datetime


class Tender(Base):
    """
    Tender model - represents public procurement tenders in Germany.
    
    Fields:
    - id: UUID primary key
    - contract_number: Tender identifier used in the platform (unique)
    - base_price: Tender value in EUR
    - contract_type: Type of contract (Construction, Concession, Services, Licensing, etc.)
    - eu_funds: Whether it qualifies for any EU funds
    - execution_location: Where the work will be executed (e.g. Berlin, Munich)
    - link_tender: Link to tender details in the platform UI
    - link_documents: Supplier link where documents are stored
    - link_storage: Link to documents stored in GCS
    - publish_date: Date when the tender was published
    - submission_deadline_date: Deadline for proposal submission
    - summary: AI generated summary (max 240 characters)
    - title: Title of the contract
    - award_criteria: JSON with criteria {'Price': x%, 'Quality': y%}
    - cpvs: Classification codes (Common Procurement Vocabulary)
    - execution_deadline_days: Time to execute after awarded (in days)
    - issuer_id: Foreign key to Issuer table
    - renews: Whether it's a renewable contract or one-off
    - max_lots: Maximum number of authorized lots
    - max_lots_per_contestant: Maximum lots per contestant
    - extra_data: JSON with additional fields relevant in German context
    - searchable_text: AI generated text summary for RAG
    - created_at: Timestamp when row was inserted in DB
    """
    __tablename__ = "tenders"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    contract_number = Column(String(255), nullable=False, unique=True)
    base_price = Column(Numeric(15, 2), nullable=True)
    contract_type = Column(String(100), nullable=True)
    eu_funds = Column(Boolean, default=False, nullable=False)
    execution_location = Column(String(255), nullable=True)
    link_tender = Column(Text, nullable=True)
    link_documents = Column(Text, nullable=True)
    link_storage = Column(Text, nullable=True)
    publish_date = Column(Date, nullable=False)
    submission_deadline_date = Column(Date, nullable=True)
    summary = Column(Text, nullable=True) 
    title = Column(String(500), nullable=False)
    award_criteria = Column(JSON, nullable=True, default=dict)
    cpvs = Column(ARRAY(String(50)), nullable=True)
    execution_deadline_days = Column(Integer, nullable=True)
    issuer_id = Column(UUID(as_uuid=True), ForeignKey("issuers.id"), nullable=False)
    renews = Column(Boolean, default=False, nullable=False)
    max_lots = Column(Integer, nullable=True)
    max_lots_per_contestant = Column(Integer, nullable=True)
    extra_data = Column(JSON, nullable=True, default=dict)
    searchable_text = Column(Text, nullable=True)
    fetch_date = Column(Date, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationship to Issuer
    issuer = relationship("Issuer", backref="tenders")

    def __repr__(self):
        return f"<Tender(id={self.id}, contract_number={self.contract_number}, title={self.title[:50]})>"


from sqlalchemy import Column, String, Integer, DateTime, Date, JSON, Text, ForeignKey, Numeric, ARRAY
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from backend.src.db import Base
import uuid
from datetime import datetime


class Query(Base):
    """
    Query model - represents search queries made by organizations for tenders.
    
    Fields:
    - organization_id: UUID of the organization who queried
    - issuer_ids: List of issuer UUIDs to include (empty means all issuers)
    - min_base_price: Minimum base price to include (default 0)
    - max_base_price: Maximum base price to include
    - min_publish_date: Minimum publish date (empty means all data)
    - max_publish_date: Maximum publish date (default is now)
    - locations: List of nut_iii codes to include (empty means all locations)
    - cpvs: List of CPVs to filter (empty means all CPVs)
    - keywords: List of words to look for in searchable_text
    - tender_ids: List of tender UUIDs that are the output of the query
    - extra_data: JSON with additional fields relevant in German context
    - text_query: Text input from user for RAG search
    - query_date: The date for which the query is intended
    - created_at: Timestamp when row was inserted in DB
    """
    __tablename__ = "queries"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=False)
    issuer_ids = Column(ARRAY(UUID(as_uuid=True)), nullable=True, default=list)
    min_base_price = Column(Numeric(15, 2), nullable=True, default=0)
    max_base_price = Column(Numeric(15, 2), nullable=True)
    min_publish_date = Column(Date, nullable=True)
    max_publish_date = Column(Date, nullable=True)
    locations = Column(ARRAY(String(10)), nullable=True, default=list)
    cpvs = Column(ARRAY(String(50)), nullable=True, default=list)
    keywords = Column(ARRAY(String(100)), nullable=True, default=list)
    tender_ids = Column(ARRAY(UUID(as_uuid=True)), nullable=True, default=list)
    extra_data = Column(JSON, nullable=True, default=dict)
    text_query = Column(Text, nullable=True)
    query_date = Column(Date, nullable=True) # The date for which the query is intended
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    # Relationship to Organization
    organization = relationship("Organization", backref="queries")

    def __repr__(self):
        return f"<Query(id={self.id}, organization_id={self.organization_id}, text_query={self.text_query[:50] if self.text_query else 'None'})>"


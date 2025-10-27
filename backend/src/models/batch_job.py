"""BatchJob model for tracking OpenAI Batch API jobs."""
from sqlalchemy import Column, String, Integer, DateTime, Float, Date, JSON, Text
from sqlalchemy.dialects.postgresql import UUID
from backend.src.db import Base
import uuid
from datetime import datetime


class BatchJob(Base):
    """
    BatchJob model - tracks OpenAI Batch API jobs for AI generation.
    
    Fields:
    - id: UUID primary key
    - batch_id: OpenAI batch ID
    - status: Job status (validating, in_progress, finalizing, completed, failed, cancelled)
    - date: Date of tenders being processed
    - tender_count: Number of tenders in this batch
    - quality: Quality level used (high, medium, basic, minimal)
    - mode: API mode (normal, batch)
    - estimated_cost: Estimated cost in USD
    - actual_cost: Actual cost after completion
    - input_file_id: OpenAI input file ID
    - output_file_id: OpenAI output file ID
    - error_info: JSON with error details if failed
    - created_at: When batch was submitted
    - completed_at: When batch completed
    - applied_at: When results were applied to database
    """
    __tablename__ = "batch_jobs"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    batch_id = Column(String(255), nullable=False, unique=True, index=True)
    status = Column(String(50), nullable=False, default='validating')
    date = Column(Date, nullable=True)
    tender_count = Column(Integer, nullable=False)
    quality = Column(String(20), nullable=False)
    mode = Column(String(20), nullable=False, default='batch')
    estimated_cost = Column(Float, nullable=True)
    actual_cost = Column(Float, nullable=True)
    input_file_id = Column(String(255), nullable=True)
    output_file_id = Column(String(255), nullable=True)
    error_info = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime, nullable=True)
    applied_at = Column(DateTime, nullable=True)

    def __repr__(self):
        return f"<BatchJob(id={self.id}, batch_id={self.batch_id}, status={self.status}, tenders={self.tender_count})>"


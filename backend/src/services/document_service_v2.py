"""Document Service. Only supports dtvp.de (15% coverage)."""

import logging
from typing import Optional
from backend.src.services.dtvp_downloader import DtvpDocumentDownloader
from backend.src.services.gcs_service import GCSService

logger = logging.getLogger(__name__)


class DocumentServiceV2:
    """
    Orchestrates document download and storage.
    
    Current support:
    - dtvp.de: 15.02% coverage (48,879 tenders)
    
    Process:
    1. Download documents ZIP from portal
    2. Upload ZIP to GCS
    3. Return signed URL for link_storage
    """
    
    def __init__(self):
        self.dtvp_downloader = DtvpDocumentDownloader()
        self.gcs = GCSService()
    
    def process_tender_documents(self, tender_id: str, link_documents: str) -> Optional[str]:
        """
        Downloads documents for a tender and uploads to GCS.
        
        Args:
            tender_id: UUID of the tender
            link_documents: URL to tender documents
            
        Returns:
            str: GCS signed URL for link_storage, or None if failed
        """
        logger.info(f"Processing documents for tender {tender_id}")
        logger.info(f"Source: {link_documents}")
        
        # Check if we support this portal
        if not DtvpDocumentDownloader.can_handle(link_documents):
            logger.warning(f"Tender {tender_id}: Portal not supported ({link_documents})")
            return None
        
        # Download ZIP
        logger.info(f"Tender {tender_id}: Downloading documents...")
        zip_content = self.dtvp_downloader.download_documents_zip(link_documents, tender_id)
        
        if not zip_content:
            logger.warning(f"Tender {tender_id}: No documents downloaded")
            return None
        
        # Upload to GCS
        logger.info(f"Tender {tender_id}: Uploading to GCS...")
        destination_blob_name = f"tenders/{tender_id}/documents.zip"
        
        try:
            if not self.gcs.bucket:
                self.gcs.ensure_bucket_exists()
            
            blob = self.gcs.bucket.blob(destination_blob_name)
            blob.upload_from_string(zip_content, content_type='application/zip')
            
            # Generate signed URL (valid for 7 days)
            from datetime import timedelta
            signed_url = blob.generate_signed_url(
                version="v4",
                expiration=timedelta(days=7),
                method="GET"
            )
            
            logger.info(f"Tender {tender_id}: ✓ Uploaded to GCS: {destination_blob_name}")
            return signed_url
            
        except Exception as e:
            logger.error(f"Tender {tender_id}: GCS upload failed: {e}")
            return None
    
    def get_stats(self) -> dict:
        """Returns service statistics."""
        return {
            'gcs_ready': self.gcs.client is not None and self.gcs.bucket is not None,
            'bucket_name': self.gcs.bucket_name,
            'supported_portals': ['dtvp.de'],
            'coverage': '15.02%'
        }


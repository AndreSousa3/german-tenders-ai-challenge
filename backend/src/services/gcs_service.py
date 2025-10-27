"""
Google Cloud Storage service for document management.
Handles uploading, retrieving, and managing tender documents in GCS.
"""
import os
import logging
from typing import Optional, Tuple
from google.cloud import storage
from google.oauth2 import service_account
import tempfile
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)


class GCSService:
    """Service for managing documents in Google Cloud Storage."""
    
    def __init__(self):
        """Initialize GCS client."""
        # Get credentials from environment
        credentials_path = os.getenv('GOOGLE_APPLICATION_CREDENTIALS')
        bucket_name = os.getenv('GCS_BUCKET_NAME', 'german-tenders-documents')
        
        try:
            if credentials_path and os.path.exists(credentials_path):
                credentials = service_account.Credentials.from_service_account_file(
                    credentials_path
                )
                self.client = storage.Client(credentials=credentials)
            else:
                # Try default credentials (useful for GCP environments)
                self.client = storage.Client()
            
            self.bucket_name = bucket_name
            self.bucket = None
            
            # Initialize bucket
            self.ensure_bucket_exists()
            
        except Exception as e:
            logger.error(f"Failed to initialize GCS: {e}")
            self.client = None
            self.bucket_name = bucket_name
            self.bucket = None
        
    def ensure_bucket_exists(self) -> bool:
        """
        Ensure the GCS bucket exists, create if it doesn't.
        
        Returns:
            bool: True if bucket exists or was created successfully
        """
        try:
            self.bucket = self.client.bucket(self.bucket_name)
            
            if not self.bucket.exists():
                logger.info(f"Creating bucket: {self.bucket_name}")
                self.bucket = self.client.create_bucket(
                    self.bucket_name,
                    location='EU'  # European location for German data
                )
                logger.info(f"✓ Bucket created: {self.bucket_name}")
            else:
                logger.debug(f"Bucket exists: {self.bucket_name}")
            
            return True
            
        except Exception as e:
            logger.error(f"Error ensuring bucket exists: {e}")
            return False
    
    def upload_file(
        self,
        local_path: str,
        destination_blob_name: str,
        content_type: Optional[str] = None
    ) -> Optional[str]:
        """
        Upload a file to GCS.
        
        Args:
            local_path: Path to local file
            destination_blob_name: Name/path for the file in GCS
            content_type: MIME type of the file
            
        Returns:
            str: Signed URL of uploaded file (valid for 7 days), or None if failed
        """
        try:
            if not self.bucket:
                self.ensure_bucket_exists()
            
            blob = self.bucket.blob(destination_blob_name)
            
            # Upload with content type
            if content_type:
                blob.upload_from_filename(local_path, content_type=content_type)
            else:
                blob.upload_from_filename(local_path)
            
            # Generate signed URL (valid for 7 days)
            from datetime import timedelta
            signed_url = blob.generate_signed_url(
                version="v4",
                expiration=timedelta(days=7),
                method="GET"
            )
            
            logger.info(f"✓ Uploaded: {destination_blob_name}")
            return signed_url
            
        except Exception as e:
            logger.error(f"Error uploading {local_path}: {e}")
            return None
    
    def create_and_upload_zip(
        self,
        files: list[Tuple[str, bytes]],
        tender_id: str
    ) -> Optional[str]:
        """
        Create a ZIP file from multiple documents and upload to GCS.
        
        Args:
            files: List of tuples (filename, file_content_bytes)
            tender_id: UUID of the tender (for naming the ZIP)
            
        Returns:
            str: Public URL of uploaded ZIP, or None if failed
        """
        temp_zip_path = None
        
        try:
            # Create temporary ZIP file
            with tempfile.NamedTemporaryFile(
                mode='wb',
                suffix='.zip',
                delete=False
            ) as temp_zip:
                temp_zip_path = temp_zip.name
                
                with zipfile.ZipFile(temp_zip, 'w', zipfile.ZIP_DEFLATED) as zf:
                    for filename, content in files:
                        # Add file to ZIP
                        zf.writestr(filename, content)
                
                logger.info(f"Created ZIP with {len(files)} files")
            
            # Upload ZIP to GCS
            destination_blob = f"tenders/{tender_id}/documents.zip"
            public_url = self.upload_file(
                temp_zip_path,
                destination_blob,
                content_type='application/zip'
            )
            
            return public_url
            
        except Exception as e:
            logger.error(f"Error creating/uploading ZIP for tender {tender_id}: {e}")
            return None
            
        finally:
            # Clean up temporary file
            if temp_zip_path and os.path.exists(temp_zip_path):
                try:
                    os.unlink(temp_zip_path)
                except:
                    pass
    
    def delete_file(self, blob_name: str) -> bool:
        """
        Delete a file from GCS.
        
        Args:
            blob_name: Name/path of the file in GCS
            
        Returns:
            bool: True if deleted successfully
        """
        try:
            if not self.bucket:
                self.ensure_bucket_exists()
            
            blob = self.bucket.blob(blob_name)
            blob.delete()
            
            logger.info(f"✓ Deleted: {blob_name}")
            return True
            
        except Exception as e:
            logger.error(f"Error deleting {blob_name}: {e}")
            return False
    
    def list_tender_documents(self, tender_id: str) -> list[str]:
        """
        List all documents for a specific tender.
        
        Args:
            tender_id: UUID of the tender
            
        Returns:
            list: List of blob names
        """
        try:
            if not self.bucket:
                self.ensure_bucket_exists()
            
            prefix = f"tenders/{tender_id}/"
            blobs = self.client.list_blobs(self.bucket_name, prefix=prefix)
            
            return [blob.name for blob in blobs]
            
        except Exception as e:
            logger.error(f"Error listing documents for tender {tender_id}: {e}")
            return []


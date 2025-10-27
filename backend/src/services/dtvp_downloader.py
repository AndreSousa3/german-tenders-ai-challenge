"""
DTVP Document Downloader
Downloads tender documents from dtvp.de portal (15% of all German tenders).
"""

import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin
import logging
from typing import Optional, Tuple
import zipfile
import io

logger = logging.getLogger(__name__)


class DtvpDocumentDownloader:
    """
    Downloads documents from dtvp.de (Deutsches Vergabeportal).
    
    Coverage: 15.02% of all German tenders (48,879 tenders)
    
    Process:
    1. Visit tender documents page to establish session
    2. Find "Download all as ZIP" button
    3. Download ZIP file
    4. Validate ZIP integrity
    """
    
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        })
        self.timeout = 60  # seconds
    
    def download_documents_zip(self, link_documents: str, tender_id: str) -> Optional[bytes]:
        """
        Downloads all documents as a ZIP file from dtvp.de.
        
        Args:
            link_documents: URL to tender documents page (from API)
            tender_id: Tender UUID for logging
            
        Returns:
            bytes: ZIP file content if successful, None otherwise
        """
        try:
            # Extract notice ID from URL
            notice_id = self._extract_notice_id(link_documents)
            if not notice_id:
                logger.error(f"Could not extract notice ID from: {link_documents}")
                return None
            
            # Construct documents URL (normalize URL structure)
            documents_url = f"https://www.dtvp.de/Satellite/notice/{notice_id}/documents"
            
            logger.info(f"Tender {tender_id}: Accessing {documents_url}")
            
            # Step 1: Visit documents page to establish session
            response = self.session.get(documents_url, timeout=self.timeout, allow_redirects=True)
            
            if response.status_code != 200:
                logger.warning(f"Tender {tender_id}: Documents page returned {response.status_code}")
                return None
            
            # Step 2: Parse HTML and find ZIP download link
            soup = BeautifulSoup(response.content, 'html.parser')
            
            zip_link = self._find_zip_link(soup)
            if not zip_link:
                logger.info(f"Tender {tender_id}: No ZIP link found (tender may have no documents)")
                return None
            
            # Step 3: Construct absolute ZIP URL using final redirected URL
            zip_url = urljoin(response.url, zip_link)
            
            logger.info(f"Tender {tender_id}: Downloading ZIP from {zip_url}")
            
            # Step 4: Download ZIP
            zip_response = self.session.get(zip_url, timeout=self.timeout, allow_redirects=True)
            
            if zip_response.status_code != 200:
                logger.warning(f"Tender {tender_id}: ZIP download returned {zip_response.status_code}")
                return None
            
            # Step 5: Validate it's actually a ZIP
            content_type = zip_response.headers.get('Content-Type', '').lower()
            if 'zip' not in content_type and 'octet-stream' not in content_type:
                logger.warning(f"Tender {tender_id}: Response is not a ZIP (Content-Type: {content_type})")
                return None
            
            # Step 6: Validate ZIP integrity
            zip_content = zip_response.content
            if not self._validate_zip(zip_content):
                logger.error(f"Tender {tender_id}: ZIP validation failed")
                return None
            
            # Success!
            file_count = len(zipfile.ZipFile(io.BytesIO(zip_content)).namelist())
            size_mb = len(zip_content) / 1024 / 1024
            logger.info(f"Tender {tender_id}: ✓ Downloaded ZIP with {file_count} files ({size_mb:.2f} MB)")
            
            return zip_content
            
        except requests.exceptions.Timeout:
            logger.error(f"Tender {tender_id}: Timeout while downloading documents")
            return None
        except requests.exceptions.RequestException as e:
            logger.error(f"Tender {tender_id}: Request error: {e}")
            return None
        except Exception as e:
            logger.error(f"Tender {tender_id}: Unexpected error: {e}")
            return None
    
    def _extract_notice_id(self, url: str) -> Optional[str]:
        """
        Extracts notice ID from dtvp.de URL.
        
        Examples:
        - https://www.dtvp.de/Satellite/notice/CXP4YVW5V9Z/documents -> CXP4YVW5V9Z
        - https://www.dtvp.de/Satellite/public/company/project/CXP4YVW5V9Z/de/documents?0 -> CXP4YVW5V9Z
        """
        parts = url.split('/')
        
        # Pattern 1: /Satellite/notice/{ID}/documents
        if 'notice' in parts:
            try:
                notice_idx = parts.index('notice')
                if notice_idx + 1 < len(parts):
                    return parts[notice_idx + 1]
            except (ValueError, IndexError):
                pass
        
        # Pattern 2: /Satellite/public/company/project/{ID}/de/...
        if 'project' in parts:
            try:
                project_idx = parts.index('project')
                if project_idx + 1 < len(parts):
                    return parts[project_idx + 1]
            except (ValueError, IndexError):
                pass
        
        return None
    
    def _find_zip_link(self, soup: BeautifulSoup) -> Optional[str]:
        """
        Finds the "Download all as ZIP" link in the page.
        
        Returns:
            str: Relative or absolute URL to ZIP, or None if not found
        """
        for a_tag in soup.find_all('a', href=True):
            href = a_tag['href']
            text = a_tag.get_text(strip=True).lower()
            
            # Look for ZIP-related links
            if 'zip' in href.lower() or ('zip' in text and 'dokumente' in text):
                return href
        
        return None
    
    def _validate_zip(self, content: bytes) -> bool:
        """
        Validates that content is a valid ZIP file.
        
        Returns:
            bool: True if valid, False otherwise
        """
        try:
            zip_file = zipfile.ZipFile(io.BytesIO(content))
            
            # Test ZIP integrity
            bad_file = zip_file.testzip()
            if bad_file:
                logger.error(f"ZIP validation failed: corrupted file {bad_file}")
                return False
            
            # Check that ZIP is not empty
            if len(zip_file.namelist()) == 0:
                logger.warning("ZIP validation failed: empty ZIP")
                return False
            
            return True
            
        except zipfile.BadZipFile:
            logger.error("ZIP validation failed: not a valid ZIP file")
            return False
        except Exception as e:
            logger.error(f"ZIP validation failed: {e}")
            return False
    
    @staticmethod
    def can_handle(link_documents: str) -> bool:
        """
        Checks if this downloader can handle the given URL.
        
        Args:
            link_documents: URL to check
            
        Returns:
            bool: True if URL is from dtvp.de
        """
        return 'dtvp.de' in link_documents.lower()


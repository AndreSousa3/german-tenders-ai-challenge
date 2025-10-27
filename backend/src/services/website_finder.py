"""Website discovery service using Google Custom Search API. Finds company websites when not available in CSV data."""

import requests
from bs4 import BeautifulSoup
import logging
import re
from typing import Optional, List
import time
from urllib.parse import urlparse
import os

logger = logging.getLogger(__name__)


class WebsiteFinder:
    """
    Service to discover company websites using Google Custom Search API.
    """
    
    def __init__(self):
        self.api_key = os.getenv('GOOGLE_CUSTOM_SEARCH_API_KEY')
        self.cse_id = os.getenv('GOOGLE_CSE_ID')
        
        if not self.api_key or not self.cse_id:
            logger.warning("Google Custom Search API credentials not configured")
            logger.warning("Set GOOGLE_CUSTOM_SEARCH_API_KEY and GOOGLE_CSE_ID in .env")
        
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
        self.rate_limit_delay = 0.5  # seconds between searches (Google API is fast)

    def find_website(
        self,
        company_name: str,
        city: Optional[str] = None,
        vat_id: Optional[str] = None
    ) -> Optional[str]:
        """
        Find company website using Google Custom Search API.
        
        Args:
            company_name: Name of the company
            city: City where company is located (optional, improves accuracy)
            vat_id: German VAT ID (not used for search, just for logging)
            
        Returns:
            str: Valid website URL or None if not found
        """
        if not self.api_key or not self.cse_id:
            logger.error("Google Custom Search API not configured")
            return None
        
        try:
            # Build search query
            query_parts = [f'"{company_name}"']
            if city:
                query_parts.append(city)
            query_parts.append("Germany")
            query = " ".join(query_parts)
            
            logger.info(f"Searching website for: {company_name}")
            
            # Search Google
            search_results = self._search_google(query)
            
            if not search_results:
                logger.warning(f"No search results for: {company_name}")
                return None
            
            # Validate each result
            for url in search_results[:5]:  # Check top 5 results
                if self._validate_website(url, company_name):
                    logger.info(f"✓ Found valid website: {url}")
                    return url
            
            logger.warning(f"No valid website found for: {company_name}")
            return None
            
        except Exception as e:
            logger.error(f"Error finding website for {company_name}: {e}")
            return None

    def _search_google(self, query: str, num_results: int = 5) -> List[str]:
        """
        Perform Google Custom Search and extract result URLs.
        
        Args:
            query: Search query
            num_results: Max number of results to return
            
        Returns:
            list: List of URLs from search results
        """
        try:
            # Rate limiting (avoid hitting quota too fast)
            time.sleep(self.rate_limit_delay)
            
            # Google Custom Search API endpoint
            url = "https://www.googleapis.com/customsearch/v1"
            
            params = {
                'key': self.api_key,
                'cx': self.cse_id,
                'q': query,
                'num': num_results
            }
            
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            
            data = response.json()
            
            # Extract URLs from results
            results = []
            if 'items' in data:
                for item in data['items']:
                    url = item.get('link')
                    if url:
                        results.append(url)
            
            return results
            
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 429:
                logger.error("Google API quota exceeded (429)")
            else:
                logger.error(f"Google API HTTP error: {e}")
            return []
        except Exception as e:
            logger.error(f"Error searching Google: {e}")
            return []

    def _validate_website(self, url: str, company_name: str) -> bool:
        """
        Validate if a URL is a legitimate company website.
        
        Args:
            url: URL to validate
            company_name: Company name to look for
            
        Returns:
            bool: True if valid, False otherwise
        """
        try:
            # Skip non-HTTP URLs and irrelevant domains
            if not url.startswith('http'):
                return False
            
            parsed = urlparse(url)
            domain = parsed.netloc.lower()
            
            # Skip social media, directories, and generic sites
            blacklist = [
                'facebook.com', 'linkedin.com', 'twitter.com', 'instagram.com',
                'xing.com', 'youtube.com', 'wikipedia.org', 'bundesanzeiger.de',
                'unternehmensregister.de', 'northdata.de', 'firmen.net',
                'gelbeseiten.de', 'dasoertliche.de', 'markt.de'
            ]
            
            if any(blocked in domain for blocked in blacklist):
                return False
            
            # Prefer .de or .com domains
            if not (domain.endswith('.de') or domain.endswith('.com') or domain.endswith('.eu')):
                logger.debug(f"Skipping non-.de/.com/.eu domain: {domain}")
                return False
            
            # Visit URL and check content
            response = self.session.get(url, timeout=10, allow_redirects=True)
            response.raise_for_status()
            
            # Check if company name appears in page
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Extract text from title and body
            title = soup.find('title')
            title_text = title.get_text() if title else ""
            
            # Get first 2000 chars of body text
            body_text = soup.get_text()[:2000]
            
            # Normalize company name for matching (remove GmbH, AG, etc.)
            normalized_name = self._normalize_company_name(company_name)
            
            # Check if normalized name appears in title or body
            combined_text = (title_text + " " + body_text).lower()
            
            if normalized_name.lower() in combined_text:
                return True
            
            logger.debug(f"Company name '{normalized_name}' not found in {url}")
            return False
            
        except Exception as e:
            logger.debug(f"Error validating {url}: {e}")
            return False

    def _normalize_company_name(self, name: str) -> str:
        """
        Normalize company name for matching (remove legal suffixes).
        
        Args:
            name: Company name
            
        Returns:
            str: Normalized name
        """
        # Remove common German legal entity suffixes
        suffixes = [
            r'\s+GmbH.*$', r'\s+AG.*$', r'\s+KG.*$', r'\s+mbH.*$',
            r'\s+SE.*$', r'\s+e\.K\..*$', r'\s+OHG.*$', r'\s+PartG.*$',
            r'\s+gGmbH.*$', r'\s+UG.*$'
        ]
        
        normalized = name
        for suffix in suffixes:
            normalized = re.sub(suffix, '', normalized, flags=re.IGNORECASE)
        
        return normalized.strip()


"""
Organization service - handles parsing, deduplication, and population of organizations.
"""

import csv
import logging
import re
from typing import Dict, List, Optional, Tuple
from sqlalchemy.orm import Session
from backend.src.models.organization import Organization
from backend.src.services.website_finder import WebsiteFinder
from backend.src.services.ai_service import AIService
import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class OrganizationService:
    """Service to manage organization data from CSV and external sources."""
    
    def __init__(self, db: Session):
        self.db = db
        self.website_finder = WebsiteFinder()
        self.ai_service = AIService()

    def parse_csv(self, csv_path: str) -> List[Dict]:
        """Parse organizations CSV and deduplicate by vat_id."""
        logger.info(f"Parsing CSV: {csv_path}")
        
        orgs_by_vat = {}
        
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            
            for row in reader:
                raw_vat_id = row.get('organisationIdentifier', '').strip()
                vat_id = self._normalize_vat_id(raw_vat_id)
                
                if not vat_id:
                    logger.warning(f"Skipping row with invalid VAT ID: {raw_vat_id}")
                    continue
                
                org = {
                    'vat_id': vat_id,
                    'name': row.get('organisationName', '').strip(),
                    'url_address': row.get('organisationInternetAddress', '').strip() or None,
                    'extra_data': {
                        'city': row.get('organisationCity', '').strip(),
                        'postal_code': row.get('organisationPostCode', '').strip(),
                        'country_subdivision': row.get('organisationCountrySubdivision', '').strip(),
                        'country_code': row.get('organisationCountryCode', '').strip(),
                        'role': row.get('organisationRole', '').strip(),
                        'size': row.get('winnerSize', '').strip() or None,
                        'nationality': row.get('winnerOwnerNationality', '').strip() or None,
                        'listed': row.get('winnerListed', '').strip().lower() == 'true',
                    }
                }
                
                # Deduplicate: keep entry with most fields filled
                if vat_id in orgs_by_vat:
                    existing = orgs_by_vat[vat_id]
                    if org['url_address'] and not existing['url_address']:
                        orgs_by_vat[vat_id] = org
                    elif self._count_filled_fields(org) > self._count_filled_fields(existing):
                        orgs_by_vat[vat_id] = org
                else:
                    orgs_by_vat[vat_id] = org
        
        organizations = list(orgs_by_vat.values())
        logger.info(f"Parsed {len(organizations)} unique organizations from CSV")
        
        return organizations

    def _normalize_vat_id(self, raw_vat_id: str) -> Optional[str]:
        """Normalize German VAT ID to standard format (e.g., DEXXXXXXXXX)."""
        if not raw_vat_id:
            return None
        
        cleaned = raw_vat_id.upper()
        cleaned = re.sub(r'^(USTID\.?|UST\.?-?ID\.?-?NR\.?|VAT REG\. NO\.?|EUID|HRB)\s*:?\s*', '', cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r'\s+', '', cleaned)
        
        match = re.search(r'(DE\d{9}|\d{9})', cleaned)
        if match:
            vat_id = match.group(1)
            if not vat_id.startswith('DE'):
                vat_id = 'DE' + vat_id
            return vat_id
        
        if cleaned.startswith('DE') and any(c.isdigit() for c in cleaned):
            return cleaned[:20]
        
        return None

    def _count_filled_fields(self, org: Dict) -> int:
        """Count number of non-empty fields in organization dict for deduplication."""
        count = 0
        if org.get('url_address'):
            count += 1
        for value in org.get('extra_data', {}).values():
            if value:
                count += 1
        return count

    def populate_organizations(
        self,
        csv_path: str,
        find_websites: bool = False,
        generate_searchable: bool = False
    ) -> Dict:
        """Populate organizations table from CSV."""
        organizations = self.parse_csv(csv_path)
        
        stats = {
            'total': len(organizations),
            'inserted': 0,
            'skipped': 0,
            'websites_found': 0,
            'websites_failed': 0,
            'searchable_generated': 0,
            'ai_cost': 0.0
        }
        
        for org_data in organizations:
            try:
                existing = self.db.query(Organization).filter_by(
                    vat_id=org_data['vat_id']
                ).first()
                
                if existing:
                    stats['skipped'] += 1
                    continue
                
                if find_websites and not org_data['url_address']:
                    city = org_data['extra_data'].get('city')
                    url = self.website_finder.find_website(
                        org_data['name'],
                        city,
                        org_data['vat_id']
                    )
                    if url:
                        org_data['url_address'] = url
                        stats['websites_found'] += 1
                    else:
                        stats['websites_failed'] += 1
                
                if generate_searchable:
                    searchable_text, cost = self._generate_searchable_text(org_data)
                    org_data['searchable_text'] = searchable_text
                    stats['searchable_generated'] += 1
                    stats['ai_cost'] += cost
                
                org = Organization(
                    vat_id=org_data['vat_id'],
                    name=org_data['name'],
                    url_address=org_data['url_address'],
                    extra_data=org_data['extra_data'],
                    searchable_text=org_data.get('searchable_text')
                )
                
                self.db.add(org)
                stats['inserted'] += 1
                
                if stats['inserted'] % 50 == 0:
                    self.db.commit()
                    logger.info(f"Progress: {stats['inserted']}/{len(organizations)} organizations inserted")
                
            except Exception as e:
                logger.error(f"Error processing organization {org_data.get('name')}: {e}")
                self.db.rollback()
                continue
        
        self.db.commit()
        
        logger.info(f"✓ Organization population complete: {stats}")
        return stats

    def find_and_update_websites(self, limit: Optional[int] = None, org_id: Optional[str] = None) -> Dict:
        """Find websites for organizations that don't have one, for a specific ID or a general limit."""
        if org_id:
            org = self.db.query(Organization).filter(Organization.id == org_id).first()
            if not org:
                logger.error(f"Organization with ID {org_id} not found.")
                return {'total': 0, 'found': 0, 'failed': 1}
            orgs_to_process = [org]
        else:
            query = self.db.query(Organization).filter(Organization.url_address.is_(None))
            if limit:
                query = query.limit(limit)
            orgs_to_process = query.all()
        
        if not orgs_to_process:
            logger.info("No organizations found to process for website discovery.")
            return {'total': 0, 'found': 0, 'failed': 0}
            
        stats = {
            'total_processed': len(orgs_to_process),
            'found': 0,
            'failed': 0,
        }
        
        logger.info(f"Finding websites for {len(orgs_to_process)} organization(s)...")
        
        for org in orgs_to_process:
            try:
                if org.url_address: # Skip if it somehow already has a URL (e.g., specific ID case)
                    logger.info(f"Skipping {org.name}, already has a website.")
                    continue
                    
                city = org.extra_data.get('city') if org.extra_data else None
                
                url = self.website_finder.find_website(org.name, city, org.vat_id)
                
                if url:
                    org.url_address = url
                    self.db.commit()
                    stats['found'] += 1
                    logger.info(f"✓ Found website for {org.name}: {url}")
                else:
                    stats['failed'] += 1
                    logger.warning(f"✗ No website found for {org.name}")
                
            except Exception as e:
                logger.error(f"Error finding website for {org.name}: {e}")
                stats['failed'] += 1
                self.db.rollback()
                continue
        
        logger.info(f"✓ Website discovery complete: Found {stats['found']}, Failed {stats['failed']}")
        return stats

    def generate_searchable_text(
        self,
        org_id: Optional[str] = None,
        limit: Optional[int] = None,
        force: bool = False
    ) -> Dict:
        """Generate AI searchable text for organizations."""
        if org_id:
            org = self.db.query(Organization).filter(Organization.id == org_id).first()
            if not org:
                raise ValueError(f"Organization {org_id} not found")
            orgs = [org]
        else:
            if force:
                query = self.db.query(Organization)
            else:
                query = self.db.query(Organization).filter(
                    Organization.searchable_text.is_(None)
                )
            
            if limit:
                query = query.limit(limit)
            
            orgs = query.all()
        
        stats = {
            'total': len(orgs),
            'generated': 0,
            'failed': 0,
            'total_cost': 0.0,
            'with_website': 0,
            'without_website': 0
        }
        
        logger.info(f"Generating searchable text for {len(orgs)} organizations...")
        
        for org in orgs:
            try:
                org_data = {
                    'name': org.name,
                    'vat_id': org.vat_id,
                    'url_address': org.url_address,
                    'extra_data': org.extra_data or {}
                }
                
                searchable_text, cost = self._generate_searchable_text(org_data)
                
                org.searchable_text = searchable_text
                self.db.commit()
                
                stats['generated'] += 1
                stats['total_cost'] += cost
                
                if org.url_address:
                    stats['with_website'] += 1
                else:
                    stats['without_website'] += 1
                
                logger.info(f"✓ Generated searchable text for {org.name} (cost: ${cost:.6f})")
                
            except Exception as e:
                logger.error(f"Error generating searchable text for {org.name}: {e}")
                stats['failed'] += 1
                self.db.rollback()
                continue
        
        logger.info(f"✓ Searchable text generation complete: {stats}")
        return stats

    def _generate_searchable_text(self, org_data: Dict) -> Tuple[str, float]:
        """Generate AI searchable text for RAG from organization data."""
        try:
            website_content = ""
            if org_data.get('url_address'):
                website_content = self._scrape_website(org_data['url_address'])
            
            if website_content:
                prompt = f"""Generate searchable keywords and phrases for RAG semantic search from this German company information.

Company Name: {org_data['name']}
VAT ID: {org_data['vat_id']}
City: {org_data['extra_data'].get('city', 'N/A')}
Size: {org_data['extra_data'].get('size', 'N/A')}
Website Content (first 1000 chars):
{website_content[:1000]}

Extract: Company sector, products/services, key activities, location keywords, expertise areas, industry keywords.
Output: Space-separated keywords and short phrases optimized for semantic search (German and English where relevant)."""
            else:
                prompt = f"""Generate searchable keywords and phrases for RAG semantic search from this German company information (no website available).

Company Name: {org_data['name']}
VAT ID: {org_data['vat_id']}
City: {org_data['extra_data'].get('city', 'N/A')}
Country Subdivision: {org_data['extra_data'].get('country_subdivision', 'N/A')}
Size: {org_data['extra_data'].get('size', 'N/A')}

Infer: Company sector from name, location keywords, potential services/products, industry keywords.
Output: Space-separated keywords and short phrases optimized for semantic search (German and English where relevant)."""
            
            from openai import OpenAI
            client = OpenAI()
            
            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=150,
                temperature=0.3
            )
            
            searchable_text = response.choices[0].message.content.strip()
            
            input_tokens = len(prompt) // 4
            output_tokens = len(searchable_text) // 4
            cost = (input_tokens * AIService.PRICE_INPUT + output_tokens * AIService.PRICE_OUTPUT) / 1_000_000
            
            return searchable_text, cost
            
        except Exception as e:
            logger.error(f"Error generating searchable text: {e}")
            fallback = f"{org_data['name']} {org_data['extra_data'].get('city', '')} Germany"
            return fallback, 0.0

    def _scrape_website(self, url: str, max_chars: int = 2000) -> str:
        """Scrape website content for AI analysis."""
        try:
            response = requests.get(url, timeout=10, allow_redirects=True)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            for script in soup(["script", "style", "nav", "footer"]):
                script.decompose()
            
            text = soup.get_text(separator=' ', strip=True)
            
            text = re.sub(r'\s+', ' ', text).strip()
            
            return text[:max_chars]
            
        except Exception as e:
            logger.warning(f"Error scraping {url}: {e}")
            return ""


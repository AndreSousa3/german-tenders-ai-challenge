"""Query service - generates and manages tender search queries for organizations."""

import logging
from typing import Dict, List, Optional
from datetime import date, datetime
from sqlalchemy.orm import Session
from backend.src.models.organization import Organization
from backend.src.models.query import Query
from backend.src.services.ai_service import AIService
import requests
from bs4 import BeautifulSoup
import re

logger = logging.getLogger(__name__)


class QueryService:
    """
    Service to generate realistic search queries for organizations.
    """
    
    # Hardcoded dates for query creation (5 dates)
    QUERY_DATES = [
        date(2025, 1, 15),
        date(2025, 2, 15),
        date(2025, 3, 15),
        date(2025, 4, 15),
        date(2025, 5, 15)
    ]
    
    def __init__(self, db: Session):
        self.db = db
        self.ai_service = AIService()

    def generate_queries_for_organizations(self, limit: Optional[int] = None) -> Dict:
        """
        Generate queries for organizations.
        
        Args:
            limit: Maximum number of organizations to process
            
        Returns:
            dict: Statistics about the operation
        """
        # Get organizations with websites (better for query generation)
        query = self.db.query(Organization).filter(
            Organization.url_address.isnot(None)
        ).order_by(Organization.created_at)
        
        if limit:
            query = query.limit(limit)
        
        orgs = query.all()
        
        stats = {
            'total_orgs': len(orgs),
            'processed': 0,
            'failed': 0,
            'total_queries': 0,
            'total_cost': 0.0
        }
        
        logger.info(f"Generating queries for {len(orgs)} organizations...")
        
        for org in orgs:
            try:
                # Check if queries already exist
                existing = self.db.query(Query).filter(
                    Query.organization_id == org.id
                ).first()
                
                if existing:
                    logger.info(f"Queries already exist for {org.name}, skipping")
                    stats['processed'] += 1
                    continue
                
                # Generate text queries using AI
                text_queries, cost = self._generate_text_queries(org)
                stats['total_cost'] += cost
                
                if not text_queries:
                    logger.warning(f"No queries generated for {org.name}")
                    stats['failed'] += 1
                    continue
                
                # Create 25 queries (5 queries × 5 dates)
                queries_created = 0
                for text_query in text_queries:
                    for query_date in self.QUERY_DATES:
                        query = Query(
                            organization_id=org.id,
                            text_query=text_query,
                            issuer_ids=[],  # Empty - all issuers
                            min_base_price=None,
                            max_base_price=None,
                            min_publish_date=None,
                            max_publish_date=None,
                            locations=[],  # Empty - all locations
                            cpvs=[],  # Empty - all CPVs
                            keywords=[],  # Empty - not applicable
                            tender_ids=[],  # Empty - no RAG implementation
                            extra_data={},
                            created_at=datetime.combine(query_date, datetime.min.time())
                        )
                        self.db.add(query)
                        queries_created += 1
                
                self.db.commit()
                stats['processed'] += 1
                stats['total_queries'] += queries_created
                logger.info(f"✓ Created {queries_created} queries for {org.name}")
                
            except Exception as e:
                logger.error(f"Error generating queries for {org.name}: {e}")
                stats['failed'] += 1
                self.db.rollback()
                continue
        
        logger.info(f"✓ Query generation complete: {stats}")
        return stats

    def _generate_text_queries(self, org: Organization) -> tuple[List[str], float]:
        """
        Generate 5 realistic text queries for an organization using AI.
        
        Args:
            org: Organization model
            
        Returns:
            tuple: (list of 5 text queries, cost)
        """
        try:
            # Scrape website for context
            website_content = ""
            if org.url_address:
                website_content = self._scrape_website(org.url_address)
            
            # Infer sector from company name
            sector = self._infer_sector(org.name)
            
            # Get location
            city = org.extra_data.get('city', 'Deutschland') if org.extra_data else 'Deutschland'
            
            # Build prompt
            prompt = f"""Du bist eine deutsche Firma, die nach öffentlichen Ausschreibungen sucht.

Firma: {org.name}
Sektor: {sector}
Stadt: {city}
Website-Inhalt: {website_content[:1000] if website_content else 'Nicht verfügbar'}

Generiere 5 realistische Suchanfragen AUF DEUTSCH, die diese Firma verwenden würde.
Jede Anfrage sollte 5-15 Wörter lang sein, professionell und spezifisch für den Sektor der Firma.

Beispiele:
- "Hochbau Projekte in Bayern unter 500.000 EUR"
- "Straßenbau und Infrastruktur Nordrhein-Westfalen"
- "Sanierung öffentlicher Gebäude München"
- "Lieferung medizinischer Geräte Krankenhäuser"
- "IT-Dienstleistungen öffentliche Verwaltung"

Ausgabe (eine pro Zeile, nur auf Deutsch, keine Nummerierung):"""
            
            # Call OpenAI
            from openai import OpenAI
            client = OpenAI()
            
            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=200,
                temperature=0.7
            )
            
            output = response.choices[0].message.content.strip()
            
            # Parse queries (split by newlines, clean up)
            queries = []
            for line in output.split('\n'):
                line = line.strip()
                # Remove numbering if present (1., 2., etc.)
                line = re.sub(r'^\d+[\.\)]\s*', '', line)
                if line and len(line) > 10:  # Valid query
                    queries.append(line)
            
            # Ensure we have exactly 5 queries
            queries = queries[:5]
            
            if len(queries) < 5:
                logger.warning(f"Only generated {len(queries)} queries for {org.name}, padding with generic")
                # Pad with generic queries
                while len(queries) < 5:
                    queries.append(f"Öffentliche Ausschreibungen {sector} {city}")
            
            # Calculate cost
            input_tokens = len(prompt) // 4
            output_tokens = len(output) // 4
            cost = (input_tokens * AIService.PRICE_INPUT + output_tokens * AIService.PRICE_OUTPUT) / 1_000_000
            
            return queries, cost
            
        except Exception as e:
            logger.error(f"Error generating text queries: {e}")
            return [], 0.0

    def _scrape_website(self, url: str, max_chars: int = 2000) -> str:
        """
        Scrape website content for context.
        
        Args:
            url: Website URL
            max_chars: Maximum characters to extract
            
        Returns:
            str: Extracted text content
        """
        try:
            response = requests.get(url, timeout=10, allow_redirects=True)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # Remove script and style elements
            for script in soup(["script", "style", "nav", "footer"]):
                script.decompose()
            
            # Get text
            text = soup.get_text(separator=' ', strip=True)
            
            # Clean up whitespace
            text = re.sub(r'\s+', ' ', text).strip()
            
            return text[:max_chars]
            
        except Exception as e:
            logger.warning(f"Error scraping {url}: {e}")
            return ""

    def _infer_sector(self, company_name: str) -> str:
        """
        Infer business sector from company name.
        
        Args:
            company_name: Company name
            
        Returns:
            str: Inferred sector (in German)
        """
        name_lower = company_name.lower()
        
        # Common German business sectors
        if any(x in name_lower for x in ['bau', 'hoch', 'tief', 'construction']):
            return 'Bauwesen'
        elif any(x in name_lower for x in ['elektro', 'electric', 'energy']):
            return 'Elektrotechnik'
        elif any(x in name_lower for x in ['it', 'software', 'digital', 'tech']):
            return 'IT-Dienstleistungen'
        elif any(x in name_lower for x in ['architekten', 'planung', 'ingenieur']):
            return 'Planung und Architektur'
        elif any(x in name_lower for x in ['reinigung', 'facility', 'gebäude']):
            return 'Facility Management'
        elif any(x in name_lower for x in ['küchen', 'möbel', 'einrichtung', 'furniture']):
            return 'Ausstattung und Mobiliar'
        elif any(x in name_lower for x in ['transport', 'logistik', 'fuhr']):
            return 'Transport und Logistik'
        elif any(x in name_lower for x in ['garten', 'landschaft', 'grün']):
            return 'Landschaftsbau'
        elif any(x in name_lower for x in ['sanitär', 'heizung', 'klima']):
            return 'Sanitär und Heizung'
        elif any(x in name_lower for x in ['medizin', 'pharma', 'health']):
            return 'Medizintechnik'
        else:
            return 'Dienstleistungen'


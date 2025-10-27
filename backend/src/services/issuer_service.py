"""
Issuer service - generates searchable text for public entities (issuers).
"""

import logging
from typing import Dict, Optional, Tuple
from sqlalchemy.orm import Session
from backend.src.models.issuer import Issuer
from backend.src.services.ai_service import AIService
from openai import OpenAI

logger = logging.getLogger(__name__)


class IssuerService:
    """
    Service to generate searchable text for issuers (public entities).
    """
    
    def __init__(self, db: Session):
        self.db = db
        self.ai_service = AIService()

    def generate_searchable_text(
        self,
        issuer_id: Optional[str] = None,
        limit: Optional[int] = None,
        force: bool = False
    ) -> Dict:
        """
        Generate AI searchable text for issuers.
        
        Args:
            issuer_id: Specific issuer ID to process (optional)
            limit: Maximum number of issuers to process (if issuer_id not provided)
            force: If True, regenerate even if searchable_text already exists
            
        Returns:
            dict: Statistics about the operation
        """
        # Get issuers to process
        if issuer_id:
            # Process specific issuer
            issuer = self.db.query(Issuer).filter(Issuer.id == issuer_id).first()
            if not issuer:
                raise ValueError(f"Issuer {issuer_id} not found")
            issuers = [issuer]
        else:
            # Process multiple issuers
            if force:
                query = self.db.query(Issuer)
            else:
                query = self.db.query(Issuer).filter(
                    Issuer.searchable_text.is_(None)
                )
            
            if limit:
                query = query.limit(limit)
            
            issuers = query.all()
        
        stats = {
            'total': len(issuers),
            'generated': 0,
            'failed': 0,
            'total_cost': 0.0
        }
        
        logger.info(f"Generating searchable text for {len(issuers)} issuers...")
        
        for issuer in issuers:
            try:
                # Generate searchable text
                searchable_text, cost = self._generate_searchable_text(issuer)
                
                # Update issuer
                issuer.searchable_text = searchable_text
                self.db.commit()
                
                stats['generated'] += 1
                stats['total_cost'] += cost
                
                logger.info(f"✓ Generated searchable text for {issuer.name} (cost: ${cost:.6f})")
                
            except Exception as e:
                logger.error(f"Error generating searchable text for {issuer.name}: {e}")
                stats['failed'] += 1
                self.db.rollback()
                continue
        
        logger.info(f"✓ Issuer searchable text generation complete: {stats}")
        return stats

    def _generate_searchable_text(self, issuer: Issuer) -> Tuple[str, float]:
        """
        Generate AI searchable text for an issuer.
        
        Args:
            issuer: Issuer model
            
        Returns:
            tuple: (searchable_text, cost)
        """
        try:
            # Infer issuer type and sector
            issuer_type = self._infer_issuer_type(issuer.name)
            sector = self._infer_sector(issuer.name)
            
            # Build prompt
            prompt = f"""Generate searchable keywords and phrases for RAG semantic search for this German public entity (issuer).

Public Entity: {issuer.name}
Type: {issuer_type}
Sector: {sector}
City: {issuer.city or 'N/A'}
District: {issuer.district or 'N/A'}
Region (NUT-III): {issuer.nut_iii or 'N/A'}

Extract: Entity type keywords, sector keywords, location keywords (city, district, region), public procurement keywords, German and English equivalents where relevant.

Output: Space-separated keywords and short phrases optimized for semantic search."""
            
            # Call OpenAI
            client = OpenAI()
            
            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=120,
                temperature=0.3
            )
            
            searchable_text = response.choices[0].message.content.strip()
            
            # Calculate cost
            input_tokens = len(prompt) // 4
            output_tokens = len(searchable_text) // 4
            cost = (input_tokens * AIService.PRICE_INPUT + output_tokens * AIService.PRICE_OUTPUT) / 1_000_000
            
            return searchable_text, cost
            
        except Exception as e:
            logger.error(f"Error generating searchable text: {e}")
            # Fallback: basic keywords from name and location
            fallback = f"{issuer.name} {issuer.city or ''} {issuer.district or ''} öffentlich public entity Germany"
            return fallback, 0.0

    def _infer_issuer_type(self, name: str) -> str:
        """
        Infer issuer type from name.
        
        Args:
            name: Issuer name
            
        Returns:
            str: Issuer type (in German)
        """
        name_lower = name.lower()
        
        if any(x in name_lower for x in ['gemeinde', 'stadt', 'city', 'municipality']):
            return 'Gemeinde/Stadt'
        elif any(x in name_lower for x in ['landkreis', 'kreis', 'county']):
            return 'Landkreis'
        elif any(x in name_lower for x in ['land ', 'bundesland', 'state']):
            return 'Bundesland'
        elif any(x in name_lower for x in ['bund', 'federal', 'republik']):
            return 'Bundesbehörde'
        elif any(x in name_lower for x in ['universität', 'hochschule', 'university']):
            return 'Hochschule'
        elif any(x in name_lower for x in ['krankenhaus', 'klinik', 'hospital']):
            return 'Krankenhaus'
        elif any(x in name_lower for x in ['schule', 'school']):
            return 'Schule'
        elif any(x in name_lower for x in ['polizei', 'police']):
            return 'Polizei'
        elif any(x in name_lower for x in ['feuerwehr', 'fire']):
            return 'Feuerwehr'
        elif any(x in name_lower for x in ['amt', 'behörde', 'office']):
            return 'Behörde'
        else:
            return 'Öffentliche Einrichtung'

    def _infer_sector(self, name: str) -> str:
        """
        Infer public sector from name.
        
        Args:
            name: Issuer name
            
        Returns:
            str: Public sector (in German)
        """
        name_lower = name.lower()
        
        if any(x in name_lower for x in ['bau', 'infrastruktur', 'construction']):
            return 'Bau und Infrastruktur'
        elif any(x in name_lower for x in ['bildung', 'schule', 'universität', 'education']):
            return 'Bildung'
        elif any(x in name_lower for x in ['gesundheit', 'krankenhaus', 'klinik', 'health']):
            return 'Gesundheitswesen'
        elif any(x in name_lower for x in ['verkehr', 'transport', 'straße']):
            return 'Verkehr und Mobilität'
        elif any(x in name_lower for x in ['umwelt', 'energie', 'environment']):
            return 'Umwelt und Energie'
        elif any(x in name_lower for x in ['sicherheit', 'polizei', 'feuerwehr']):
            return 'Öffentliche Sicherheit'
        elif any(x in name_lower for x in ['sozial', 'jugend', 'social']):
            return 'Sozialwesen'
        elif any(x in name_lower for x in ['kultur', 'museum', 'theater']):
            return 'Kultur'
        elif any(x in name_lower for x in ['sport', 'freizeit']):
            return 'Sport und Freizeit'
        else:
            return 'Öffentliche Verwaltung'


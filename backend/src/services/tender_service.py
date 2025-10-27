"""Tender Service Business logic for processing and storing tender data."""

import logging
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from backend.src.models import Tender, Issuer

logger = logging.getLogger(__name__)


class TenderService:
    """Service for managing tender data."""
    
    def __init__(self, db: Session):
        """
        Initialize service with database session.
        
        Args:
            db: SQLAlchemy database session
        """
        self.db = db
    
    def process_and_store_tender(
        self,
        tender_data: Dict,
        issuers_data: List[Dict]
    ) -> Optional[Tender]:
        """
        Process tender and issuer data and store in database.
        
        Args:
            tender_data: Tender information dict
            issuers_data: List of issuer information dicts
        
        Returns:
            Created Tender object or None if failed
        """
        try:
            # First, process the issuer (we need the issuer_id for the tender)
            issuer = self._process_issuer(issuers_data)
            
            if not issuer:
                logger.warning(f"No issuer found for tender {tender_data.get('contract_number')}")
                return None
            
            # Create tender with issuer_id
            tender = self._create_tender(tender_data, issuer.id)
            
            return tender
            
        except Exception as e:
            logger.error(f"Error processing tender: {e}")
            self.db.rollback()
            return None
    
    def _process_issuer(self, issuers_data: List[Dict]) -> Optional[Issuer]:
        """
        Process issuer data and get or create issuer in database.
        
        Args:
            issuers_data: List of issuer dicts (usually first one is the main issuer)
        
        Returns:
            Issuer object
        """
        if not issuers_data:
            return None
        
        # Get the first issuer (main contracting party)
        issuer_data = issuers_data[0]
        
        # Try to find existing issuer by name
        name = issuer_data.get('name')
        if not name:
            return None
        
        existing_issuer = self.db.query(Issuer).filter(
            Issuer.name == name
        ).first()
        
        if existing_issuer:
            logger.debug(f"Found existing issuer: {name}")
            return existing_issuer
        
        # Create new issuer
        try:
            issuer = Issuer(
                name=name,
                vat_id=issuer_data.get('vat_id') or f"TEMP-{name[:20]}",  # Temp VAT if missing
                address=issuer_data.get('address') or '',
                postal_code=issuer_data.get('postal_code'),
                nut_iii=issuer_data.get('nut_iii') or 'UNKNOWN',
                city=issuer_data.get('city') or 'Unknown',
                email_address=issuer_data.get('email_address') or f"noemail@{name[:20]}.de",
                district=issuer_data.get('district'),
                municipality=issuer_data.get('municipality'),
                url_address=issuer_data.get('url_address'),
                phone=issuer_data.get('phone'),
                review_body_phone=issuer_data.get('review_body_phone'),
                review_body_email=issuer_data.get('review_body_email'),
                extra_data=issuer_data.get('extra_data', {}),
            )
            
            self.db.add(issuer)
            self.db.commit()
            logger.info(f"Created new issuer: {name}")
            
            return issuer
            
        except IntegrityError as e:
            # Handle race condition - another process created the issuer
            self.db.rollback()
            logger.warning(f"Integrity error creating issuer, fetching existing: {e}")
            return self.db.query(Issuer).filter(Issuer.name == name).first()
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error creating issuer: {e}")
            return None
    
    def _create_tender(self, tender_data: Dict, issuer_id: str) -> Optional[Tender]:
        """
        Create tender in database.
        
        Args:
            tender_data: Tender information dict
            issuer_id: UUID of the issuer
        
        Returns:
            Created Tender object
        """
        try:
            # Check if tender already exists
            contract_number = tender_data.get('contract_number')
            if not contract_number:
                logger.warning("Tender has no contract number, skipping")
                return None
            
            existing = self.db.query(Tender).filter(
                Tender.contract_number == contract_number
            ).first()
            
            if existing:
                logger.debug(f"Tender {contract_number} already exists, skipping")
                return existing
            
            # Generate link_tender from contract number
            link_tender = None
            if contract_number:
                link_tender = f"https://oeffentlichevergabe.de/ui/en/notice/{contract_number}"
            
            tender = Tender(
                contract_number=contract_number,
                title=tender_data.get('title') or 'Untitled',
                base_price=None,  # Not available in XML
                contract_type=tender_data.get('contract_type'),
                eu_funds=tender_data.get('eu_funds', False),
                execution_location=tender_data.get('execution_location'),
                link_tender=link_tender,
                link_documents=tender_data.get('link_documents'),
                link_storage=None,  # Will be populated when documents are uploaded to GCS
                publish_date=tender_data.get('publish_date'),
                submission_deadline_date=tender_data.get('submission_deadline_date'),
                summary=None,  # Will be generated by AI
                award_criteria=tender_data.get('award_criteria', {}),
                cpvs=tender_data.get('cpvs', []),
                execution_deadline_days=tender_data.get('execution_deadline_days'),
                issuer_id=issuer_id,
                renews=tender_data.get('renews', False),
                max_lots=None,  # Not available in XML
                max_lots_per_contestant=None,  # Not available in XML
                extra_data=tender_data.get('extra_data', {}),
                searchable_text=None,  # Will be generated by AI
            )
            
            self.db.add(tender)
            self.db.commit()
            logger.info(f"Created tender: {contract_number}")
            
            return tender
            
        except IntegrityError as e:
            self.db.rollback()
            logger.warning(f"Tender {contract_number} already exists (race condition): {e}")
            return self.db.query(Tender).filter(
                Tender.contract_number == contract_number
            ).first()
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error creating tender: {e}")
            return None
    
    def process_hybrid_batch(
        self,
        tenders: List[Dict],
        issuers: List[Dict],
        fetch_date=None
    ) -> Dict:
        """
        Process batch of tenders and issuers from hybrid CSV+XML parser.
        
        Args:
            tenders: List of tender dicts
            issuers: List of issuer dicts
            fetch_date: Date when tenders were fetched from API (optional)
            
        Returns:
            Statistics dict with success/failure counts
        """
        stats = {
            'total_tenders': len(tenders),
            'total_issuers': len(issuers),
            'tenders_created': 0,
            'tenders_skipped': 0,
            'tenders_no_issuer': 0,
            'issuers_created': 0,
            'issuers_found': 0,
            'errors': 0,
        }
        
        # First, process all issuers
        issuer_map = {}  # vat_id -> issuer object
        for issuer_data in issuers:
            vat_id = issuer_data.get('vat_id')
            if not vat_id:
                continue
                
            issuer = self._get_or_create_issuer(issuer_data)
            if issuer:
                issuer_map[vat_id] = issuer
                if issuer.created_at.date() == datetime.now().date():
                    stats['issuers_created'] += 1
                else:
                    stats['issuers_found'] += 1
        
        # Then process tenders
        for tender_data in tenders:
            try:
                # Check if tender has issuer (should always have now due to entity resolution)
                issuer_vat_id = tender_data.get('issuer_vat_id')
                if not issuer_vat_id or issuer_vat_id not in issuer_map:
                    stats['tenders_no_issuer'] += 1
                    continue
                
                tender = self._create_tender_from_hybrid(tender_data, issuer_map, fetch_date)
                
                if tender:
                    stats['tenders_created'] += 1
                else:
                    stats['tenders_skipped'] += 1
                    
            except Exception as e:
                logger.error(f"Error processing tender {tender_data.get('contract_number')}: {e}")
                stats['errors'] += 1
                continue
        
        return stats
    
    def _get_or_create_issuer(self, issuer_data: Dict) -> Optional[Issuer]:
        """Get or create issuer by VAT ID."""
        vat_id = issuer_data.get('vat_id')
        if not vat_id:
            return None
        
        # Try to find by VAT ID
        existing = self.db.query(Issuer).filter(Issuer.vat_id == vat_id).first()
        if existing:
            return existing
        
        # Create new
        try:
            issuer = Issuer(
                name=issuer_data.get('name') or 'Unknown',
                vat_id=vat_id,
                address=issuer_data.get('address'),
                postal_code=issuer_data.get('postal_code'),
                nut_iii=issuer_data.get('nut_iii'),
                city=issuer_data.get('city'),
                email_address=issuer_data.get('email_address'),
                district=issuer_data.get('district'),
                municipality=issuer_data.get('municipality'),
                url_address=issuer_data.get('url_address'),
                phone=issuer_data.get('phone'),
                review_body_phone=issuer_data.get('review_body_phone'),
                review_body_email=issuer_data.get('review_body_email'),
                extra_data=issuer_data.get('extra_data', {}),
            )
            self.db.add(issuer)
            self.db.commit()
            return issuer
        except IntegrityError:
            self.db.rollback()
            return self.db.query(Issuer).filter(Issuer.vat_id == vat_id).first()
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error creating issuer: {e}")
            return None
    
    def _create_tender_from_hybrid(self, tender_data: Dict, issuer_map: Dict, fetch_date=None) -> Optional[Tender]:
        """Create tender from hybrid data."""
        contract_number = tender_data.get('contract_number')
        notice_id = tender_data.get('notice_id')
        
        # Skip if no identifier
        if not contract_number and not notice_id:
            return None
        
        # Use contract_number or fallback to notice_id
        identifier = contract_number or notice_id
        
        # Check if exists
        existing = self.db.query(Tender).filter(
            Tender.contract_number == identifier
        ).first()
        if existing:
            return None  # Skip duplicates
        
        # Find issuer by VAT ID (should always exist at this point)
        issuer_vat_id = tender_data.get('issuer_vat_id')
        issuer_id = issuer_map[issuer_vat_id].id if issuer_vat_id in issuer_map else None
        
        # This shouldn't happen as we check before calling, but safety check
        if not issuer_id:
            logger.warning(f"Tender {identifier} has no issuer_id, this shouldn't happen!")
            return None
        
        try:
            tender = Tender(
                contract_number=identifier,
                title=tender_data.get('title') or 'Untitled',
                base_price=tender_data.get('base_price'),
                contract_type=tender_data.get('contract_type'),
                eu_funds=tender_data.get('eu_funds', False),
                execution_location=tender_data.get('execution_location'),
                link_tender=f"https://oeffentlichevergabe.de/ui/en/search/details?noticeId={notice_id}" if notice_id else None,
                link_documents=tender_data.get('link_documents'),
                link_storage=None,
                publish_date=tender_data.get('publish_date'),
                submission_deadline_date=tender_data.get('submission_deadline_date'),
                summary=None,
                award_criteria=tender_data.get('award_criteria', {}),
                cpvs=tender_data.get('cpvs', []),
                execution_deadline_days=tender_data.get('execution_deadline_days'),
                issuer_id=issuer_id,
                renews=tender_data.get('renews', False),
                max_lots=tender_data.get('max_lots'),
                max_lots_per_contestant=tender_data.get('max_lots_per_contestant'),
                extra_data=tender_data.get('extra_data', {}),
                searchable_text=None,
                fetch_date=fetch_date,
            )
            
            self.db.add(tender)
            self.db.commit()
            return tender
            
        except IntegrityError:
            self.db.rollback()
            return None
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error creating tender: {e}")
            return None
    
    def get_tender_stats(self) -> Dict:
        """Get statistics about stored tenders."""
        try:
            total_tenders = self.db.query(Tender).count()
            total_issuers = self.db.query(Issuer).count()
            
            return {
                'total_tenders': total_tenders,
                'total_issuers': total_issuers,
            }
        except Exception as e:
            logger.error(f"Error getting stats: {e}")
            return {}



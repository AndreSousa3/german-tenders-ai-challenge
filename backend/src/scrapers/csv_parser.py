"""CSV Parser for German Tender Data
Parses the 19 CSV files from the API and joins them into structured tender/issuer data.
This is the primary data source (covers ~75% of required fields).
"""

import csv
import io
import zipfile
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from collections import defaultdict


class TenderCSVParser:
    """
    Parses CSV format tenders from the API.
    
    The API provides 19 normalized CSV files:
    - notice.csv (main tender info)
    - purpose.csv (title, description, etc)
    - organisation.csv (issuers and other parties)
    - classification.csv (CPV codes)
    - placeOfPerformance.csv (execution location)
    - duration.csv (contract duration)
    - procedure.csv (lots info)
    - tender.csv (pricing)
    - noticeResult.csv (pricing fallback)
    - submissionTerms.csv (tender validity)
    - And 9 more specialized tables
    """
    
    def __init__(self, csv_zip_bytes: bytes):
        """
        Initialize parser with CSV ZIP file bytes.
        
        Args:
            csv_zip_bytes: Raw bytes of the CSV ZIP file from API
        """
        self.csv_zip = zipfile.ZipFile(io.BytesIO(csv_zip_bytes))
        self.csv_data: Dict[str, List[Dict]] = {}
        
    def parse_all_csvs(self) -> None:
        """
        Parse all CSV files in the ZIP into memory.
        Stores in self.csv_data as {filename: [rows]}
        """
        csv_files = [f for f in self.csv_zip.namelist() if f.endswith('.csv')]
        
        for csv_filename in csv_files:
            csv_content = self.csv_zip.read(csv_filename).decode('utf-8')
            reader = csv.DictReader(io.StringIO(csv_content))
            rows = list(reader)
            self.csv_data[csv_filename] = rows
    
    def build_tender_records(self) -> Tuple[List[Dict], List[Dict]]:
        """
        Join CSV tables to build complete tender and issuer records.
        
        Returns:
            Tuple of (tender_records, issuer_records)
            
        Example tender record:
            {
                'notice_id': 'uuid',
                'contract_number': 'internal-id',
                'title': 'Tender title',
                'description': 'Full description',
                'publish_date': '2025-10-23T00:00:00Z',
                'contract_type': 'services',
                'cpvs': ['12345678', '87654321'],
                'execution_location': 'Berlin',
                'base_price': 100000.0,
                'renews': False,
                'max_lots': 3,
                'max_lots_per_contestant': 2,
                ...
            }
        """
        # First, parse all CSVs
        self.parse_all_csvs()
        
        # Build indexes
        tender_records = []
        issuer_records_dict = {}  # key: vat_id, value: issuer_dict
        
        # Start with notice.csv as the base
        notices = self.csv_data.get('notice.csv', [])
        
        for notice in notices:
            notice_id = notice.get('noticeIdentifier')
            if not notice_id:
                continue
            
            # Build tender record
            tender = self._build_tender_from_notice(notice_id, notice)
            
            # Enrich with other CSVs
            self._enrich_tender_with_purpose(tender, notice_id)
            self._enrich_tender_with_classification(tender, notice_id)
            self._enrich_tender_with_location(tender, notice_id)
            self._enrich_tender_with_duration(tender, notice_id)
            self._enrich_tender_with_procedure(tender, notice_id)
            self._enrich_tender_with_pricing(tender, notice_id)
            
            # Extract issuer info (buyer organization)
            issuer = self._extract_issuer_from_organisations(notice_id)
            if issuer:
                vat_id = issuer.get('vat_id')
                if vat_id:
                    # Link tender to issuer
                    tender['issuer_vat_id'] = vat_id
                    # Store issuer (avoid duplicates)
                    if vat_id not in issuer_records_dict:
                        issuer_records_dict[vat_id] = issuer
            
            tender_records.append(tender)
        
        issuer_records = list(issuer_records_dict.values())
        
        return tender_records, issuer_records
    
    def _build_tender_from_notice(self, notice_id: str, notice: Dict) -> Dict:
        """Build initial tender record from notice.csv"""
        return {
            'notice_id': notice_id,
            'notice_version': notice.get('noticeVersion'),
            'publish_date': self._parse_date(notice.get('publicationDate')),
            'form_type': notice.get('formType'),
            'notice_type': notice.get('noticeType'),
            'procedure_id': notice.get('procedureIdentifier'),
            # Fields to be filled by other CSVs
            'contract_number': None,
            'title': None,
            'description': None,
            'contract_type': None,
            'cpvs': [],
            'execution_location': None,
            'base_price': None,
            'renews': False,
            'max_lots': None,
            'max_lots_per_contestant': None,
            'execution_deadline_days': None,
            'issuer_vat_id': None,  # VAT ID to link issuer later
            'extra_data': {},
        }
    
    def _enrich_tender_with_purpose(self, tender: Dict, notice_id: str) -> None:
        """Add title, description, contract type from purpose.csv"""
        purposes = [p for p in self.csv_data.get('purpose.csv', [])
                   if p.get('noticeIdentifier') == notice_id]
        
        # Get main level (no lot-specific)
        main_purpose = next((p for p in purposes if not p.get('lotIdentifier')), None)
        
        if main_purpose:
            tender['contract_number'] = main_purpose.get('internalIdentifier')
            tender['title'] = main_purpose.get('title')
            tender['description'] = main_purpose.get('description')
            tender['contract_type'] = self._map_contract_type(main_purpose.get('mainNature'))
            
            # Store estimated value in extra_data if available
            if main_purpose.get('estimatedValue'):
                tender['extra_data']['estimated_value'] = main_purpose.get('estimatedValue')
                tender['extra_data']['estimated_value_currency'] = main_purpose.get('estimatedValueCurrency')
    
    def _enrich_tender_with_classification(self, tender: Dict, notice_id: str) -> None:
        """Add CPV codes from classification.csv"""
        classifications = [c for c in self.csv_data.get('classification.csv', [])
                          if c.get('noticeIdentifier') == notice_id]
        
        cpv_codes = set()
        for classification in classifications:
            # Main level only (not lot-specific)
            if classification.get('lotIdentifier'):
                continue
                
            if classification.get('mainClassificationCode'):
                cpv_codes.add(classification['mainClassificationCode'])
            
            # Additional codes (may be comma-separated)
            if classification.get('additionalClassificationCodes'):
                codes = classification['additionalClassificationCodes'].split(',')
                cpv_codes.update(code.strip() for code in codes if code.strip())
        
        tender['cpvs'] = sorted(list(cpv_codes))
    
    def _enrich_tender_with_location(self, tender: Dict, notice_id: str) -> None:
        """Add execution location from placeOfPerformance.csv"""
        locations = [loc for loc in self.csv_data.get('placeOfPerformance.csv', [])
                    if loc.get('noticeIdentifier') == notice_id]
        
        # Get main level location
        main_location = next((loc for loc in locations if not loc.get('lotIdentifier')), None)
        
        if main_location:
            city = main_location.get('placePerformanceCity')
            nut_iii = main_location.get('placePerformanceCountrySubdivision')
            
            # Build location string (prefer city, fallback to NUT III)
            if city:
                tender['execution_location'] = city
            elif nut_iii:
                tender['execution_location'] = nut_iii
            
            # Store NUT III in extra_data
            if nut_iii:
                tender['extra_data']['execution_nut_iii'] = nut_iii
    
    def _enrich_tender_with_duration(self, tender: Dict, notice_id: str) -> None:
        """Add contract duration and renewal info from duration.csv"""
        durations = [d for d in self.csv_data.get('duration.csv', [])
                    if d.get('noticeIdentifier') == notice_id]
        
        if durations:
            main_duration = durations[0]
            
            # Calculate execution deadline in days
            period = main_duration.get('durationPeriod')
            unit = main_duration.get('durationPeriodUnit')
            
            if period and unit:
                try:
                    days = self._convert_to_days(float(period), unit)
                    tender['execution_deadline_days'] = days
                except (ValueError, TypeError):
                    pass
            
            # Renewal info
            renewal_max = main_duration.get('renewalMaximum')
            if renewal_max:
                tender['renews'] = True
                tender['extra_data']['renewal_maximum'] = renewal_max
    
    def _enrich_tender_with_procedure(self, tender: Dict, notice_id: str) -> None:
        """Add lots information from procedure.csv"""
        procedures = [p for p in self.csv_data.get('procedure.csv', [])
                     if p.get('noticeIdentifier') == notice_id]
        
        if procedures:
            procedure = procedures[0]
            
            # Lots info
            if procedure.get('lotsMaxAllowed'):
                try:
                    tender['max_lots'] = int(procedure['lotsMaxAllowed'])
                except (ValueError, TypeError):
                    pass
            
            if procedure.get('lotsMaxAwarded'):
                try:
                    tender['max_lots_per_contestant'] = int(procedure['lotsMaxAwarded'])
                except (ValueError, TypeError):
                    pass
            
            # Store procedure type in extra_data
            if procedure.get('procedureType'):
                tender['extra_data']['procedure_type'] = procedure['procedureType']
    
    def _enrich_tender_with_pricing(self, tender: Dict, notice_id: str) -> None:
        """Add base price from tender.csv or noticeResult.csv"""
        # Try tender.csv first
        tenders = [t for t in self.csv_data.get('tender.csv', [])
                  if t.get('noticeIdentifier') == notice_id]
        
        if tenders:
            for t in tenders:
                value = t.get('tenderValue')
                if value:
                    try:
                        tender['base_price'] = float(value)
                        tender['extra_data']['base_price_currency'] = t.get('tenderValueCurrency', 'EUR')
                        tender['extra_data']['base_price_source'] = 'tender.csv'
                        return
                    except (ValueError, TypeError):
                        continue
        
        # Fallback to noticeResult.csv
        results = [r for r in self.csv_data.get('noticeResult.csv', [])
                  if r.get('noticeIdentifier') == notice_id]
        
        if results:
            result = results[0]
            value = result.get('noticeValue')
            if value:
                try:
                    tender['base_price'] = float(value)
                    tender['extra_data']['base_price_currency'] = result.get('noticeValueCurrency', 'EUR')
                    tender['extra_data']['base_price_source'] = 'noticeResult.csv'
                except (ValueError, TypeError):
                    pass
    
    def _extract_issuer_from_organisations(self, notice_id: str) -> Optional[Dict]:
        """Extract issuer (buyer) from organisation.csv"""
        organisations = [org for org in self.csv_data.get('organisation.csv', [])
                        if org.get('noticeIdentifier') == notice_id]
        
        # Find buyer organization
        buyer = next((org for org in organisations 
                     if org.get('organisationRole') == 'buyer'), None)
        
        if not buyer:
            return None
        
        vat_id = buyer.get('organisationIdentifier')
        
        return {
            'vat_id': vat_id if vat_id else None,
            'vat_source': 'csv' if vat_id else None,  # Track where VAT came from
            'name': buyer.get('organisationName'),
            'city': buyer.get('organisationCity'),
            'postal_code': buyer.get('organisationPostCode'),
            'nut_iii': buyer.get('organisationCountrySubdivision'),
            'url_address': buyer.get('organisationInternetAddress'),
            'country_code': buyer.get('organisationCountryCode'),
            'notice_id': notice_id,  # Keep for XML enrichment
            # Contact details not in CSV (need XML enrichment)
            'address': None,
            'phone': None,
            'email_address': None,
            'district': None,
            'municipality': None,
            'review_body_phone': None,
            'review_body_email': None,
            'extra_data': {},
        }
    
    @staticmethod
    def _parse_date(date_str: Optional[str]) -> Optional[datetime]:
        """Parse ISO date string to datetime object"""
        if not date_str:
            return None
        try:
            # Handle both formats: 2025-10-23T00:00:00Z and 2025-10-23+02:00
            if 'T' in date_str:
                return datetime.fromisoformat(date_str.replace('Z', '+00:00'))
            else:
                return datetime.fromisoformat(date_str)
        except (ValueError, TypeError):
            return None
    
    @staticmethod
    def _convert_to_days(value: float, unit: str) -> int:
        """Convert duration to days"""
        unit = unit.upper()
        if unit == 'DAY':
            return int(value)
        elif unit == 'MONTH':
            return int(value * 30)
        elif unit == 'YEAR':
            return int(value * 365)
        else:
            return int(value)  # Assume days
    
    @staticmethod
    def _map_contract_type(nature: Optional[str]) -> Optional[str]:
        """Map mainNature to our contract_type field"""
        if not nature:
            return None
        
        mapping = {
            'services': 'Services',
            'works': 'Construction',
            'supplies': 'Supplies',
            'social-services': 'Services',
        }
        
        return mapping.get(nature.lower(), nature)


def parse_csv_tenders(csv_zip_bytes: bytes) -> Tuple[List[Dict], List[Dict]]:
    """
    Convenience function to parse CSV tenders.
    
    Args:
        csv_zip_bytes: Raw bytes of the CSV ZIP file
        
    Returns:
        Tuple of (tender_records, issuer_records)
    """
    parser = TenderCSVParser(csv_zip_bytes)
    return parser.build_tender_records()


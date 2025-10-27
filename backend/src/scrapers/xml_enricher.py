"""XML Enricher for Tender Data
Enriches CSV data with fields that are only available in XML:
- submission_deadline_date
- link_documents
- award_criteria
- issuer contact details (address, phone, email)
"""

import xml.etree.ElementTree as ET
import zipfile
import io
from typing import Dict, Optional, List, Tuple
from datetime import datetime
import hashlib


# XML Namespaces
NS = {
    'cbc': 'urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2',
    'cac': 'urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2',
    'ext': 'urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2',
    'efext': 'http://data.europa.eu/p27/eforms-ubl-extensions/1',
    'efac': 'http://data.europa.eu/p27/eforms-ubl-extension-aggregate-components/1',
    'efbc': 'http://data.europa.eu/p27/eforms-ubl-extension-basic-components/1',
}


class XMLEnricher:
    """
    Enriches tender/issuer data from CSV with missing fields from XML.
    """
    
    def __init__(self, xml_zip_bytes: bytes):
        """
        Initialize enricher with XML ZIP file bytes.
        
        Args:
            xml_zip_bytes: Raw bytes of the XML ZIP file from API
        """
        self.xml_zip = zipfile.ZipFile(io.BytesIO(xml_zip_bytes))
        self.xml_cache = {}  # Cache parsed XMLs by notice_id
    
    def enrich_tender(self, tender: Dict) -> Dict:
        """
        Enrich tender data with XML fields.
        
        Args:
            tender: Tender dict from CSV parser
            
        Returns:
            Enriched tender dict
        """
        notice_id = tender.get('notice_id')
        if not notice_id:
            return tender
        
        # Get XML for this tender
        root = self._get_xml_for_notice(notice_id)
        if not root:
            return tender
        
        # Extract missing fields
        tender['submission_deadline_date'] = self._extract_submission_deadline(root)
        tender['link_documents'] = self._extract_document_links(root)
        tender['award_criteria'] = self._extract_award_criteria(root)
        tender['eu_funds'] = self._extract_eu_funds(root)
        
        return tender
    
    def enrich_issuer(self, issuer: Dict, notice_id: str) -> Dict:
        """
        Enrich issuer data with XML contact details.
        
        Args:
            issuer: Issuer dict from CSV parser
            notice_id: Notice ID to find XML
            
        Returns:
            Enriched issuer dict
        """
        # Get XML for this tender
        root = self._get_xml_for_notice(notice_id)
        if not root:
            return issuer
        
        # Extract contact details
        contacts = self._extract_issuer_contacts(root)
        issuer.update(contacts)
        
        return issuer
    
    def _get_xml_for_notice(self, notice_id: str) -> Optional[ET.Element]:
        """Get and parse XML for a notice_id"""
        # Check cache
        if notice_id in self.xml_cache:
            return self.xml_cache[notice_id]
        
        # Find XML file (format: {notice_id}-{version}.xml)
        xml_files = [f for f in self.xml_zip.namelist() 
                     if f.startswith(notice_id) and f.endswith('.xml')]
        
        if not xml_files:
            return None
        
        # Parse first match
        try:
            xml_content = self.xml_zip.read(xml_files[0])
            root = ET.fromstring(xml_content)
            self.xml_cache[notice_id] = root
            return root
        except:
            return None
    
    def _extract_submission_deadline(self, root: ET.Element) -> Optional[datetime]:
        """Extract submission deadline date from XML"""
        # Try multiple possible locations
        paths = [
            './/cac:TenderSubmissionDeadlinePeriod/cbc:EndDate',
            './/cac:TenderingProcess/cac:TenderSubmissionDeadlinePeriod/cbc:EndDate',
        ]
        
        for path in paths:
            elem = root.find(path, NS)
            if elem is not None and elem.text:
                try:
                    # Parse date (format: 2025-11-19+01:00)
                    return datetime.fromisoformat(elem.text)
                except:
                    continue
        
        return None
    
    def _extract_document_links(self, root: ET.Element) -> Optional[str]:
        """Extract document link from XML"""
        # Look for ExternalReference URI
        paths = [
            './/cac:CallForTendersDocumentReference//cac:ExternalReference/cbc:URI',
            './/cac:ExternalReference/cbc:URI',
        ]
        
        for path in paths:
            elem = root.find(path, NS)
            if elem is not None and elem.text:
                return elem.text
        
        return None
    
    def _extract_award_criteria(self, root: ET.Element) -> Optional[Dict]:
        """Extract award criteria (price vs quality weights) from XML"""
        criteria = {}
        
        # Find all award criterion elements
        award_elems = root.findall('.//cac:AwardingCriterion/cac:SubordinateAwardingCriterion', NS)
        
        for elem in award_elems:
            criterion_type = elem.find('.//cbc:AwardingCriterionTypeCode', NS)
            name = elem.find('.//cbc:Name', NS)
            weight = elem.find('.//efac:AwardCriterionParameter/efbc:ParameterNumeric', NS)
            
            if criterion_type is not None and criterion_type.text:
                ctype = criterion_type.text
                cname = name.text if name is not None and name.text else ctype
                cweight = weight.text if weight is not None and weight.text else None
                
                if cweight:
                    try:
                        criteria[cname] = float(cweight)
                    except:
                        pass
        
        return criteria if criteria else None
    
    def _extract_eu_funds(self, root: ET.Element) -> bool:
        """Check if tender qualifies for EU funds"""
        elem = root.find('.//cbc:FundingProgramCode', NS)
        if elem is not None and elem.text:
            # 'no-eu-funds' means no EU funding
            return elem.text != 'no-eu-funds'
        return False
    
    def _extract_issuer_contacts(self, root: ET.Element) -> Dict:
        """Extract issuer contact details from XML"""
        contacts = {
            'address': None,
            'phone': None,
            'email_address': None,
            'district': None,
            'municipality': None,
            'review_body_phone': None,
            'review_body_email': None,
        }
        
        # Find buyer organization in extensions
        orgs = root.findall('.//efac:Organization', NS)
        
        for org in orgs:
            # Check if it's the main contracting party
            company = org.find('.//efac:Company', NS)
            if company is None:
                continue
            
            # Extract address
            street = company.find('.//cac:PostalAddress/cbc:StreetName', NS)
            if street is not None and street.text:
                contacts['address'] = street.text
            
            # Extract contact info
            contact = company.find('.//cac:Contact', NS)
            if contact is not None:
                phone = contact.find('cbc:Telephone', NS)
                email = contact.find('cbc:ElectronicMail', NS)
                
                if phone is not None and phone.text:
                    contacts['phone'] = phone.text
                if email is not None and email.text:
                    contacts['email_address'] = email.text
            
            # If we found contact info, this is likely the main org
            if contacts['phone'] or contacts['email_address']:
                break
        
        return contacts


def generate_synthetic_vat_id(issuer_data: Dict) -> str:
    """
    Generate a synthetic VAT ID using deterministic hashing.
    
    Uses: name + city + country to create a stable identifier.
    Format: SYNTH-{8-char-hash}
    
    Args:
        issuer_data: Issuer dict with name, city, country_code
        
    Returns:
        Synthetic VAT ID string
    """
    # Normalize inputs (lowercase, strip whitespace)
    name = (issuer_data.get('name') or '').lower().strip()
    city = (issuer_data.get('city') or '').lower().strip()
    country = (issuer_data.get('country_code') or 'DE').upper()
    
    # Create deterministic hash
    hash_input = f"{name}|{city}|{country}".encode('utf-8')
    hash_digest = hashlib.sha256(hash_input).hexdigest()[:8]
    
    return f"SYNTH-{hash_digest.upper()}"


def extract_vat_from_xml(enricher: 'XMLEnricher', notice_id: str) -> Optional[str]:
    """
    Extract VAT ID / Company ID from XML.
    
    Searches for <cac:PartyLegalEntity><cbc:CompanyID> in organization sections.
    
    Args:
        enricher: XMLEnricher instance with loaded XML files
        notice_id: Notice ID to find XML
        
    Returns:
        VAT ID string or None
    """
    root = enricher._get_xml_for_notice(notice_id)
    if not root:
        return None
    
    # Try to find CompanyID in party legal entity
    # Path: //efac:Organizations/efac:Organization/efac:Company/cac:PartyLegalEntity/cbc:CompanyID
    try:
        orgs = root.findall('.//efac:Organization', NS)
        for org in orgs:
            company_ids = org.findall('.//cac:PartyLegalEntity/cbc:CompanyID', NS)
            for company_id in company_ids:
                if company_id.text and company_id.text.strip() and company_id.text.strip() != '-':
                    return company_id.text.strip()
    except Exception:
        pass
    
    return None


def extract_issuer_from_xml(enricher: 'XMLEnricher', notice_id: str) -> Optional[Dict]:
    """
    Extract complete issuer information from XML.
    
    Used when CSV parser couldn't find the issuer (fallback strategy).
    
    Args:
        enricher: XMLEnricher instance with loaded XML files
        notice_id: Notice ID to find XML
        
    Returns:
        Issuer dict or None
    """
    root = enricher._get_xml_for_notice(notice_id)
    if not root:
        return None
    
    try:
        # Find buyer organization (first org with role or just first org)
        orgs = root.findall('.//efac:Organization', NS)
        if not orgs:
            return None
        
        # Try to find buyer - usually first organization
        buyer_org = orgs[0]
        company = buyer_org.find('.//efac:Company', NS)
        if company is None:
            return None
        
        # Extract name
        name_elem = company.find('.//cac:PartyName/cbc:Name', NS)
        if name_elem is None or not name_elem.text:
            return None
        
        name = name_elem.text.strip()
        
        # Extract VAT ID
        vat_id = None
        company_id_elem = company.find('.//cac:PartyLegalEntity/cbc:CompanyID', NS)
        if company_id_elem is not None and company_id_elem.text and company_id_elem.text.strip() != '-':
            vat_id = company_id_elem.text.strip()
        
        # Extract address info
        postal_address = company.find('.//cac:PostalAddress', NS)
        city = None
        postal_code = None
        nut_iii = None
        country_code = None
        
        if postal_address is not None:
            city_elem = postal_address.find('cbc:CityName', NS)
            if city_elem is not None and city_elem.text:
                city = city_elem.text.strip()
            
            postal_elem = postal_address.find('cbc:PostalZone', NS)
            if postal_elem is not None and postal_elem.text:
                postal_code = postal_elem.text.strip()
            
            nuts_elem = postal_address.find('cbc:CountrySubentityCode', NS)
            if nuts_elem is not None and nuts_elem.text:
                nut_iii = nuts_elem.text.strip()
            
            country_elem = postal_address.find('.//cbc:IdentificationCode', NS)
            if country_elem is not None and country_elem.text:
                country_code = country_elem.text.strip()
        
        # Extract contact
        email = None
        phone = None
        contact = company.find('.//cac:Contact', NS)
        if contact is not None:
            email_elem = contact.find('cbc:ElectronicMail', NS)
            if email_elem is not None and email_elem.text:
                email = email_elem.text.strip()
            
            phone_elem = contact.find('cbc:Telephone', NS)
            if phone_elem is not None and phone_elem.text:
                phone = phone_elem.text.strip()
        
        # If no VAT from XML, generate synthetic
        if not vat_id:
            issuer_data = {
                'name': name,
                'city': city,
                'country_code': country_code or 'DE',
            }
            vat_id = generate_synthetic_vat_id(issuer_data)
            vat_source = 'synthetic'
        else:
            vat_source = 'xml'
        
        return {
            'vat_id': vat_id,
            'vat_source': vat_source,
            'name': name,
            'city': city,
            'postal_code': postal_code,
            'nut_iii': nut_iii,
            'country_code': country_code,
            'email_address': email,
            'phone': phone,
            'notice_id': notice_id,
            'address': None,
            'district': None,
            'municipality': None,
            'url_address': None,
            'review_body_phone': None,
            'review_body_email': None,
            'extra_data': {},
        }
        
    except Exception as e:
        return None


def enrich_from_xml(tenders: List[Dict], issuers: List[Dict], 
                    xml_zip_bytes: bytes) -> tuple[List[Dict], List[Dict], Dict]:
    """
    Convenience function to enrich tender/issuer data with XML.
    
    Args:
        tenders: List of tender dicts from CSV
        issuers: List of issuer dicts from CSV
        xml_zip_bytes: Raw bytes of XML ZIP file
        
    Returns:
        Tuple of (enriched_tenders, enriched_issuers, enrichment_stats)
    """
    enricher = XMLEnricher(xml_zip_bytes)
    
    stats = {
        'tenders_enriched_from_xml': 0,
        'tenders_csv_only': 0,
        'issuers_vat_from_csv': 0,
        'issuers_vat_from_xml': 0,
        'issuers_vat_synthetic': 0,
    }
    
    # Enrich tenders
    enriched_tenders = []
    for tender in tenders:
        # Check if XML data is available for this tender
        notice_id = tender.get('notice_id')
        had_xml_data = False
        
        if notice_id:
            root = enricher._get_xml_for_notice(notice_id)
            had_xml_data = root is not None
        
        enriched = enricher.enrich_tender(tender)
        enriched_tenders.append(enriched)
        
        if had_xml_data:
            stats['tenders_enriched_from_xml'] += 1
        else:
            stats['tenders_csv_only'] += 1
    
    # Entity Resolution: Multi-source VAT ID assignment
    enriched_issuers = []
    issuer_by_vat = {}  # Track issuers by VAT ID to avoid duplicates
    
    # First, process issuers from CSV
    for issuer in issuers:
        # Phase 1: CSV VAT ID (already exists)
        if issuer.get('vat_id') and issuer.get('vat_source') == 'csv':
            stats['issuers_vat_from_csv'] += 1
            enriched_issuers.append(issuer)
            issuer_by_vat[issuer['vat_id']] = issuer
            continue
        
        # Phase 2: Try to extract VAT from XML
        notice_id = issuer.get('notice_id')
        if notice_id:
            xml_vat = extract_vat_from_xml(enricher, notice_id)
            if xml_vat:
                issuer['vat_id'] = xml_vat
                issuer['vat_source'] = 'xml'
                stats['issuers_vat_from_xml'] += 1
                enriched_issuers.append(issuer)
                issuer_by_vat[issuer['vat_id']] = issuer
                continue
        
        # Phase 3: Generate synthetic ID
        synthetic_id = generate_synthetic_vat_id(issuer)
        issuer['vat_id'] = synthetic_id
        issuer['vat_source'] = 'synthetic'
        stats['issuers_vat_synthetic'] += 1
        enriched_issuers.append(issuer)
        issuer_by_vat[issuer['vat_id']] = issuer
    
    # Second pass: For tenders without issuer_vat_id, extract from XML
    for tender in enriched_tenders:
        if not tender.get('issuer_vat_id'):
            notice_id = tender.get('notice_id')
            if notice_id:
                # Try to extract issuer from XML
                xml_issuer = extract_issuer_from_xml(enricher, notice_id)
                if xml_issuer:
                    vat_id = xml_issuer['vat_id']
                    
                    # Check if this issuer already exists
                    if vat_id not in issuer_by_vat:
                        # New issuer from XML
                        enriched_issuers.append(xml_issuer)
                        issuer_by_vat[vat_id] = xml_issuer
                        
                        # Track stats
                        if xml_issuer['vat_source'] == 'xml':
                            stats['issuers_vat_from_xml'] += 1
                        else:  # synthetic
                            stats['issuers_vat_synthetic'] += 1
                    
                    # Link tender to issuer
                    tender['issuer_vat_id'] = vat_id
    
    return enriched_tenders, enriched_issuers, stats


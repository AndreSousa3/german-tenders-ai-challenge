# German Tenders System


```bash
# Install frontend dependencies (first time only)
cd frontend && npm install && cd ..

# Start ALL services at once (PostgreSQL, API, Frontend)
./start-all.sh
```

Then visit:
- **Frontend**: http://localhost:3000
- **API**: http://localhost:5001
- **Adminer**: http://localhost:8080

## Quick Start (CLI Only)

### Prerequisites
- Python 3.11+
- Docker and Docker Compose
- OpenAI API key
- Google Cloud Storage account (for document storage)
- Node.js 18+ and npm (for frontend)

### 1. Clone and Setup

```bash
cd AI-Challenge
```

### 2. Create Virtual Environment

```bash
# Create virtual environment
python3 -m venv venv

# Activate it
source venv/bin/activate  # On macOS/Linux
# or
venv\Scripts\activate  # On Windows
```

### 3. Install Dependencies

```bash
pip install -r backend/requirements.txt
```

### 4. Configure Environment

```bash
# Copy example environment file
cp .env.example .env

# Edit .env and add your credentials:
# - OPENAI_API_KEY
# - GCS_BUCKET_NAME
# - GCS_PROJECT_ID
# - GOOGLE_APPLICATION_CREDENTIALS path
```

### 5. Start PostgreSQL

```bash
docker-compose up -d
```

### 6. Initialize Database

```bash
python backend.cli setup-db
```

### 7. Test Connection

```bash
python -m backend.cli test-connection
```

## 📁 Project Structure

```
AI-Challenge/
├── backend/
│   ├── src/
│   │   ├── models/          # SQLAlchemy database models
│   │   ├── scrapers/        # API clients and web scrapers
│   │   ├── services/        # Business logic (AI, storage, matching)
│   │   ├── db/              # Database configuration
│   │   ├── cli/             # CLI command modules
│   │   └── utils/           # Helper functions
│   ├── tests/               # Test suite
│   ├── cli.py               # Main CLI entry point
│   └── requirements.txt     # Python dependencies
├── data/                    # CSV files and analysis outputs
├── docs/                    # Documentation
├── .env                     # Environment variables (not in git)
├── .env.example            # Example environment configuration
└── docker-compose.yml      # PostgreSQL container
```

## 🛠️ Development

### CLI Commands

#### Database Management

```bash
# Test database connection
python -m backend.cli test-connection
# Output: ✓ Database connection successful! PostgreSQL version: 16.10

# Initialize database (create all tables)
python -m backend.cli setup-db
# Output: ✓ Database tables created successfully!

# Reset database (drop and recreate all tables)
python -m backend.cli reset-db
# WARNING: This deletes ALL data. You will be asked to confirm.

# Show statistics
python -m backend.cli stats
# Output: 
# 📊 Database Statistics
# Total Tenders:  597
# Total Issuers:  410
```

#### Tender Extraction

```bash
# Fetch tenders from yesterday (default)
python -m backend.cli fetch-tenders

# Fetch tenders from specific date
python -m backend.cli fetch-tenders --date 2025-10-23

# What it does:
# 1. Downloads CSV data (19 normalized tables)
# 2. Downloads XML data (for enrichment)
# 3. Parses and joins CSV tables
# 4. Enriches with XML (submission deadline, documents, etc)
# 5. Stores tenders and issuers in database
# 6. Shows statistics (created, skipped, errors)
```

Example output:
```
Fetching tenders for 2025-10-23...

1/4 Downloading CSV data...
    Downloaded 731.2 KB
2/4 Downloading XML data...
    Downloaded 4208.4 KB
3/4 Parsing CSV and enriching with XML...
    Parsed 1187 tenders
    Parsed 410 issuers
4/4 Storing in database...

Results:
  Tenders created: 597
  Tenders skipped: 590 (already exist)
  Issuers created: 410
  Issuers found: 0 (already exist)

Database totals:
  Total tenders: 597
  Total issuers: 410
```

## Technical Decisions & Analysis

### Data Source Strategy: Hybrid CSV-First Approach

Date: October 24, 2025

The API provides data in two formats: CSV (19 normalized tables) and XML (1,187 nested files). I analyzed both to figure out which to use.

#### Publication Date Issue

First problem I hit: CSV and XML show completely different publication dates (100% mismatch across 50 samples).

After digging into it:
- CSV `publicationDate` = when the tender was published to the export system (what we actually need)
- XML `IssueDate` = when the tender was originally created internally

Decision: Use CSV publication date as primary. The XML date goes in `extra_data` if needed.

#### Issuer Name Inconsistencies

Found that 20% of tenders show different issuer names between formats. For example:
- CSV: "RheinEnergie AG"
- XML: "Stadtwerke Köln GmbH"

Turns out this is normal for German corporate structures - one is the subsidiary, the other is the parent company. CSV seems to show the actual contracting entity, so I'm using that as primary. If XML differs, I'll store it in `extra_data` for reference.

#### What's Only in XML

Some critical fields simply don't exist in CSV:
- `submission_deadline_date`
- `link_documents` (the URIs to document portals)
- `award_criteria` (the price/quality weight breakdown)
- Full issuer contact info (address, phone, email)
- Review body details

Can't avoid parsing XML for these. Going with a hybrid approach - use CSV where possible, parse XML only for what's missing.

#### What's Better in CSV

These fields are much cleaner in CSV:
- CPVs - separate `classification.csv` table vs scattered across XML nodes
- Base price - clean columns in `tender.csv` vs nested structures
- Lots info - dedicated `lot.csv` table
- Execution location - normalized `placeOfPerformance.csv`

#### Implementation Plan

Phase 1: Parse CSV (gets us ~75% of required fields)
Phase 2: Parse XML selectively (missing ~15% of fields)
Phase 3: AI generation (summaries, searchable text - ~10%)

Why did I choose this way:
- CSV parsing is 5-10x faster
- Normalized tables = cleaner data
- Less prone to XML namespace/structure errors


### Document Links & UI Scraping Investigation

Date: October 24, 2025
Dataset: 1,187 tenders from October 23

The challenge guidelines mention scraping the UI if fields aren't in the API. I wanted to check if this was needed for `link_documents`.

#### Method 1: Extract from XML

Checked the XML files first. Found that 889 tenders (75%) have document links in the `<cac:ExternalReference><cbc:URI>` elements. Not bad coverage for active procurement notices.

That left 298 tenders (25%) without any document links in the XML.

#### Method 2: Try UI Scraping

Wrote a script to test if these 298 tenders have documents on the UI that just aren't in the API. Tested a sample of 50 tenders (about 17% of the 298).

Built URLs like: `https://oeffentlichevergabe.de/ui/en/search/details?noticeId={id}`

Searched for patterns like "Procurement documents", "Unterlagen", "Vergabeunterlagen", and any download links.

Results:
- All 50 pages loaded fine
- 0 had a documents section
- 0 had any download links

#### Why No Documents?

Looked at what types these tenders were:
- 90% were `can-standard` (Contract Award Notices)
- 8% were `can-modif` (modifications)
- 2% were `pin-only`

Award notices are just announcements of who won the contract and for how much. They don't need procurement documents because the tender is already closed. Makes sense that documents would be removed.

#### Decision

Not implementing UI scraping. Zero success rate across 50 tests means it's not worth the effort. The 25% without links are mostly award notices, which wouldn't have documents anyway.

Final coverage: 75% of tenders have document links (the ones that should have them).

So in my implementation I just extracted the `link_documents` from XML only, no UI fallback.

---

### Document Storage Suppliers Analysis

Date: October 24, 2025
Dataset: 324,896 document links from 2025

The challenge requires analyzing document storage suppliers to implement downloads from the most common ones.

#### Why So Many Different Suppliers?

For what I could understand, Germany has a strong federal structure that affects public procurement:
- **16 federal states:** Each state runs its own procurement platform
- **Large municipalities:** Cities like Berlin, Munich, Hamburg have independent systems
- **State-owned enterprises:** Companies like Deutsche Bahn (railways) and Autobahn GmbH run their own portals
- **Regional consortia:** Groups of smaller municipalities share platforms

This fragmentation resulted in **261 different document suppliers** across 2025 data.

Examples from the data:
- `evergabe.nrw.de` - North Rhine-Westphalia state
- `vergabe.bayern.de` - Bavaria state
- `vergabe.hessen.de` - Hesse state
- `berlin.de` - City of Berlin
- `bieterportal.noncd.db.de` - Deutsche Bahn (national railway)
- `vergabe.autobahn.de` - Federal Autobahn administration

#### Coverage Analysis

```
Total documents analyzed: 324,896
Total suppliers found: 261

Top 5 suppliers: 38.5% coverage
Top 10 suppliers: 56.6% coverage
```

#### Supplier Selection

Tested the top 5 suppliers for:
1. Accessibility (SSL, redirects, etc.)
2. API availability
3. Document download capability

Results:
- **dtvp.de:** Top1 Supplier, no API, complex structure
- **evergabe.de:** 100% accessible, has API endpoints
- **evergabe-online.de:** Cookie redirect loops, not usable
- **vergabemarktplatz.de:** SSL errors, insecure certificate
- **deutsche-evergabe.de:** URLs return 404

#### Decision

Selected **dtvp.de** for implementation. The challenge only requires implementing one of the top 5 suppliers. My first thought process was to find a supplier that has an API so that, with a specific endpoint, I could download the documents of a specific tender since I had the link_documents and every ID I need. I tried with **evergabe.de:**, but they dont have endpoints for that. So I had to go with scrapping, so I choose the Top 1 supplier, dtvp.de, with 15.02% coverage of 2025 tenders.

#### Implementation Plan

For tenders with `link_documents` pointing to dtvp.de:
1. Scraping the supplier website
2. Download all documents (PDFs, Excel, etc.)
3. Create a ZIP archive: `{tender_id}_documents.zip`
4. Upload to Google Cloud Storage
5. Store GCS URL in `link_storage` field

This approach keeps storage simple with one link per tender while preserving all documents.

---

### Entity Resolution: Multi-Source Issuer Identification

Date: October 25, 2025  
Sample: 4 days (Oct 21-24, 2025), 4,409 tenders analyzed

One of the biggest challenges was linking tenders to issuers when the CSV data was incomplete. About 48% of tenders don't have a buyer organization in the CSV `organisation.csv` file.

#### The Problem

Initial approach was CSV-only, which gave us only 47-52% coverage depending on the day. Nearly half of all tenders couldn't be stored in the database because `issuer_id` is a required foreign key.

#### Solution: 3-Phase Entity Resolution

Implemented a cascading strategy to maximize issuer identification:

**Phase 1: CSV VAT ID (Priority 1)**
- Extract from `organisation.csv` where `organisationRole = 'buyer'`
- Use `organisationIdentifier` as VAT ID
- **Coverage: ~99% of issuers come from this phase**

**Phase 2: XML Enrichment (Priority 2)**
- For tenders with issuer in CSV but no VAT ID, search XML
- Extract from `<cac:PartyLegalEntity><cbc:CompanyID>`
- **Coverage: ~1% of issuers (small but important)**

**Phase 3: Synthetic ID (Priority 3)**
- For issuers without VAT from any source
- Generate deterministic hash: `SYNTH-{hash(name|city|country)}`
- Ensures same organization always gets same ID
- **Coverage: ~0.4% of issuers**

#### Results

Sample results from 4-day analysis (Oct 21-24, 2025):

```
Total tenders analyzed: 4,409
Average coverage: 52.1%
Maximum theoretical: 52.1%

Entity Resolution:
  - From CSV: 1,518 issuers (99.0%)
  - From XML: 16 issuers (1.0%)
  - Synthetic: 2 issuers (0.1%)

Orphan tenders (no issuer): 2,105 (47.9%)
```

#### Why 48% Can't Be Linked

Deep analysis of the 2,105 orphan tenders revealed:
- **100% have XML files** (so it's not a missing data issue)
- **0% of XMLs contain organization data** in `<efac:Organizations>` section
- **76-81% are `cn-standard`** (Contract Notices) - active tenders but CSV lacks buyer data
- **19-24% are `can-standard`** (Award Notices) - closed contracts, no buyer needed

These orphans represent either:
1. Incomplete data from the API (Contract Notices without buyer in CSV)
2. By-design missing data (Award Notices don't need buyer information)


#### Conclusion

The 48% gap is a fundamental API data limitation, not a code issue. All available data sources (CSV, XML) have been fully exploited.

---

## Organizations (Task 2)

### Implementation

The system populates the `organizations` table from a CSV file containing German companies that participate in public tenders. Each organization represents a business entity (supplier/contractor) that has won tenders.

**Key features:**
- **CSV parsing** with intelligent deduplication by VAT ID
- **Website discovery** via Google Custom Search API
- **AI-generated searchable text** for RAG semantic search
- **Normalized German VAT IDs** (handling various formats from CSV)

### Database Schema

```sql
CREATE TABLE organizations (
    id UUID PRIMARY KEY,
    vat_id VARCHAR(50) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    url_address VARCHAR(500),
    extra_data JSON,
    searchable_text TEXT,
    created_at TIMESTAMP DEFAULT NOW()
);
```

**Fields:**
- `id`: UUID primary key
- `vat_id`: German tax identifier (format: `DEXXXXXXXXX`)
- `name`: Company name
- `url_address`: Company website (optional, auto-discovered if missing)
- `extra_data`: JSON with German context:
  ```json
  {
    "city": "München",
    "postal_code": "80339",
    "country_subdivision": "DE212",
    "size": "large",
    "nationality": "DEU",
    "listed": false,
    "role": "winner"
  }
  ```
- `searchable_text`: AI-generated keywords for RAG (GPT-4o-mini)
- `created_at`: Timestamp

### Services

**OrganizationService** (`backend/src/services/organization_service.py`)
- Parse and deduplicate CSV organizations
- Populate database with intelligent conflict resolution
- Generate AI searchable text from company data
- Scrape company websites for additional context

**WebsiteFinder** (`backend/src/services/website_finder.py`)
- **Google Custom Search API** to find company websites
- Query: `"{company_name}" {city} Germany`
- Validate results (checks for company name in page content)
- Blacklists social media and directory sites
- 100 free searches/day, then $0.005/search

### CSV Processing

**Input:** `data/organizations.csv` (678 rows)

**Challenges solved:**
1. **Duplicate organizations** → Deduplicate by `vat_id`
2. **Invalid VAT IDs** → Normalize formats (`UStID.`, `USt-ID-Nr.`, etc.)
3. **Missing websites** (~70% of orgs) → Auto-discover via Google Custom Search API
4. **Incomplete data** → Keep entry with most fields filled

**VAT ID normalization:**
```python
# Input formats handled:
"UStID. DE 123456789"     → "DE123456789"
"USt.-ID-Nr.: DE123456789" → "DE123456789"  
"DE 123 456 789"          → "DE123456789"
"123456789"               → "DE123456789"
```

### Website Discovery Strategy

**Search & validation process:**
1. Build query: `"{company_name}" {city} Germany`
2. Call Google Custom Search API
3. Extract top 5 URLs from results
4. Validate each URL:
   - Must return HTTP 200
   - Must have `.de`, `.com`, or `.eu` domain
   - Company name must appear in page title or body
   - Blacklist social media, directories (LinkedIn, Bundesanzeiger, etc.)
5. Return first valid URL or `None`

### AI Searchable Text Generation

**Two strategies:**

**1. With website:**
```python
# Scrape homepage (max 2000 chars)
# GPT-4o-mini prompt:
"""
Generate searchable keywords for RAG from this German company:
Name: Schreinerei Umgeher GmbH
City: Babensham
Size: small
Website content: [scraped text]

Extract: Sector, products, services, location keywords, expertise
Output: Space-separated keywords (German + English where relevant)
"""

# Example output:
"Schreinerei carpenter joinery woodwork furniture custom wood Bavaria Babensham interior design craftsmanship"
```

**2. Without website:**
```python
# GPT-4o-mini prompt (infer from name/location):
"""
Generate searchable keywords from company name and location:
Name: Heinrich Wietholt GmbH
City: Velen

Infer sector from name, location keywords, potential services
"""

# Example output:
"Heinrich Wietholt Velen construction contractor building Germany NRW Nordrhein-Westfalen"
```

**Cost per organization:**
- With website: ~500 tokens → **$0.000075**
- Without website: ~200 tokens → **$0.000030**
- **Total for 400 orgs: ~$0.02** (within budget!)

### CLI Commands

**Populate organizations (basic):**
```bash
# Parse CSV, populate database (no website discovery, no AI)
python -m backend.cli populate-organizations
```

**Populate with website discovery:**
```bash
python -m backend.cli populate-organizations --find-websites
# Note: Slow (~2 sec per org) due to rate limiting
```

**Populate with AI searchable text:**
```bash
# Parse CSV + generate AI searchable text (costs ~$0.01-0.02)
python -m backend.cli populate-organizations --generate-searchable
# Prompts for confirmation before incurring costs
```

**Full population (all features):**
```bash
# Parse CSV + find websites + generate AI searchable text
python -m backend.cli populate-organizations --find-websites --generate-searchable
```

**Find websites for existing organizations:**
```bash
# Find websites for orgs already in DB that don't have URLs
python -m backend.cli find-websites --limit 50
```

**Generate AI searchable text:**
```bash
# Generate searchable text for orgs without it (costs ~$0.02)
python -m backend.cli generate-org-searchable --limit 50

# Force regenerate for all orgs (even if already have searchable_text)
python -m backend.cli generate-org-searchable --limit 10 --force
```

**Show statistics:**
```bash
# Display organization table statistics
python -m backend.cli show-organizations
```

### Example Output

**Populate organizations:**
```bash
$ python -m backend.cli populate-organizations --find-websites --generate-searchable

📊 Populating Organizations
============================================================
CSV: data/organizations.csv
Find websites: Yes
Generate searchable text: Yes

⚠️  AI generation enabled - this will incur OpenAI API costs
Estimated cost: ~$0.01-0.02 for all organizations
Continue? [y/N]: y

Processing  [####################################]  100%

✓ Organization population complete!
  Total organizations: 423
  Inserted: 423
  Skipped (already exist): 0
  Websites found: 87
  Websites not found: 205
  Searchable text generated: 423
  AI cost: $0.0184
```

**Generate searchable text:**
```bash
$ python -m backend.cli generate-org-searchable --limit 10

🤖 Generating AI Searchable Text for Organizations
============================================================
Max organizations: 10
Force regenerate: No

⚠️  This uses OpenAI GPT-4o-mini API
Estimated cost: $0.0005 (~$0.000075 with website, $0.000030 without)

Continue? [y/N]: y

Processing...

✓ Searchable text generation complete!
  Total processed: 10
  Successfully generated: 10
  Failed: 0
  With website: 7
  Without website: 3
  Total cost: $0.0006

💡 Average cost per organization: $0.000060
```

### Technical Details

**Deduplication logic:**
- Group by normalized `vat_id`
- If duplicate VAT IDs:
  - Prefer entry with `url_address`
  - If tie, prefer entry with most `extra_data` fields filled
  - This ensures best quality data per organization

**Performance:**
- CSV parsing: <1 second for 700 rows
- Database insertion: ~50 orgs/second
- Website discovery: ~2 seconds/org (DuckDuckGo rate limit)
- AI generation: ~1 second/org (OpenAI API)

**Error handling:**
- Invalid VAT IDs → Skip row, log warning
- Website not found → Store `NULL`, continue
- AI generation fails → Fallback to basic keywords from name/city

---

## Queries (Task 3)

### Implementation

The system generates realistic search queries that organizations would use to find relevant tenders. This demonstrates how the platform would be used in practice and prepares data for future RAG implementation.

**Key features:**
- **AI-generated queries** in German (GPT-4o-mini)
- **Website scraping** for company context
- **Sector inference** from company name
- **25 queries per organization** (5 unique queries × 5 dates)

### Database Schema

```sql
CREATE TABLE queries (
    id UUID PRIMARY KEY,
    organization_id UUID REFERENCES organizations(id),
    text_query TEXT NOT NULL,
    issuer_ids UUID[],
    min_base_price NUMERIC,
    max_base_price NUMERIC,
    min_publish_date DATE,
    max_publish_date DATE,
    locations TEXT[],
    cpvs TEXT[],
    keywords TEXT[],
    tender_ids UUID[],
    extra_data JSON,
    created_at TIMESTAMP
);
```

**Fields:**
- `organization_id`: Which company made the query
- `text_query`: Natural language search (German) - **main field**
- `issuer_ids`, `locations`, `cpvs`, `keywords`: Filter criteria (currently empty/null)
- `tender_ids`: Query results (empty - RAG not implemented)
- `created_at`: Query timestamp (5 hardcoded dates)

### How It Works

**1. Generate text queries with AI:**
```python
# Input
Company: "Heinrich Wietholt GmbH"
Sector: Bauwesen (inferred from name)
City: Velen
Website: "Wir sind spezialisiert auf Hochbau und Tiefbau..."

# GPT-4o-mini generates 5 German queries:
1. "Hochbau Projekte in Nordrhein-Westfalen"
2. "Tiefbau und Straßenbau Ausschreibungen Deutschland"
3. "Neubau öffentlicher Gebäude unter 1 Million EUR"
4. "Sanierung und Modernisierung Infrastruktur"
5. "Baudienstleistungen für Kommunen NRW"
```

**2. Populate database:**
```python
# Create 25 queries (5 queries × 5 dates)
dates = [2025-01-15, 2025-02-15, 2025-03-15, 2025-04-15, 2025-05-15]

for query in queries:
    for date in dates:
        Query(
            organization_id=org.id,
            text_query=query,
            created_at=date,
            tender_ids=[]  # Empty - no RAG implementation
        )
```

### Service

**QueryService** (`backend/src/services/query_service.py`)
- Scrapes organization website for context
- Infers business sector from company name
- Generates 5 German queries with GPT-4o-mini
- Creates 25 DB entries per organization
- Handles missing websites gracefully

**Sector inference:**
```python
"Elektro GmbH" → "Elektrotechnik"
"Bau AG" → "Bauwesen"
"IT Solutions" → "IT-Dienstleistungen"
"Architekten" → "Planung und Architektur"
```

### CLI Commands

**Generate queries:**
```bash
# Generate queries for 5 organizations
python -m backend.cli generate-queries --limit 5

# Generate for more orgs
python -m backend.cli generate-queries --limit 20
```

**Show statistics:**
```bash
# Display query statistics and samples
python -m backend.cli show-queries
```

### Example Output

```bash
$ python -m backend.cli generate-queries --limit 5

🔍 Generating Queries for Organizations (Task 3)
============================================================
Max organizations: 5

⚠️  This uses OpenAI GPT-4o-mini API
Each org generates: 5 queries × 5 dates = 25 queries
Estimated cost: $0.0010 (~$0.0002 per org)

Continue? [y/N]: y

Processing...

✓ Query generation complete!
  Organizations processed: 5
  Failed: 0
  Total queries created: 125
  Total cost: $0.0009

💡 Average queries per organization: 25
```

**Sample queries:**
```bash
$ python -m backend.cli show-queries

🔍 Queries Statistics (Task 3)
============================================================

Total queries: 125
Organizations with queries: 5
Average queries per organization: 25.0

📋 Sample Queries:
============================================================

1. Heinrich Wietholt GmbH
   Query: Hochbau Projekte in Nordrhein-Westfalen
   Date: 2025-01-15

2. Heinrich Wietholt GmbH
   Query: Tiefbau und Straßenbau Ausschreibungen Deutschland
   Date: 2025-02-15

3. Josef Biller GmbH
   Query: Holzbau und Zimmerei öffentliche Gebäude Bayern
   Date: 2025-01-15
```

## Document Storage (Task 4)

### Implementation

The system downloads tender documents from **dtvp.de** (Deutsches Vergabeportal) and stores them in Google Cloud Storage (GCS).

**Supported portal:**
- **dtvp.de**: 15.02% coverage (48,879 tenders)

**Why only dtvp.de?**

After thorough analysis of all German tender portals (see `docs/PORTAL_ANALYSIS_TASK4.md`), we found that:
- Most portals (evergabe-online.de, deutsche-evergabe.de, etc.) **require user authentication** to access documents
- This is a legal requirement for German public procurement (bidder tracking, audit trails)
- dtvp.de is the **only major portal** that allows public access to documents via session-based scraping
- Implementing authentication-based scrapers for other portals would require:
  - Valid user credentials (unavailable)
  - Complex Selenium automation (fragile, slow)
  - Potential Terms of Service violations

**Process:**
1. Visit tender's `link_documents` page to establish session
2. Find "Download all as ZIP" button via BeautifulSoup
3. Download ZIP file (validates integrity)
4. Upload ZIP to GCS with **signed URL**
5. Update `link_storage` field in database

### Services

**DtvpDocumentDownloader** (`backend/src/services/dtvp_downloader.py`)
- Scrapes document pages from dtvp.de portal
- Handles session management and URL resolution
- Downloads and validates ZIP files
- Coverage: 15% of all German tenders

**GCSService** (`backend/src/services/gcs_service.py`)
- Manages Google Cloud Storage operations
- Uploads ZIP files to private bucket
- Generates **signed URLs** for secure access

**DocumentServiceV2** (`backend/src/services/document_service_v2.py`)
- Orchestrates download and upload workflow
- Integrates DtvpDocumentDownloader with GCS
- Handles errors gracefully

### Usage

**View portal statistics:**
```bash
python -m backend.cli process-documents --stats
```

**Process tenders (download + upload to GCS):**
```bash
# Process 10 tenders from dtvp.de
python -m backend.cli process-documents --limit 10

# Process tenders from specific date
python -m backend.cli process-documents --date 2025-10-24 --limit 20

# Process all pending dtvp.de tenders
python -m backend.cli process-documents --limit 100
```


See `data/supplier_analysis_2025.csv` for full portal breakdown and `analyze_suppliers_2025.py` for analysis code.

---

## Complete CLI Command Reference

This section provides a comprehensive reference of all available CLI commands with usage examples and combinations.

### Database Management

```bash
# Test database connection
python -m backend.cli test-db

# Initialize database (create tables)
python -m backend.cli init-db

# Setup GCS bucket (check/create bucket)
python -m backend.cli setup-gcs

# View database statistics
python -m backend.cli show-stats
```

### Task 1: Tender Data Extraction

**Fetch tenders from API:**
```bash
# Download previous day's tenders
python -m backend.cli fetch-tenders

# Download tenders from specific date
python -m backend.cli fetch-tenders --date 2025-10-22

# Process only first 100 tenders
python -m backend.cli fetch-tenders --limit 100
```

**Generate AI summaries & searchable text:**
```bash
# Interactive mode (select date from menu)
python -m backend.cli generate-summaries

# Generate for specific date
python -m backend.cli generate-summaries --date 2025-10-23

# Generate for specific tender ID
python -m backend.cli generate-summaries --id <tender-uuid>

# Process all pending tenders (ignore budget)
python -m backend.cli generate-summaries --all

# Force specific quality level
python -m backend.cli generate-summaries --date 2025-10-23 --quality high

# Use batch mode (50% cheaper, up to 24h delay)
python -m backend.cli generate-summaries --date 2025-10-23 --mode batch

# Use normal mode (immediate results)
python -m backend.cli generate-summaries --date 2025-10-23 --mode normal
```

**Batch API management:**
```bash
# Check status of latest batch job
python -m backend.cli check-batch --latest

# Check status of specific batch job
python -m backend.cli check-batch <batch-id>

# List recent batch jobs
python -m backend.cli list-batches

# Apply completed batch results to database
python -m backend.cli apply-batch <batch-id>
```


### Task 2: Issuer & Organization Data

**Populate organizations from CSV:**
```bash
# Basic: parse CSV and populate database
python -m backend.cli populate-organizations

# With website discovery (Google Custom Search API)
python -m backend.cli populate-organizations --find-websites

# With website discovery + AI searchable text
python -m backend.cli populate-organizations --find-websites --generate-searchable
```

**Find missing websites:**
```bash
# Find websites for organizations without URL (limit 10)
python -m backend.cli find-websites

# Find websites for more organizations
python -m backend.cli find-websites --limit 50
```

**Generate searchable text for organizations:**
```bash
# Generate for 50 organizations
python -m backend.cli generate-org-searchable

# Generate for specific organization ID
python -m backend.cli generate-org-searchable --id <org-uuid>

# Generate for more organizations
python -m backend.cli generate-org-searchable --limit 100

# Regenerate even if exists
python -m backend.cli generate-org-searchable --force
```

**Generate searchable text for issuers:**
```bash
# Generate for 50 issuers
python -m backend.cli generate-issuer-searchable

# Generate for specific issuer ID
python -m backend.cli generate-issuer-searchable --id <issuer-uuid>

# Generate for more issuers
python -m backend.cli generate-issuer-searchable --limit 100

# Regenerate even if exists
python -m backend.cli generate-issuer-searchable --force
```

### Task 3: Query Generation

**Generate synthetic queries:**
```bash
# Generate queries for 5 organizations
python -m backend.cli generate-queries --limit 5

# Generate for more organizations
python -m backend.cli generate-queries --limit 20
```

**View queries:**
```bash
# Show query statistics and samples
python -m backend.cli show-queries
```

### Task 4: Document Storage

**Download and store documents:**
```bash
# Process all dtvp.de tenders (max 10)
python -m backend.cli process-documents

# Process more tenders
python -m backend.cli process-documents --limit 50

# Process tenders from specific date
python -m backend.cli process-documents --date 2025-10-23

# Show portal statistics (which portals are supported)
python -m backend.cli process-documents --stats
```

### Common Workflows

**1. Initial setup (first time):**
```bash
# 1. Start database
docker-compose up -d

# 3. Setup GCS bucket
python -m backend.cli setup-gcs

# 4. Verify connection
python -m backend.cli test-db
```

**2. Daily tender extraction & processing:**
```bash
# Download previous day's tenders
python -m backend.cli fetch-tenders

# Generate AI content (interactive)
python -m backend.cli generate-summaries

# Download documents (dtvp.de only)
python -m backend.cli process-documents --limit 20
```

**3. Backfill historical data:**
```bash
# Download tenders from date range
python -m backend.cli fetch-tenders --from-date 2025-10-01 --to-date 2025-10-23

# Generate summaries for all (batch mode for cost)
python -m backend.cli generate-summaries --all --mode batch

# Check batch status
python -m backend.cli check-batch --latest

# Apply batch results when done
python -m backend.cli apply-batch <batch-id>
```

**4. Organization onboarding:**
```bash
# Populate organizations with website discovery
python -m backend.cli populate-organizations --find-websites

# Generate searchable text for all
python -m backend.cli generate-org-searchable --limit 100

# Generate synthetic queries
python -m backend.cli generate-queries --limit 20
```

**5. Re-generate AI content for specific items:**
```bash
# Regenerate for specific tender
python -m backend.cli generate-summaries --id <tender-uuid> --mode normal

# Regenerate for specific organization
python -m backend.cli generate-org-searchable --id <org-uuid> --force

# Regenerate for specific issuer
python -m backend.cli generate-issuer-searchable --id <issuer-uuid> --force
```

**6. Monitor and view data:**
```bash
# Overall statistics
python -m backend.cli show-stats

# Organization details
python -m backend.cli show-organizations

# Query details
python -m backend.cli show-queries
```

### Database UI (Adminer)

Access visual database interface at `http://localhost:8080`:
- **System:** PostgreSQL
- **Server:** postgres
- **Username:** tenders_user
- **Password:** tenders_password
- **Database:** tenders_db

---

German Public Tender System - André Sousa - 27/10/2025


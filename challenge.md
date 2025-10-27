## AI Challenge \| German tenders

### Objective

Develop a system that extracts each public tender in Germany and then
matches tenders with businesses.

------------------------------------------------------------------------

### 1. Tender Data

**UI Source:** https://offentlichetvergabede.bl/en/advancedSearch\
**API Source:**
https://offentlichetvergabede.bl/en/documentation/swagger-ui/openapi/index.html#/opendata/getExportAsForms\
**Another useful source:**
https://data.open-contracting.org/en/publication/136

**Task 1:**\
Implement a cron job to run every day and extract all tenders from the
previous day and populate a DB table with the following fields:

-   id (UUID)\
-   contract_number (tender identifier used in the platform)\
-   base_price (tender value)\
-   contract_type (e.g. Construction, Concession, Services, Licensing,
    etc.)\
-   eu_funds (boolean if it qualifies for any EU funds)\
-   execution_location (e.g. Berlin, Munich)\
-   link_tender (link directing to the tender details in the platform
    UI)\
-   link_documents (supplier link where documents are stored --
    e.g. PDFs, Excels)\
-   link_storage (link to the documents stored in a non-relational
    database -- point 4)\
-   publish_date (date when the tender was published)\
-   submission_deadline_date (date until when proposals can be
    submitted)\
-   summary (AI generated summary, text of less than 240 characters)\
-   title (title of the contract)\
-   award_criteria (JSON {"Price": x%, "Quality": y%}, including other
    fields relevant in the German context)\
-   cpvs (Classification code that stands for Common Procurement
    Vocabulary)\
-   execution_deadline_days (Time to execute the tender after awarded,
    in days)\
-   issuer_id (UUID for the issuer table, the issuer is the public
    entity that created the tender)\
-   renews (boolean to identify if it's a renewable contract or a
    one-off)\
-   max_lots (proposal can be split into multiple lots, tenders can have
    a max number of authorized lots to prevent artificial splitting;
    it's defined as max_lots)\
-   max_lots_per_contestant (when tenders are split into lots, defines
    how many lots can be awarded to the same contestant)\
-   extra_data (JSON with additional fields relevant in the German
    context)\
-   searchable_text (AI-generated text summary of the tender to then do
    RAG)\
-   created_at (date when the row was inserted in the DB)

------------------------------------------------------------------------

**Task 2:**\
Populate a second DB table for issuers with the following information:

-   id (UUID)\
-   name (name of the public entity that is the Point of Contact for the
    tender)\
-   vat_id (tax identifier starting with DE)\
-   address (postal address)\
-   postal_code (location code)\
-   nut_iii (region code, EU standard)\
-   city\
-   district\
-   municipality\
-   url_address (website of the issuer)\
-   phone (phone number of the issuer)\
-   email_address (email of the issuer)\
-   review_body_phone (may differ from issuer phone)\
-   review_body_email (may differ from issuer email)\
-   extra_data (JSON with additional fields relevant in the German
    context)\
-   searchable_text (AI-generated text summary of the tender to then do
    RAG)\
-   created_at (date when the row was inserted in the DB)

**Guidelines:**\
Some required fields may not be available via API. In that case, scrape
the UI for critical fields such as `link_documents`. If a field is not
available in the UI or any other source, describe in documentation what
your approach was to find it.

------------------------------------------------------------------------

### 2. Organizations

**Source:** Sample organizations in CSV (`organizations.csv`)

**Task:**\
Populate a DB table with:\
- id (UUID)\
- vat_id (tax identifier starting with DE)\
- name (company name)\
- url_address (company website -- create a function to find websites
when missing)\
- extra_data (JSON with relevant German-specific fields)\
- searchable_text (AI-generated text summary for RAG)\
- created_at (date of insertion)

------------------------------------------------------------------------

### 3. Queries

**Task 1:**\
Create a DB table with:\
- organization_id (UUID of the organization that queried)\
- issuer_ids (list of UUIDs to include in query, empty = all issuers)\
- min_base_price / max_base_price (range for tender values)\
- min_publish_date / max_publish_date (date range for publish date)\
- locations (list of `nut_iii` regions, empty = all)\
- cpvs (list of CPVs, empty = all)\
- keywords (list of words to search in searchable_text, empty = none)\
- tender_ids (list of tenders that are output of query)\
- extra_data (JSON with additional fields)\
- text_query (user input text for RAG search)\
- created_at (insertion date)

**Task 2:**\
For each organization, create a function that reads its website and
generates 5 possible text_queries that it would likely do. Then populate
the queries table with 25 total queries per organization (5 per 5
different hard-coded `created_at` dates).

------------------------------------------------------------------------

### 4. Store documents in a non-relational database

**Task 1:**\
The `link_document` points to one of many storage suppliers. Analyze
which are the most common in 2025.

**Task 2:**\
Choose one of the top 5 suppliers and create a function that, given a
`link_document`, uses the supplier API or scrapes the website to
download the documents.

**Task 3:**\
Set up a simple non-relational database (e.g., GCS, S3, or similar) to
store the data and populate `link_storage`.

**Guidelines:**\
Store in your codebase the code used to analyze suppliers and output a
CSV with the number of link_documents per supplier.

------------------------------------------------------------------------

### 5. Interact with the demo

**Task 1:**\
Document well the code and how to execute it using a simple CLI.

**Task 2 (optional):**\
Create a frontend UI to interact with the demo.

------------------------------------------------------------------------

### Restrictions

-   Max cost to generate `searchable_text`: **\$0.02**\
-   Max cost of RAG: **\$0.01**

------------------------------------------------------------------------

### NOTES

-   Keep your GitHub repo public or share with **pedroramos256**.\
-   Create a `.env.template` file with all API keys needed (don't share
    real keys).\
-   Don't mention SpotGov in your repo.\
-   Prioritize tasks by their order.\
-   Finish all tasks (except optional UI) before doing the following:
    -   Finding `extra_data` fields.\
    -   Writing approach to find missing fields.\
    -   Creating function to find valid websites for organizations.\
    -   Creating function to read organization websites and generate
        text_queries (you can first use general queries not specific to
        an organization).

#!/usr/bin/env python3
"""
Analyze document suppliers across 2025 data
Task 1: Analyze most common suppliers in 2025

This script:
1. Fetches tenders from January to October 2025
2. Extracts all link_documents
3. Analyzes supplier domains
4. Generates CSV with ranking
"""

import requests
import csv
from datetime import datetime, timedelta
from collections import Counter
from urllib.parse import urlparse
import time

print("=" * 80)
print("SUPPLIER ANALYSIS - 2025 DATA")
print("=" * 80)

# Date range: January 1 to October 31, 2025
start_date = datetime(2025, 1, 1)
end_date = datetime(2025, 10, 31)

# API endpoint
API_URL = "https://oeffentlichevergabe.de/api/notice-exports"
XML_HEADERS = {'Accept': 'application/vnd.bekanntmachungsservice.eforms.zip+zip'}

# Storage
all_links = []
dates_processed = []
dates_failed = []

print(f"\nAnalyzing tenders from {start_date.date()} to {end_date.date()}")
print(f"Total days to analyze: {(end_date - start_date).days + 1}")
print("\nThis will take a while... grabbing coffee is recommended.\n")

# Iterate through each day
current_date = start_date
day_count = 0
total_days = (end_date - start_date).days + 1

while current_date <= end_date:
    day_count += 1
    date_str = current_date.strftime('%Y-%m-%d')
    
    # Progress indicator
    progress = (day_count / total_days) * 100
    print(f"[{day_count}/{total_days}] {date_str} ({progress:.1f}%) ", end='', flush=True)
    
    try:
        # Fetch XML data for this day
        response = requests.get(
            API_URL,
            params={'pubDay': date_str},
            headers=XML_HEADERS,
            timeout=60
        )
        
        if response.status_code == 200:
            # Parse XML and extract links
            import zipfile
            import io
            import xml.etree.ElementTree as ET
            
            zip_file = zipfile.ZipFile(io.BytesIO(response.content))
            xml_files = [f for f in zip_file.namelist() if f.endswith('.xml')]
            
            day_links = 0
            for xml_filename in xml_files:
                try:
                    xml_content = zip_file.read(xml_filename)
                    root = ET.fromstring(xml_content)
                    
                    # Look for ExternalReference URIs (namespace-agnostic)
                    for elem in root.iter():
                        if elem.tag.endswith('URI') and elem.text:
                            # Filter out non-document URLs
                            url = elem.text.strip()
                            if any(indicator in url.lower() for indicator in ['unterlagen', 'document', 'tender', 'vergabe', 'evergabe', 'dtvp', 'subreport']):
                                all_links.append(url)
                                day_links += 1
                except:
                    continue
            
            dates_processed.append(date_str)
            print(f"✓ {len(xml_files)} tenders, {day_links} links")
        else:
            dates_failed.append(date_str)
            print(f"✗ HTTP {response.status_code}")
        
        # Be nice to the API
        time.sleep(0.2)
        
    except Exception as e:
        dates_failed.append(date_str)
        print(f"✗ Error: {e}")
    
    current_date += timedelta(days=1)

print("\n" + "=" * 80)
print("DATA COLLECTION COMPLETE")
print("=" * 80)
print(f"Days processed: {len(dates_processed)}")
print(f"Days failed: {len(dates_failed)}")
print(f"Total document links found: {len(all_links)}")

# Analyze suppliers
print("\n" + "=" * 80)
print("ANALYZING SUPPLIERS")
print("=" * 80)

supplier_counts = Counter()

for url in all_links:
    try:
        parsed = urlparse(url)
        domain = parsed.netloc.lower()
        
        # Normalize domain (remove www.)
        if domain.startswith('www.'):
            domain = domain[4:]
        
        if domain:
            supplier_counts[domain] += 1
    except:
        continue

print(f"\nUnique suppliers found: {len(supplier_counts)}")

# Show top 10
print("\nTop 10 Suppliers:")
for i, (supplier, count) in enumerate(supplier_counts.most_common(10), 1):
    percentage = (count / len(all_links)) * 100
    print(f"  {i:2d}. {supplier:40s}: {count:5d} links ({percentage:5.2f}%)")

# Save to CSV
csv_filename = 'data/supplier_analysis_2025.csv'
print(f"\nSaving results to {csv_filename}...")

import os
os.makedirs('data', exist_ok=True)

with open(csv_filename, 'w', newline='', encoding='utf-8') as f:
    writer = csv.writer(f)
    writer.writerow(['Rank', 'Supplier Domain', 'Document Count', 'Percentage', 'Sample URL'])
    
    for i, (supplier, count) in enumerate(supplier_counts.most_common(), 1):
        percentage = (count / len(all_links)) * 100
        # Get a sample URL for this supplier
        sample_url = next((url for url in all_links if supplier in url.lower()), '')
        writer.writerow([i, supplier, count, f"{percentage:.2f}%", sample_url])

print(f"✓ Saved to {csv_filename}")

# Show top 5 for manual analysis
print("\n" + "=" * 80)
print("TOP 5 SUPPLIERS FOR MANUAL ANALYSIS")
print("=" * 80)

print("\nThese are the top 5 suppliers. Check each one manually to see if they have an API:\n")

for i, (supplier, count) in enumerate(supplier_counts.most_common(5), 1):
    percentage = (count / len(all_links)) * 100
    sample_url = next((url for url in all_links if supplier in url.lower()), '')
    
    print(f"{i}. {supplier}")
    print(f"   Links: {count:,} ({percentage:.2f}%)")
    print(f"   Sample URL: {sample_url}")
    print(f"   Check for API: https://{supplier}/api (or look for developer docs)")
    print()

print("=" * 80)
print("ANALYSIS COMPLETE")
print("=" * 80)
print(f"\nRecommendation: Choose one from top 5 that:")
print("  1. Has a documented API (easiest)")
print("  2. Has simple URL structure (easy to scrape)")
print("  3. Doesn't require authentication")


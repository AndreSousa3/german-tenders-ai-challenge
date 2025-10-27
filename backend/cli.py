"""CLI for German Tenders System"""

import click
import logging
import warnings
from datetime import datetime
from backend.src.db import init_db, drop_all_tables, SessionLocal
from backend.src.services.tender_service import TenderService

# Suppress urllib3 SSL warnings
warnings.filterwarnings('ignore', message='urllib3 v2 only supports OpenSSL')

# Setup logging
logging.basicConfig(
    level=logging.WARNING,  # Only show warnings and errors by default
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Set specific loggers to INFO when needed
def set_verbose_logging():
    """Enable verbose logging for specific modules."""
    logging.getLogger('backend.src.services').setLevel(logging.WARNING)
    logging.getLogger('backend.src.services.document_downloader').setLevel(logging.WARNING)


@click.group()
def cli():
    """German Tenders System CLI - Extract, analyze, and match public tenders."""
    pass


@cli.command()
def setup_db():
    """Initialize the database - create all tables."""
    click.echo("Setting up database...")
    init_db()
    click.echo("✓ Database setup complete!")


@cli.command()
@click.confirmation_option(prompt="Are you sure you want to drop all tables?")
def reset_db():
    """Drop all database tables and recreate them."""
    click.echo("Dropping all tables...")
    drop_all_tables()
    click.echo("Recreating tables...")
    init_db()
    click.echo("✓ Database reset complete!")


@cli.command()
def test_connection():
    """Test database connection."""
    try:
        from sqlalchemy import text
        from backend.src.db import engine
        with engine.connect() as conn:
            click.echo("✓ Database connection successful!")
            result = conn.execute(text("SELECT version();"))
            version = result.fetchone()[0]
            click.echo(f"PostgreSQL version: {version}")
    except Exception as e:
        click.echo(f"✗ Database connection failed: {e}", err=True)
        raise click.Abort()


@cli.command()
@click.option('--date', help='Date to fetch (YYYY-MM-DD). Defaults to yesterday.')
def fetch_tenders(date):
    """Fetch tenders from the API (hybrid CSV+XML) and store in database."""
    try:
        import requests
        from backend.src.scrapers.csv_parser import parse_csv_tenders
        from backend.src.scrapers.xml_enricher import enrich_from_xml
        
        # Parse date
        if date:
            target_date = datetime.strptime(date, '%Y-%m-%d').strftime('%Y-%m-%d')
        else:
            from datetime import timedelta
            target_date = (datetime.now().date() - timedelta(days=1)).strftime('%Y-%m-%d')
        
        click.echo(f"Fetching tenders for {target_date}...")
        click.echo()
        
        # Step 1: Download CSV
        click.echo("1/4 Downloading CSV data...")
        csv_url = "https://oeffentlichevergabe.de/api/notice-exports"
        csv_headers = {'Accept': 'application/vnd.bekanntmachungsservice.csv.zip+zip'}
        csv_response = requests.get(csv_url, params={'pubDay': target_date}, headers=csv_headers, timeout=120)
        
        if csv_response.status_code != 200:
            click.echo(f"Error downloading CSV: {csv_response.status_code}", err=True)
            raise click.Abort()
        
        click.echo(f"    Downloaded {len(csv_response.content) / 1024:.1f} KB")
        
        # Step 2: Download XML
        click.echo("2/4 Downloading XML data...")
        xml_headers = {'Accept': 'application/vnd.bekanntmachungsservice.eforms.zip+zip'}
        xml_response = requests.get(csv_url, params={'pubDay': target_date}, headers=xml_headers, timeout=120)
        
        if xml_response.status_code != 200:
            click.echo(f"Error downloading XML: {xml_response.status_code}", err=True)
            raise click.Abort()
        
        click.echo(f"    Downloaded {len(xml_response.content) / 1024:.1f} KB")
        
        # Step 3: Parse and enrich
        click.echo("3/4 Parsing CSV and enriching with XML...")
        tenders, issuers = parse_csv_tenders(csv_response.content)
        enriched_tenders, enriched_issuers, enrich_stats = enrich_from_xml(tenders, issuers, xml_response.content)
        click.echo(f"    Parsed {len(enriched_tenders)} unique tenders from CSV")
        click.echo(f"    Enriched {enrich_stats['tenders_enriched_from_xml']} tenders with XML data")
        click.echo(f"    Found {len(enriched_issuers)} unique issuers")
        click.echo()
        click.echo("    Entity Resolution (Issuer VAT IDs):")
        click.echo(f"      • From CSV: {enrich_stats['issuers_vat_from_csv']} ({enrich_stats['issuers_vat_from_csv']/len(enriched_issuers)*100:.1f}%)")
        click.echo(f"      • From XML: {enrich_stats['issuers_vat_from_xml']} ({enrich_stats['issuers_vat_from_xml']/len(enriched_issuers)*100:.1f}%)")
        click.echo(f"      • Synthetic: {enrich_stats['issuers_vat_synthetic']} ({enrich_stats['issuers_vat_synthetic']/len(enriched_issuers)*100:.1f}%)")
        
        # Step 4: Store in database
        click.echo("4/4 Storing in database...")
        db = SessionLocal()
        service = TenderService(db)
        
        # Convert target_date string to date object
        from datetime import datetime as dt
        fetch_date_obj = dt.strptime(target_date, '%Y-%m-%d').date()
        
        stats = service.process_hybrid_batch(enriched_tenders, enriched_issuers, fetch_date=fetch_date_obj)
        
        db.close()
        
        # Show results
        click.echo()
        click.echo("Database operations:")
        click.echo(f"  ✓ New tenders inserted: {stats['tenders_created']}")
        if stats['tenders_skipped'] > 0:
            click.echo(f"  ⊘ Tenders skipped: {stats['tenders_skipped']} (already in database)")
        if stats.get('tenders_no_issuer', 0) > 0:
            click.echo(f"  ⊘ Tenders without issuer: {stats['tenders_no_issuer']} (data issue)")
        click.echo(f"  ✓ New issuers created: {stats['issuers_created']}")
        if stats['issuers_found'] > 0:
            click.echo(f"  ⊘ Issuers reused: {stats['issuers_found']} (already in database)")
        if stats['errors'] > 0:
            click.echo(f"  ✗ Errors: {stats['errors']}")
        
        # Show final stats
        db = SessionLocal()
        final_stats = service.get_tender_stats()
        db.close()
        
        click.echo()
        click.echo("Database totals:")
        click.echo(f"  Total tenders: {final_stats.get('total_tenders', 0)}")
        click.echo(f"  Total issuers: {final_stats.get('total_issuers', 0)}")
        
    except Exception as e:
        click.echo(f"Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()


@cli.command()
def stats():
    """Show database statistics."""
    try:
        db = SessionLocal()
        service = TenderService(db)
        stats = service.get_tender_stats()
        db.close()
        
        click.echo("📊 Database Statistics")
        click.echo("=" * 40)
        click.echo(f"Total Tenders:  {stats.get('total_tenders', 0):,}")
        click.echo(f"Total Issuers:  {stats.get('total_issuers', 0):,}")
        click.echo("=" * 40)
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        raise click.Abort()


@cli.command()
@click.option('--date', help='Specific date (YYYY-MM-DD) - date when tenders were downloaded to DB')
@click.option('--id', 'tender_id', help='Process specific tender by ID (UUID)')
@click.option('--mode', type=click.Choice(['normal', 'batch']), help='API mode (default: interactive)')
@click.option('--all', 'process_all', is_flag=True, help='Process all dates (ignore budget)')
@click.option('--quality', type=click.Choice(['high', 'medium', 'basic']), help='Force quality level')
@click.option('--yes', is_flag=True, help='Skip confirmation prompts', default=False)
def generate_summaries(date, tender_id, mode, process_all, quality, yes):
    """Generate AI summaries and searchable text for tenders.
    
    Note: Dates refer to when tenders were DOWNLOADED (created_at), 
    not their original publication date."""
    from backend.src.services.ai_service import AIService
    from backend.src.services.batch_service import BatchService
    from backend.src.models import Tender, Issuer, BatchJob
    from sqlalchemy import and_
    from datetime import datetime as dt
    import sys
    
    db = SessionLocal()
    
    try:
        # Get tenders without searchable_text
        if tender_id:
            # Process specific tender by ID
            tender = db.query(Tender).join(Issuer).filter(Tender.id == tender_id).first()
            if not tender:
                click.echo(f"✗ Tender {tender_id} not found")
                raise click.Abort()
            tenders = [tender]
            
        elif date:
            # Specific date (when downloaded/fetched)
            target_date = dt.strptime(date, '%Y-%m-%d').date()
            tenders = db.query(Tender).join(Issuer).filter(
                and_(
                    Tender.searchable_text.is_(None),
                    Tender.fetch_date == target_date
                )
            ).all()
        elif process_all:
            # All tenders
            tenders = db.query(Tender).join(Issuer).filter(
                Tender.searchable_text.is_(None)
            ).all()
        else:
            # Interactive mode
            show_interactive_menu(db, mode)
            return
        
        if not tenders:
            click.echo("No tenders to process.")
            return
        
        click.echo(f"Found {len(tenders)} tenders without AI content.")
        click.echo()
        
        # Determine quality level
        if not quality:
            # Auto-calculate optimal quality
            api_mode = mode or 'batch'
            quality_level, input_tok, output_tok = AIService.calculate_optimal_quality(
                len(tenders),
                mode=api_mode
            )
        else:
            quality_level = quality
            input_tok, output_tok = AIService.QUALITY_LEVELS.get(quality, (120, 60))
        
        # Estimate cost
        estimated_cost = AIService.estimate_cost(len(tenders), quality_level, mode or 'batch')
        
        click.echo(f"Quality: {quality_level.upper()}")
        click.echo(f"Tokens: {input_tok} input / {output_tok} output")
        click.echo(f"Estimated cost: ${estimated_cost:.6f}")
        click.echo(f"Budget: $0.0200")
        
        if estimated_cost > 0.02:
            click.echo(f"⚠️  Over budget by ${estimated_cost - 0.02:.6f}")
        else:
            click.echo(f"✅ Within budget ({estimated_cost/0.02*100:.1f}% used)")
        
        if not yes and not click.confirm('\nProceed?'):
            return
        
        # Choose mode if not specified
        if not mode:
            click.echo("\n🔧 Mode:")
            click.echo("  1. Normal API (immediate)")
            click.echo("  2. Batch API (24h, 50% cheaper)")
            choice = click.prompt("Select [1-2]", type=int, default=2)
            mode = 'normal' if choice == 1 else 'batch'
        
        click.echo()
        
        if mode == 'batch':
            process_batch_mode(db, tenders, quality_level)
        else:
            process_normal_mode(db, tenders, quality_level)
            
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()
    finally:
        db.close()


@cli.command()
@click.argument('batch_id', required=False)
@click.option('--latest', is_flag=True, help='Check the most recent batch')
def check_batch(batch_id, latest):
    """Check status of a batch job and apply results if complete."""
    from backend.src.services.batch_service import BatchService
    from backend.src.models import BatchJob, Tender
    from datetime import datetime as dt
    
    db = SessionLocal()
    batch_service = BatchService()
    
    try:
        # If --latest, get most recent batch
        if latest:
            batch_job = db.query(BatchJob).order_by(BatchJob.created_at.desc()).first()
            if not batch_job:
                click.echo("No batch jobs found in database.")
                return
            batch_id = batch_job.batch_id
            click.echo(f"Checking latest batch: {batch_id}\n")
        elif not batch_id:
            click.echo("Error: Either provide a batch_id or use --latest flag")
            return
        
        # Get batch job from DB
        batch_job = db.query(BatchJob).filter(BatchJob.batch_id == batch_id).first()
        
        if not batch_job:
            click.echo(f"Batch job {batch_id} not found in database.")
            click.echo("Checking OpenAI API...")
        
        # Check status with OpenAI
        status_info = batch_service.check_batch_status(batch_id)
        
        if status_info.get('status') == 'error':
            click.echo(f"✗ Error: {status_info.get('error')}")
            return
        
        # Display status
        click.echo(f"\nBatch ID: {batch_id}")
        click.echo(f"Status: {status_info['status']}")
        click.echo(f"Created: {status_info.get('created_at')}")
        
        if status_info.get('completed_at'):
            click.echo(f"Completed: {status_info['completed_at']}")
            duration = status_info['completed_at'] - status_info['created_at']
            click.echo(f"Duration: {duration}")
        
        counts = status_info.get('request_counts', {})
        click.echo(f"\nRequests:")
        click.echo(f"  Total: {counts.get('total', 0)}")
        click.echo(f"  Completed: {counts.get('completed', 0)}")
        click.echo(f"  Failed: {counts.get('failed', 0)}")
        
        # Update batch job in DB with latest status from OpenAI
        if batch_job:
            batch_job.status = status_info['status']
            if status_info.get('completed_at'):
                batch_job.completed_at = status_info['completed_at']
            if status_info.get('output_file_id'):
                batch_job.output_file_id = status_info['output_file_id']
            if 'request_counts' in status_info:
                batch_job.tender_count = counts.get('total', 0)
            db.commit()
            click.echo(f"\n✓ Updated database with latest status: {status_info['status']}")
        
        # If completed, offer to apply results
        if status_info['status'] == 'completed':
            output_file_id = status_info.get('output_file_id')
            
            if not output_file_id:
                click.echo("✗ No output file available")
                return
            
            # Check if already applied
            if batch_job and batch_job.applied_at:
                click.echo(f"\n✓ Results already applied on {batch_job.applied_at}")
                return
            
            # Don't auto-apply in check-batch. Use separate apply-batch command
            click.echo("\nUse 'apply-batch' command to apply results to database.")
                
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()
    finally:
        db.close()


@cli.command()
@click.argument('batch_id', required=False)
@click.option('--latest', is_flag=True, help='Apply the most recent batch')
@click.option('--yes', is_flag=True, help='Skip confirmation prompt', default=False)
def apply_batch(batch_id, latest, yes):
    """Apply results from a completed batch job to database."""
    from backend.src.services.batch_service import BatchService
    from backend.src.models import BatchJob
    
    db = SessionLocal()
    batch_service = BatchService()
    
    try:
        # If --latest, get most recent batch
        if latest:
            batch_job = db.query(BatchJob).order_by(BatchJob.created_at.desc()).first()
            if not batch_job:
                click.echo("No batch jobs found in database.")
                return
            batch_id = batch_job.batch_id
            click.echo(f"Applying latest batch: {batch_id}\n")
        elif not batch_id:
            click.echo("Error: Either provide a batch_id or use --latest flag")
            return
        
        # Get batch job from DB
        batch_job = db.query(BatchJob).filter(BatchJob.batch_id == batch_id).first()
        
        if not batch_job:
            click.echo(f"Batch job {batch_id} not found in database.")
            return
        
        # Check if already applied
        if batch_job.applied_at:
            click.echo(f"✓ Results already applied on {batch_job.applied_at}")
            return
        
        # Check if completed
        if batch_job.status != 'completed':
            click.echo(f"✗ Batch job is not completed (status: {batch_job.status})")
            click.echo("Use 'check-batch' first to verify completion")
            return
        
        # Get output file ID
        if not batch_job.output_file_id:
            click.echo("✗ No output file available")
            return
        
        # Confirm if not --yes
        if not yes:
            if not click.confirm(f'\nApply results for batch {batch_id} to database?'):
                click.echo("Cancelled.")
                return
        
        # Apply results
        apply_batch_results(db, batch_service, batch_id, batch_job.output_file_id)
                
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()
    finally:
        db.close()


@cli.command()
@click.option('--limit', default=10, help='Number of batches to show')
@click.option('--full', is_flag=True, help='Show full batch IDs')
def list_batches(limit, full):
    """List recent batch jobs."""
    from backend.src.services.batch_service import BatchService
    from backend.src.models import BatchJob
    
    db = SessionLocal()
    batch_service = BatchService()
    
    try:
        # Get batches from DB
        db_batches = db.query(BatchJob).order_by(BatchJob.created_at.desc()).limit(limit).all()
        
        if not db_batches:
            click.echo("No batch jobs found.")
            return
        
        click.echo("\n📦 Recent Batch Jobs (from database):")
        click.echo("=" * 100)
        
        for i, batch in enumerate(db_batches, 1):
            status_icon = {
                'validating': '⏳',
                'in_progress': '🔄', 
                'completed': '✅',
                'failed': '❌'
            }.get(batch.status, '•')
            
            click.echo(f"\n{i}. {status_icon} Batch: {batch.batch_id}")
            click.echo(f"   Date: {batch.date} | Tenders: {batch.tender_count} | Quality: {batch.quality.upper()}")
            click.echo(f"   Status: {batch.status} | Cost: ${batch.estimated_cost:.6f}")
            if batch.applied_at:
                click.echo(f"   ✓ Applied: {batch.applied_at}")
            
            if full:
                click.echo(f"   Check: python -m backend.cli check-batch {batch.batch_id}")
        
        click.echo("\n" + "=" * 100)
        click.echo("\nTo check a batch: python -m backend.cli check-batch <batch_id>")
        click.echo("To check latest:  python -m backend.cli check-batch --latest")
        click.echo()
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        raise click.Abort()
    finally:
        db.close()


def show_interactive_menu(db, default_mode=None):
    """Show interactive menu for date selection."""
    from backend.src.models import Tender, Issuer
    from backend.src.services.ai_service import AIService
    from sqlalchemy import func, and_, cast, Date
    
    # Get dates with tenders needing processing (grouped by fetch_date)
    dates_query = db.query(
        Tender.fetch_date,
        func.count(Tender.id).label('count')
    ).filter(
        and_(
            Tender.searchable_text.is_(None),
            Tender.fetch_date.is_not(None)
        )
    ).group_by(Tender.fetch_date).order_by(Tender.fetch_date.desc()).limit(20)
    
    dates = dates_query.all()
    
    if not dates:
        click.echo("No tenders need processing.")
        return
    
    # Calculate costs for batch API
    click.echo("\n📅 Available dates (costs for Batch API):")
    click.echo("Dates shown are when tenders were DOWNLOADED to DB, not their publish date")
    click.echo()
    
    options = []
    for i, (download_date, count) in enumerate(dates, 1):
        quality, _, _ = AIService.calculate_optimal_quality(count, mode='batch')
        cost = AIService.estimate_cost(count, quality, mode='batch')
        status = '✓' if cost <= 0.02 else '⚠️'
        
        click.echo(f"  {i}. {download_date} ({count} tenders) → ${cost:.4f} @ {quality.upper()} {status}")
        options.append((download_date, count, quality, cost))
    
    # All option
    total_count = sum(count for _, count in dates)
    total_quality, _, _ = AIService.calculate_optimal_quality(total_count, mode='batch')
    total_cost = AIService.estimate_cost(total_count, total_quality, mode='batch')
    total_status = '✓' if total_cost <= 0.02 else '⚠️'
    
    click.echo(f"  {len(dates)+1}. All dates ({total_count} tenders) → ${total_cost:.4f} @ {total_quality.upper()} {total_status}")
    options.append((None, total_count, total_quality, total_cost))
    
    click.echo()
    click.echo("  ✓ = Within $0.02 budget")
    click.echo("  ⚠️  = Exceeds budget")
    click.echo()
    
    # Get selection
    choice = click.prompt(f"Select [1-{len(options)}]", type=int)
    
    if choice < 1 or choice > len(options):
        click.echo("Invalid selection")
        return
    
    selected_date, count, quality, cost = options[choice - 1]
    
    # Get tenders
    if selected_date:
        tenders = db.query(Tender).join(Issuer).filter(
            and_(
                Tender.searchable_text.is_(None),
                Tender.fetch_date == selected_date
            )
        ).all()
    else:
        tenders = db.query(Tender).join(Issuer).filter(
            Tender.searchable_text.is_(None)
        ).all()
    
    # Select mode
    click.echo("\n🔧 Mode:")
    click.echo("  1. Normal API (immediate)")
    click.echo("  2. Batch API (24h, 50% cheaper) [default]")
    mode_choice = click.prompt("Select [1-2]", type=int, default=2)
    mode = 'normal' if mode_choice == 1 else 'batch'
    
    # Recalculate if normal mode
    if mode == 'normal':
        quality, _, _ = AIService.calculate_optimal_quality(len(tenders), mode='normal')
        cost = AIService.estimate_cost(len(tenders), quality, mode='normal')
        click.echo(f"\n⚠️  Recalculated for Normal API:")
        click.echo(f"Quality: {quality.upper()}")
        click.echo(f"Cost: ${cost:.6f}")
    
    # Confirm
    click.echo()
    click.echo(f"Processing {len(tenders)} tenders with {quality.upper()} quality")
    click.echo(f"Estimated cost: ${cost:.6f}")
    
    if not click.confirm('Proceed?'):
        return
    
    # Process
    if mode == 'batch':
        process_batch_mode(db, tenders, quality)
    else:
        process_normal_mode(db, tenders, quality)


def process_normal_mode(db, tenders, quality):
    """Process tenders with normal API (immediate)."""
    from backend.src.services.ai_service import AIService
    from backend.src.models import Tender
    
    ai_service = AIService()
    
    total_input_tokens = 0
    total_output_tokens = 0
    processed = 0
    
    click.echo(f"\nProcessing {len(tenders)} tenders...")
    click.echo()
    
    with click.progressbar(tenders, label='Generating', show_pos=True) as bar:
        for tender in bar:
            try:
                # Prepare tender data
                tender_data = prepare_tender_data(tender)
                
                # Generate content
                summary, searchable_text, input_tok, output_tok = ai_service.generate_content(
                    tender_data,
                    quality=quality
                )
                
                # Update tender
                tender.summary = summary
                tender.searchable_text = searchable_text
                
                # Track tokens
                total_input_tokens += input_tok
                total_output_tokens += output_tok
                processed += 1
                
                # Commit every 10 tenders
                if processed % 10 == 0:
                    db.commit()
                    
            except Exception as e:
                logger.error(f"Error processing tender {tender.id}: {e}")
                continue
    
    # Final commit
    db.commit()
    
    # Calculate cost
    total_cost = (total_input_tokens * AIService.PRICE_INPUT + total_output_tokens * AIService.PRICE_OUTPUT) / 1_000_000
    
    click.echo()
    click.echo(f"✓ Processed {processed}/{len(tenders)} tenders")
    click.echo(f"Total tokens: {total_input_tokens + total_output_tokens:,} ({total_input_tokens:,} input / {total_output_tokens:,} output)")
    click.echo(f"💰 Total cost: ${total_cost:.6f}")
    click.echo(f"📊 Avg cost per tender: ${total_cost/processed:.8f}")
    click.echo(f"Budget usage: {total_cost/0.02*100:.1f}%")


def process_batch_mode(db, tenders, quality):
    """Process tenders with Batch API (24h delay)."""
    from backend.src.services.ai_service import AIService
    from backend.src.services.batch_service import BatchService
    from backend.src.models import BatchJob
    from datetime import datetime as dt
    
    ai_service = AIService()
    batch_service = BatchService()
    
    click.echo(f"\nPreparing batch for {len(tenders)} tenders...")
    
    # Prepare tender data
    tenders_data = [prepare_tender_data(t) for t in tenders]
    
    # Prepare batch requests
    requests = ai_service.prepare_batch_requests(tenders_data, quality=quality)
    
    click.echo(f"Prepared {len(requests)} requests (2 per tender)")
    click.echo("Submitting to OpenAI Batch API...")
    
    # Submit batch
    batch_id, input_file_id = batch_service.submit_batch(
        requests,
        description=f"Summaries for {len(tenders)} tenders - {quality} quality"
    )
    
    # Save batch job to DB
    estimated_cost = AIService.estimate_cost(len(tenders), quality, mode='batch')
    
    batch_job = BatchJob(
        batch_id=batch_id,
        status='validating',
        date=tenders[0].fetch_date if len(set(t.fetch_date for t in tenders)) == 1 else None,
        tender_count=len(tenders),
        quality=quality,
        mode='batch',
        estimated_cost=estimated_cost,
        input_file_id=input_file_id
    )
    
    db.add(batch_job)
    db.commit()
    
    click.echo()
    click.echo(f"✓ Batch submitted successfully!")
    click.echo(f"Batch ID: {batch_id}")
    click.echo(f"Status: validating")
    click.echo(f"Expected completion: ~12-24 hours")
    click.echo()
    click.echo(f"Check status with: python -m backend.cli check-batch {batch_id}")


def apply_batch_results(db, batch_service, batch_id, output_file_id):
    """Apply batch results to database."""
    from backend.src.models import Tender, BatchJob
    from datetime import datetime as dt
    
    click.echo("\nDownloading results...")
    
    # Download results
    results = batch_service.download_batch_results(output_file_id)
    
    if not results:
        click.echo("✗ No results found")
        return
    
    # Parse results
    tender_results = batch_service.parse_batch_results(results)
    
    click.echo(f"Parsed {len(tender_results)} tender results")
    click.echo("Updating database...")
    
    # Update tenders
    updated = 0
    for tender_id, content in tender_results.items():
        tender = db.query(Tender).filter(Tender.id == tender_id).first()
        
        if tender:
            tender.summary = content.get('summary')
            tender.searchable_text = content.get('searchable_text')
            updated += 1
    
    # Update batch job
    batch_job = db.query(BatchJob).filter(BatchJob.batch_id == batch_id).first()
    if batch_job:
        batch_job.status = 'completed'
        batch_job.applied_at = dt.utcnow()
    
    db.commit()
    
    click.echo(f"✓ Updated {updated} tenders")


def prepare_tender_data(tender):
    """Prepare tender data for AI generation."""
    # Get CPV descriptions (simplified for now)
    cpv_descriptions = tender.cpvs if tender.cpvs else []
    
    return {
        'id': str(tender.id),
        'title': tender.title,
        'contract_type': tender.contract_type,
        'execution_location': tender.execution_location,
        'base_price': tender.base_price,
        'issuer_name': tender.issuer.name if tender.issuer else 'Unknown',
        'submission_deadline_date': tender.submission_deadline_date,
        'description': tender.extra_data.get('description', '') if tender.extra_data else '',
        'cpvs': cpv_descriptions,
        'cpv_descriptions': cpv_descriptions
    }


@cli.command()
@click.option('--date', help='Process tenders from specific date (YYYY-MM-DD)')
@click.option('--id', 'tender_id', help='Process a specific tender by ID (UUID)')
@click.option('--limit', default=10, help='Maximum number of tenders to process (if no date/id)')
@click.option('--stats', is_flag=True, help='Show portal statistics and exit')
@click.option('--yes', is_flag=True, help='Skip confirmation prompts', default=False)
def process_documents(date, tender_id, limit, stats, yes):
    """Download tender documents from dtvp.de and upload to GCS."""
    from backend.src.services.document_service_v2 import DocumentServiceV2
    from backend.src.models import Tender
    from sqlalchemy import and_, func
    from datetime import datetime as dt
    
    db = SessionLocal()
    
    # Only support dtvp.de (15% coverage)
    SUPPORTED_PORTAL = 'dtvp.de'
    
    try:
        # Show statistics if requested
        if stats:
            click.echo("\n📊 Portal Statistics (tenders without link_storage)")
            click.echo("=" * 70)
            
            portals = db.query(
                func.substring(Tender.link_documents, 'https?://([^/]+)').label('portal'),
                func.count(Tender.id).label('count')
            ).filter(
                Tender.link_documents.isnot(None),
                Tender.link_storage.is_(None)
            ).group_by('portal').order_by(func.count(Tender.id).desc()).all()
            
            supported_count = 0
            unsupported_count = 0
            
            click.echo("\n✅ SUPPORTED PORTAL:")
            for portal, count in portals:
                if portal and SUPPORTED_PORTAL in portal:
                    click.echo(f"   {portal}: {count} tenders (15% coverage)")
                    supported_count += count
            
            click.echo("\n❌ UNSUPPORTED PORTALS (top 10):")
            unsupported_shown = 0
            for portal, count in portals:
                if portal and SUPPORTED_PORTAL not in portal:
                    if unsupported_shown < 10:
                        click.echo(f"   {portal}: {count} tenders")
                        unsupported_shown += 1
                    unsupported_count += count
            
            if unsupported_shown < len([p for p, _ in portals if p and SUPPORTED_PORTAL not in p]):
                remaining = len([p for p, _ in portals if p and SUPPORTED_PORTAL not in p]) - unsupported_shown
                click.echo(f"   ... and {remaining} more portals")
            
            click.echo("\n" + "=" * 70)
            total = supported_count + unsupported_count
            if total > 0:
                click.echo(f"✅ Supported:     {supported_count:4d} tenders ({supported_count/total*100:.1f}%)")
                click.echo(f"❌ Not supported: {unsupported_count:4d} tenders ({unsupported_count/total*100:.1f}%)")
                click.echo(f"📊 Total:         {total:4d} tenders")
            else:
                click.echo(f"✅ Supported:     {supported_count:4d} tenders")
                click.echo(f"❌ Not supported: {unsupported_count:4d} tenders")
                click.echo(f"📊 Total:         {total:4d} tenders")
            click.echo()
            return
        
        # Get tenders from dtvp.de only
        query = db.query(Tender).filter(
            and_(
                Tender.link_documents.isnot(None),
                Tender.link_storage.is_(None),
                Tender.link_documents.like(f'%{SUPPORTED_PORTAL}%')
            )
        ).order_by(Tender.created_at)
        
        if tender_id:
            # First, check if the tender exists at all
            check_tender = db.query(Tender).filter(Tender.id == tender_id).first()
            if not check_tender:
                click.echo(f"❌ Error: Tender with ID {tender_id} not found.")
                db.close()
                return
            # Now, apply the full query to see if it's eligible for processing
            tenders = query.filter(Tender.id == tender_id).all()
            if not tenders:
                click.echo(f"ℹ️ Tender {tender_id} is not eligible for processing. It might be because:")
                if not check_tender.link_documents:
                    click.echo("  - It has no document link (`link_documents` is NULL).")
                if check_tender.link_storage:
                    click.echo("  - It has already been processed (`link_storage` is not NULL).")
                if SUPPORTED_PORTAL not in (check_tender.link_documents or ""):
                    click.echo(f"  - Its document link is not from the supported portal ('{SUPPORTED_PORTAL}').")
                db.close()
                return

        elif date:
            target_date = dt.strptime(date, '%Y-%m-%d').date()
            query = query.filter(Tender.fetch_date == target_date)
            tenders = query.all()  # Process ALL tenders from specific date
        else:
            tenders = query.limit(limit).all()  # Limit only when no date/id specified
        
        if not tenders:
            click.echo("No tenders found to process.")
            click.echo("\nRun with --stats to see portal statistics")
            return
        
        click.echo(f"\n📄 Processing {len(tenders)} tenders from dtvp.de")
        click.echo()
        
        # Check GCS setup
        doc_service = DocumentServiceV2()
        stats_data = doc_service.get_stats()
        
        if not stats_data['gcs_ready']:
            click.echo("✗ GCS not properly configured")
            click.echo("Set GOOGLE_APPLICATION_CREDENTIALS and GCS_BUCKET_NAME in .env")
            return
        
        processed_count = 0
        failed_count = 0
        
        # Suppress logging during processing for cleaner output
        logging.getLogger('backend.src.services').setLevel(logging.ERROR)
        logging.getLogger('urllib3').setLevel(logging.ERROR)
        
        with click.progressbar(tenders, label='Processing', show_pos=True, item_show_func=lambda x: '') as bar:
            for tender in bar:
                try:
                    signed_url = doc_service.process_tender_documents(
                        tender_id=str(tender.id),
                        link_documents=tender.link_documents
                    )
                    
                    if signed_url:
                        tender.link_storage = signed_url
                        db.commit()
                        processed_count += 1
                    else:
                        failed_count += 1
                except Exception as e:
                    logger.error(f"Error processing tender {tender.id}: {e}")
                    failed_count += 1
                    db.rollback()
        
        # Restore logging
        logging.getLogger('backend.src.services').setLevel(logging.WARNING)
        logging.getLogger('urllib3').setLevel(logging.WARNING)
        
        click.echo()
        click.echo(f"✓ Processed: {processed_count}/{len(tenders)}")
        click.echo(f"✓ Successfully uploaded: {processed_count}")
        if failed_count:
            click.echo(f"❌ Failed: {failed_count}")
        click.echo()
        click.echo("💡 Tip: Run with --stats to see all portal statistics")
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()
    finally:
        db.close()


@cli.command()
def setup_gcs():
    """Setup and verify GCS configuration."""
    from backend.src.services.gcs_service import GCSService
    import os
    
    click.echo("\n🔧 Google Cloud Storage Setup")
    click.echo("=" * 60)
    
    # Check environment variables
    creds_path = os.getenv('GOOGLE_APPLICATION_CREDENTIALS')
    bucket_name = os.getenv('GCS_BUCKET_NAME', 'german-tenders-documents')
    
    click.echo(f"\nCredentials: {creds_path or '❌ Not set'}")
    click.echo(f"Bucket name: {bucket_name}")
    
    if not creds_path:
        click.echo("\n⚠️  GOOGLE_APPLICATION_CREDENTIALS not set")
        click.echo("\nSteps to configure:")
        click.echo("1. Create a GCP project")
        click.echo("2. Enable Cloud Storage API")
        click.echo("3. Create a service account")
        click.echo("4. Download JSON key")
        click.echo("5. Add to .env: GOOGLE_APPLICATION_CREDENTIALS=/path/to/key.json")
        click.echo("6. Add to .env: GCS_BUCKET_NAME=your-bucket-name")
        return
    
    if not os.path.exists(creds_path):
        click.echo(f"\n✗ Credentials file not found: {creds_path}")
        return
    
    # Test GCS connection
    try:
        gcs = GCSService()
        success = gcs.ensure_bucket_exists()
        
        if success:
            click.echo("\n✅ GCS configured successfully!")
            click.echo(f"Bucket: {gcs.bucket_name}")
            click.echo(f"Region: {gcs.bucket.location if gcs.bucket else 'N/A'}")
        else:
            click.echo("\n✗ Failed to setup GCS bucket")
            
    except Exception as e:
        click.echo(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()


@cli.command()
@click.option('--csv-path', default='data/organizations.csv', help='Path to organizations.csv')
@click.option('--find-websites', is_flag=True, help='Find websites for organizations without URL')
@click.option('--generate-searchable', is_flag=True, help='Generate AI searchable_text field')
@click.option('--yes', is_flag=True, help='Skip confirmation prompts', default=False)
def populate_organizations(csv_path, find_websites, generate_searchable, yes):
    """Populate organizations table from CSV."""
    from backend.src.services.organization_service import OrganizationService
    import os
    
    db = SessionLocal()
    
    try:
        # Check if CSV exists
        if not os.path.exists(csv_path):
            click.echo(f"✗ CSV file not found: {csv_path}", err=True)
            raise click.Abort()
        
        click.echo(f"\n📊 Populating Organizations")
        click.echo("=" * 60)
        click.echo(f"CSV: {csv_path}")
        click.echo(f"Find websites: {'Yes' if find_websites else 'No'}")
        click.echo(f"Generate searchable text: {'Yes' if generate_searchable else 'No'}")
        click.echo()
        
        if generate_searchable:
            click.echo("⚠️  AI generation enabled - this will incur OpenAI API costs")
            click.echo("Estimated cost: ~$0.01-0.02 for all organizations")
            if not yes and not click.confirm("Continue?"):
                raise click.Abort()
            click.echo()
        
        service = OrganizationService(db)
        
        with click.progressbar(length=100, label='Processing') as bar:
            stats = service.populate_organizations(
                csv_path,
                find_websites=find_websites,
                generate_searchable=generate_searchable
            )
            bar.update(100)
        
        click.echo()
        click.echo("✓ Organization population complete!")
        click.echo(f"  Total organizations: {stats['total']}")
        click.echo(f"  Inserted: {stats['inserted']}")
        click.echo(f"  Skipped (already exist): {stats['skipped']}")
        
        if find_websites:
            click.echo(f"  Websites found: {stats['websites_found']}")
            click.echo(f"  Websites not found: {stats['websites_failed']}")
        
        if generate_searchable:
            click.echo(f"  Searchable text generated: {stats['searchable_generated']}")
            click.echo(f"  AI cost: ${stats['ai_cost']:.4f}")
        
        click.echo()
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()
    finally:
        db.close()


@cli.command()
@click.option('--limit', default=50, help='Maximum number of organizations to process')
@click.option('--id', 'org_id', help='Process a specific organization by ID (UUID)')
@click.option('--yes', is_flag=True, help='Skip confirmation prompts', default=False)
def find_websites(limit, org_id, yes):
    """Find websites for organizations that don't have one (Google Custom Search API)."""
    from backend.src.services.organization_service import OrganizationService
    import os
    
    db = SessionLocal()
    
    try:
        click.echo(f"\n🔍 Finding Websites for Organizations")
        click.echo("=" * 60)
        click.echo(f"Max organizations: {limit}")
        click.echo()
        
        # Check if Google API is configured
        if not os.getenv('GOOGLE_CUSTOM_SEARCH_API_KEY') or not os.getenv('GOOGLE_CSE_ID'):
            click.echo("✗ Google Custom Search API not configured", err=True)
            click.echo("\nAdd to .env:")
            click.echo("  GOOGLE_CUSTOM_SEARCH_API_KEY=your_api_key")
            click.echo("  GOOGLE_CSE_ID=your_cse_id")
            raise click.Abort()
        
        click.echo("⚠️  This uses Google Custom Search API")
        free_quota = max(0, 100 - limit) if limit <= 100 else 0
        paid_searches = max(0, limit - 100)
        cost = paid_searches * 0.005
        click.echo(f"Cost: ${cost:.2f} (100 free/day, then $0.005/search)")
        click.echo(f"Estimated time: ~{limit * 0.5:.0f} seconds")
        click.echo()
        
        if not yes and not click.confirm("Continue?"):
            raise click.Abort()
        
        service = OrganizationService(db)
        
        # Suppress logging for cleaner output
        logging.getLogger('backend.src.services').setLevel(logging.ERROR)
        logging.getLogger('urllib3').setLevel(logging.ERROR)
        
        click.echo()
        stats = service.find_and_update_websites(limit=limit, org_id=org_id)
        
        # Restore logging
        logging.getLogger('backend.src.services').setLevel(logging.WARNING)
        logging.getLogger('urllib3').setLevel(logging.WARNING)
        
        click.echo()
        click.echo("✓ Website discovery complete!")
        click.echo(f"  Total processed: {stats.get('total_processed', 0)}")
        click.echo(f"  Found: {stats.get('found', 0)}")
        click.echo(f"  Failed: {stats.get('failed', 0)}")
        click.echo()
        
        # Show found websites
        if stats.get('found_websites'):
            click.echo("\n📋 Found Websites:")
            click.echo("=" * 80)
            for i, (name, url) in enumerate(stats['found_websites'], 1):
                # Truncate long names
                display_name = name[:60] + "..." if len(name) > 60 else name
                click.echo(f"  {i:2d}. {display_name}")
                click.echo(f"      → {url}")
        
        click.echo()
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()
    finally:
        db.close()


@cli.command()
def show_organizations():
    """Show organizations table statistics."""
    from backend.src.models.organization import Organization
    from sqlalchemy import func
    
    db = SessionLocal()
    
    try:
        click.echo("\n📊 Organizations Statistics")
        click.echo("=" * 60)
        
        total = db.query(Organization).count()
        with_url = db.query(Organization).filter(Organization.url_address.isnot(None)).count()
        without_url = total - with_url
        with_searchable = db.query(Organization).filter(Organization.searchable_text.isnot(None)).count()
        
        click.echo(f"\nTotal organizations: {total}")
        click.echo(f"  With website: {with_url} ({with_url/total*100:.1f}%)" if total > 0 else "  With website: 0")
        click.echo(f"  Without website: {without_url} ({without_url/total*100:.1f}%)" if total > 0 else "  Without website: 0")
        click.echo(f"  With searchable_text: {with_searchable} ({with_searchable/total*100:.1f}%)" if total > 0 else "  With searchable_text: 0")
        
        # Show sample organizations
        if total > 0:
            click.echo("\nSample organizations:")
            sample = db.query(Organization).limit(5).all()
            for org in sample:
                click.echo(f"  • {org.name}")
                click.echo(f"    VAT: {org.vat_id}")
                click.echo(f"    URL: {org.url_address or 'N/A'}")
                click.echo(f"    City: {org.extra_data.get('city', 'N/A')}")
                click.echo()
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        raise click.Abort()
    finally:
        db.close()


@cli.command()
@click.option('--limit', default=5, help='Number of organizations to generate queries for')
@click.option('--yes', is_flag=True, help='Skip confirmation prompts', default=False)
def generate_queries(limit, yes):
    """Generate 5 queries for N organizations that don't have any yet."""
    from backend.src.services.query_service import QueryService
    
    db = SessionLocal()
    
    try:
        click.echo(f"\n🔍 Generating Queries for Organizations (Task 3)")
        click.echo("=" * 60)
        click.echo(f"Max organizations: {limit}")
        click.echo()
        
        # Estimate cost
        cost_per_org = 0.0002  # ~$0.0002 per org (website scrape + GPT query gen)
        estimated_cost = limit * cost_per_org
        
        click.echo("⚠️  This uses OpenAI GPT-4o-mini API")
        click.echo(f"Each org generates: 5 queries × 5 dates = 25 queries")
        click.echo(f"Estimated cost: ${estimated_cost:.4f} (~${cost_per_org:.4f} per org)")
        click.echo()
        
        if not yes and not click.confirm("Continue?"):
            raise click.Abort()
        
        service = QueryService(db)
        
        # Suppress logging for cleaner output
        logging.getLogger('backend.src.services').setLevel(logging.ERROR)
        logging.getLogger('urllib3').setLevel(logging.ERROR)
        
        click.echo()
        click.echo("Processing...")
        stats = service.generate_queries_for_organizations(limit=limit)
        
        # Restore logging
        logging.getLogger('backend.src.services').setLevel(logging.WARNING)
        logging.getLogger('urllib3').setLevel(logging.WARNING)
        
        click.echo()
        click.echo("✓ Query generation complete!")
        click.echo(f"  Organizations processed: {stats['processed']}")
        click.echo(f"  Failed: {stats['failed']}")
        click.echo(f"  Total queries created: {stats['total_queries']}")
        click.echo(f"  Total cost: ${stats['total_cost']:.4f}")
        click.echo()
        
        if stats['total_queries'] > 0:
            avg_queries = stats['total_queries'] / stats['processed'] if stats['processed'] > 0 else 0
            click.echo(f"💡 Average queries per organization: {avg_queries:.0f}")
            click.echo()
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()
    finally:
        db.close()


@cli.command()
@click.option('--id', 'issuer_id', help='Process specific issuer by ID (UUID)')
@click.option('--limit', default=50, help='Maximum number of issuers to process')
@click.option('--force', is_flag=True, help='Regenerate even if searchable_text exists')
@click.option('--yes', is_flag=True, help='Skip confirmation prompts', default=False)
def generate_issuer_searchable(issuer_id, limit, force, yes):
    """Generate AI searchable text for issuers (GPT-4o-mini)."""
    from backend.src.services.issuer_service import IssuerService
    
    db = SessionLocal()
    
    try:
        click.echo(f"\n🤖 Generating AI Searchable Text for Issuers")
        click.echo("=" * 60)
        
        if issuer_id:
            click.echo(f"Processing issuer ID: {issuer_id}")
        else:
            click.echo(f"Max issuers: {limit}")
            click.echo(f"Force regenerate: {'Yes' if force else 'No'}")
        
        click.echo()
        
        # Estimate cost (issuers are simpler than orgs, no website scraping)
        cost_per_issuer = 0.000040  # ~$0.00004 per issuer
        if issuer_id:
            estimated_cost = cost_per_issuer
        else:
            estimated_cost = limit * cost_per_issuer
        
        click.echo("⚠️  This uses OpenAI GPT-4o-mini API")
        if issuer_id:
            click.echo(f"Estimated cost: ~${estimated_cost:.6f}")
        else:
            click.echo(f"Estimated cost: ${estimated_cost:.4f}")
        click.echo()
        
        if not yes and not click.confirm("Continue?"):
            raise click.Abort()
        
        service = IssuerService(db)
        
        # Suppress logging for cleaner output
        logging.getLogger('backend.src.services').setLevel(logging.ERROR)
        logging.getLogger('urllib3').setLevel(logging.ERROR)
        
        click.echo()
        click.echo("Processing...")
        stats = service.generate_searchable_text(issuer_id=issuer_id, limit=limit, force=force)
        
        # Restore logging
        logging.getLogger('backend.src.services').setLevel(logging.WARNING)
        logging.getLogger('urllib3').setLevel(logging.WARNING)
        
        click.echo()
        click.echo("✓ Issuer searchable text generation complete!")
        click.echo(f"  Processed: {stats['generated']}")
        click.echo(f"  Failed: {stats['failed']}")
        click.echo(f"  Total cost: ${stats['total_cost']:.4f}")
        click.echo()
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()
    finally:
        db.close()


@cli.command()
def show_queries():
    """Show queries table statistics and samples."""
    from backend.src.models.query import Query
    from backend.src.models.organization import Organization
    from sqlalchemy import func
    
    db = SessionLocal()
    
    try:
        click.echo("\n🔍 Queries Statistics (Task 3)")
        click.echo("=" * 60)
        
        total = db.query(Query).count()
        orgs_with_queries = db.query(func.count(func.distinct(Query.organization_id))).scalar()
        
        click.echo(f"\nTotal queries: {total}")
        click.echo(f"Organizations with queries: {orgs_with_queries}")
        
        if total > 0:
            avg_per_org = total / orgs_with_queries if orgs_with_queries > 0 else 0
            click.echo(f"Average queries per organization: {avg_per_org:.1f}")
            
            # Show sample queries
            click.echo("\n📋 Sample Queries:")
            click.echo("=" * 60)
            samples = db.query(Query).join(Organization).limit(10).all()
            
            for i, query in enumerate(samples, 1):
                org = db.query(Organization).filter_by(id=query.organization_id).first()
                click.echo(f"\n{i}. {org.name if org else 'Unknown'}")
                click.echo(f"   Query: {query.text_query}")
                click.echo(f"   Date: {query.created_at.date()}")
        
        click.echo()
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        raise click.Abort()
    finally:
        db.close()


@cli.command()
@click.option('--id', 'org_id', help='Process specific organization by ID (UUID)')
@click.option('--limit', default=50, help='Maximum number of organizations to process')
@click.option('--force', is_flag=True, help='Regenerate even if searchable_text exists')
@click.option('--yes', is_flag=True, help='Skip confirmation prompts', default=False)
def generate_org_searchable(org_id, limit, force, yes):
    """Generate AI searchable text for organizations (GPT-4o-mini)."""
    from backend.src.services.organization_service import OrganizationService
    
    db = SessionLocal()
    
    try:
        click.echo(f"\n🤖 Generating AI Searchable Text for Organizations")
        click.echo("=" * 60)
        
        if org_id:
            click.echo(f"Processing organization ID: {org_id}")
        else:
            click.echo(f"Max organizations: {limit}")
            click.echo(f"Force regenerate: {'Yes' if force else 'No'}")
        
        click.echo()
        
        # Estimate cost
        if org_id:
            estimated_cost = 0.000075  # Single org with website
        else:
            cost_with_website = 0.000075
            cost_without_website = 0.000030
            estimated_cost = limit * ((cost_with_website + cost_without_website) / 2)
        
        click.echo("⚠️  This uses OpenAI GPT-4o-mini API")
        if org_id:
            click.echo(f"Estimated cost: ~${estimated_cost:.6f}")
        else:
            click.echo(f"Estimated cost: ${estimated_cost:.4f}")
        click.echo()
        
        if not yes and not click.confirm("Continue?"):
            raise click.Abort()
        
        service = OrganizationService(db)
        
        # Suppress logging for cleaner output
        logging.getLogger('backend.src.services').setLevel(logging.ERROR)
        logging.getLogger('urllib3').setLevel(logging.ERROR)
        
        click.echo()
        click.echo("Processing...")
        stats = service.generate_searchable_text(org_id=org_id, limit=limit, force=force)
        
        # Restore logging
        logging.getLogger('backend.src.services').setLevel(logging.WARNING)
        logging.getLogger('urllib3').setLevel(logging.WARNING)
        
        click.echo()
        click.echo("✓ Searchable text generation complete!")
        click.echo(f"  Total processed: {stats['total']}")
        click.echo(f"  Successfully generated: {stats['generated']}")
        click.echo(f"  Failed: {stats['failed']}")
        click.echo(f"  With website: {stats['with_website']}")
        click.echo(f"  Without website: {stats['without_website']}")
        click.echo(f"  Total cost: ${stats['total_cost']:.4f}")
        click.echo()
        
        if stats['total_cost'] > 0:
            avg_cost = stats['total_cost'] / stats['generated'] if stats['generated'] > 0 else 0
            click.echo(f"💡 Average cost per organization: ${avg_cost:.6f}")
            click.echo()
        
    except Exception as e:
        click.echo(f"✗ Error: {e}", err=True)
        import traceback
        traceback.print_exc()
        raise click.Abort()
    finally:
        db.close()


if __name__ == "__main__":
    cli()


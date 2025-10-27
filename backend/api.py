"""
REST API for the German Tender System - provides endpoints for the frontend.
This is a thin wrapper around existing CLI functionality.
"""

import sys
import os
from pathlib import Path

# Add parent directory to path so we can import backend modules
sys.path.insert(0, str(Path(__file__).parent.parent))

import subprocess
import os
from datetime import datetime
from sqlalchemy import desc, or_, func

from flask import Flask, jsonify, request
from flask_cors import CORS

from backend.src.db import SessionLocal
from backend.src.models import Tender, Issuer, Organization, Query, BatchJob

app = Flask(__name__)
CORS(app)

# ============================================================================
# CLI Command Runner Helper
# ============================================================================

def run_cli_command(command_args, timeout=600):
    """
    Runs a CLI command, captures output, and handles errors.
    Returns a dictionary with success status, stdout, and stderr.
    """
    try:
        # Use the python from the virtual environment for consistency
        python_executable = "/Users/andresousa/Developer/AI-Challenge/venv/bin/python"
        base_command = [python_executable, "-m", "backend.cli"]
        full_command = base_command + command_args

        result = subprocess.run(
            full_command,
            cwd='/Users/andresousa/Developer/AI-Challenge',
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False  # We handle the return code manually
        )

        return {
            "success": result.returncode == 0,
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr # Stderr can contain warnings even on success
        }
        
    except subprocess.TimeoutExpired:
        return {
            "success": False, 
            "error": f"Command timed out after {timeout} seconds.",
            "stderr": "TimeoutExpired"
        }
    except Exception as e:
        return {
            "success": False, 
            "error": "An unexpected error occurred while running the command.",
            "stderr": str(e)
        }

# ============================================================================
# GENERAL
# ============================================================================

@app.route('/api/stats', methods=['GET'])
def get_stats():
    db = SessionLocal()
    try:
        tender_stats = db.query(
            func.count(Tender.id),
            func.count(Tender.summary),
            func.max(Tender.created_at)
        ).one()
        
        org_stats = db.query(
            func.count(Organization.id),
            func.count(Organization.url_address)
        ).one()

        query_stats = db.query(
            func.count(Query.id),
            func.count(func.distinct(Query.organization_id))
        ).one()

        batch_job_stats = db.query(
            func.count(BatchJob.id).filter(BatchJob.status == 'completed'),
            func.count(BatchJob.id).filter(BatchJob.status != 'completed')
        ).one()

        return jsonify({
            'tenders': {
                'total': tender_stats[0],
                'with_ai': tender_stats[1],
                'last_fetch': tender_stats[2].isoformat() if tender_stats[2] else None
            },
            'organizations': {
                'total': org_stats[0],
                'with_website': org_stats[1]
            },
            'queries': {
                'total': query_stats[0],
                'organizations_with_queries': query_stats[1]
            },
            'batch_jobs': {
                'completed': batch_job_stats[0],
                'pending': batch_job_stats[1]
            }
        })
    finally:
        db.close()


@app.route('/api/batch-jobs', methods=['GET'])
def get_batch_jobs():
    db = SessionLocal()
    try:
        jobs = db.query(BatchJob).order_by(desc(BatchJob.created_at)).limit(50).all()
        return jsonify([{
            'id': str(job.id),
            'batch_id': job.batch_id,
            'status': job.status,
            'tender_count': job.tender_count,
            'mode': job.mode,
            'quality': job.quality,
            'estimated_cost': float(job.estimated_cost) if job.estimated_cost else None,
            'actual_cost': float(job.actual_cost) if job.actual_cost else None,
            'date': job.date.isoformat() if job.date else None,
            'created_at': job.created_at.isoformat(),
            'completed_at': job.completed_at.isoformat() if job.completed_at else None,
            'applied_at': job.applied_at.isoformat() if job.applied_at else None
        } for job in jobs])
    finally:
        db.close()


@app.route('/api/batch-jobs/<job_id>/check', methods=['POST'])
def check_batch_job(job_id):
    """Check the status of a batch job and update it."""
    # Don't use --yes here, just check status without applying
    cmd = ['check-batch', job_id]
    result = run_cli_command(cmd, timeout=120)
    if result.get('success', False):
        return jsonify({
            'success': True,
            'message': f'Batch job {job_id} status updated',
            'output': result['stdout']
        })
    else:
        return jsonify({
            'success': False,
            'error': 'Failed to check batch job status',
            'stdout': result['stdout'],
            'stderr': result['stderr']
        }), 500


@app.route('/api/batch-jobs/<job_id>/apply', methods=['POST'])
def apply_batch_job(job_id):
    """Apply results from a completed batch job."""
    cmd = ['apply-batch', job_id, '--yes']
    result = run_cli_command(cmd, timeout=600)
    if result.get('success', False):
        return jsonify({
            'success': True,
            'message': f'Batch job {job_id} results applied successfully',
            'output': result['stdout']
        })
    else:
        return jsonify({
            'success': False,
            'error': 'Failed to apply batch job results',
            'stdout': result['stdout'],
            'stderr': result['stderr']
        }), 500

# ============================================================================
# TENDERS
# ============================================================================

@app.route('/api/tenders', methods=['GET'])
def get_tenders():
    db = SessionLocal()
    try:
        page = int(request.args.get('page', 1))
        limit = int(request.args.get('limit', 20))
        search = request.args.get('search', '')
        location = request.args.get('location', '')
        contract_type = request.args.get('contract_type', '')
        has_documents = request.args.get('has_documents', '')
        has_ai = request.args.get('has_ai', '')
        has_storage = request.args.get('has_storage', '')
        portal_name = request.args.get('portal_name', '')
        
        query = db.query(Tender) # Removed .join(Issuer) for now to simplify
        
        if search:
            query = query.filter(
                or_(
                    Tender.title.ilike(f'%{search}%'),
                    Tender.contract_number.ilike(f'%{search}%')
                )
            )
        if location:
            query = query.filter(Tender.execution_location.ilike(f'%{location}%'))
        if contract_type:
            query = query.filter(Tender.contract_type == contract_type)
        if has_documents == 'true':
            query = query.filter(Tender.link_documents.isnot(None))
        elif has_documents == 'false':
            query = query.filter(Tender.link_documents.is_(None))
        if has_ai == 'true':
            query = query.filter(Tender.summary.isnot(None))
        elif has_ai == 'false':
            query = query.filter(Tender.summary.is_(None))
        if has_storage == 'true':
            query = query.filter(Tender.link_storage.isnot(None))
        elif has_storage == 'false':
            query = query.filter(Tender.link_storage.is_(None))
        
        if portal_name:
            query = query.filter(Tender.link_documents.ilike(f'%{portal_name}%'))
        
        total = query.count()
        tenders = query.order_by(desc(Tender.publish_date)).offset((page - 1) * limit).limit(limit).all()
        
        return jsonify({
            'data': [{
                'id': str(t.id),
                'title': t.title,
                'contract_number': t.contract_number,
                'publish_date': t.publish_date.isoformat() if t.publish_date else None,
                'submission_deadline_date': t.submission_deadline_date.isoformat() if t.submission_deadline_date else None,
                'execution_location': t.execution_location,
                'has_summary': t.summary is not None,
                'max_lots': t.max_lots,
                'max_lots_per_contestant': t.max_lots_per_contestant,
            } for t in tenders],
            'pagination': { 'page': page, 'limit': limit, 'total': total, 'pages': (total + limit - 1) // limit }
        })
    finally:
        db.close()


@app.route('/api/tenders/<tender_id>', methods=['GET'])
def get_tender(tender_id):
    db = SessionLocal()
    try:
        tender = db.query(Tender).filter(Tender.id == tender_id).first()
        if not tender:
            return jsonify({'error': 'Tender not found'}), 404
        return jsonify({
            'id': str(tender.id), 'contract_number': tender.contract_number, 'title': tender.title,
            'base_price': float(tender.base_price) if tender.base_price else None,
            'contract_type': tender.contract_type, 'eu_funds': tender.eu_funds,
            'execution_location': tender.execution_location, 'link_tender': tender.link_tender,
            'link_documents': tender.link_documents, 'link_storage': tender.link_storage,
            'publish_date': tender.publish_date.isoformat() if tender.publish_date else None,
            'submission_deadline_date': tender.submission_deadline_date.isoformat() if tender.submission_deadline_date else None,
            'summary': tender.summary, 'searchable_text': tender.searchable_text,
            'award_criteria': tender.award_criteria, 'cpvs': tender.cpvs,
            'execution_deadline_days': tender.execution_deadline_days, 'renews': tender.renews,
            'max_lots': tender.max_lots, 'max_lots_per_contestant': tender.max_lots_per_contestant,
            'extra_data': tender.extra_data, 'fetch_date': tender.fetch_date.isoformat() if tender.fetch_date else None,
            'created_at': tender.created_at.isoformat(),
            'issuer': {
                'id': str(tender.issuer.id), 'name': tender.issuer.name, 'city': tender.issuer.city,
                'email_address': tender.issuer.email_address, 'phone': tender.issuer.phone
            } if tender.issuer else None
        })
    finally:
        db.close()


@app.route('/api/tenders/fetch', methods=['POST'])
def fetch_tenders():
    data = request.json or {}
    target_date = data.get('date')
    db = SessionLocal()
    try:
        count_before = db.query(Tender).count()
        cmd = ['fetch-tenders']
        if target_date:
            cmd.extend(['--date', target_date])
        
        cli_result = run_cli_command(cmd)
        if not cli_result['success']:
            return jsonify(cli_result), 500

        count_after = db.query(Tender).count()
        return jsonify({
            'message': 'Tender fetch completed',
            'new_tenders': count_after - count_before,
            'total_tenders': count_after,
            'date': target_date or 'yesterday',
            'success': True
        })
    finally:
        db.close()


@app.route('/api/tenders/generate-ai', methods=['POST'])
def generate_ai():
    data = request.json or {}
    cmd = ['generate-summaries', '--yes']
    if data.get('tender_id'):
        cmd.extend(['--id', data.get('tender_id')])
    elif data.get('date'):
        cmd.extend(['--date', data.get('date')])
    if data.get('mode'):
        cmd.extend(['--mode', data.get('mode')])
    
    cli_result = run_cli_command(cmd)
    if not cli_result['success']:
        return jsonify(cli_result), 500
    
    return jsonify({
        'message': 'AI generation completed successfully.',
        'success': True,
        'output': cli_result['stdout']
    })

# ============================================================================
# DOCUMENTS
# ============================================================================

@app.route('/api/documents/process', methods=['POST'])
def process_documents():
    data = request.json or {}
    cmd = ['process-documents']
    if data.get('tender_id'):
        cmd.extend(['--id', data.get('tender_id')])
    elif data.get('date'):
        cmd.extend(['--date', data.get('date')])

    cli_result = run_cli_command(cmd)
    if not cli_result['success']:
        return jsonify(cli_result), 500
        
    return jsonify({
        'message': 'Document processing completed',
        'success': True,
        'output': cli_result['stdout']
    })

# ============================================================================
# ORGANIZATIONS
# ============================================================================

@app.route('/api/organizations', methods=['GET'])
def get_organizations():
    db = SessionLocal()
    try:
        page = int(request.args.get('page', 1))
        limit = int(request.args.get('limit', 20))
        query = db.query(Organization)
        total = query.count()
        orgs = query.order_by(Organization.name).offset((page - 1) * limit).limit(limit).all()
        
        return jsonify({
            'data': [{
                'id': str(o.id), 'name': o.name, 'vat_id': o.vat_id,
                'url_address': o.url_address, 'has_searchable': o.searchable_text is not None,
                'query_count': db.query(Query).filter(Query.organization_id == o.id).count()
            } for o in orgs],
            'pagination': { 'page': page, 'limit': limit, 'total': total, 'pages': (total + limit - 1) // limit }
        })
    finally:
        db.close()


@app.route('/api/organizations/<org_id>', methods=['GET'])
def get_organization(org_id):
    db = SessionLocal()
    try:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org:
            return jsonify({'error': 'Organization not found'}), 404
        queries = db.query(Query).filter(Query.organization_id == org_id).order_by(desc(Query.created_at)).limit(50).all()
        return jsonify({
            'id': str(org.id), 'name': org.name, 'vat_id': org.vat_id,
            'url_address': org.url_address, 'searchable_text': org.searchable_text,
            'extra_data': org.extra_data, 'created_at': org.created_at.isoformat(),
            'queries': [{
                'id': str(q.id), 
                'text_query': q.text_query, 
                'query_date': q.query_date.isoformat() if q.query_date else None,
                'created_at': q.created_at.isoformat()
            } for q in queries]
        })
    finally:
        db.close()


@app.route('/api/organizations/populate', methods=['POST'])
def populate_organizations():
    data = request.json or {}
    db = SessionLocal()
    try:
        count_before = db.query(Organization).count()
        cmd = ['populate-organizations', '--yes']
        if data.get('find_websites', False):
            cmd.append('--find-websites')

        cli_result = run_cli_command(cmd, timeout=900)
        if not cli_result['success']:
            return jsonify(cli_result), 500

        count_after = db.query(Organization).count()
        return jsonify({
            'message': 'Organization population completed',
            'new_organizations': count_after - count_before,
            'total_organizations': count_after,
            'success': True,
            'output': cli_result['stdout']
        })
    finally:
        db.close()


@app.route('/api/organizations/find-websites', methods=['POST'])
def find_websites():
    data = request.json or {}
    limit = data.get('limit', 10)
    org_id = data.get('id')
    
    cmd = ['find-websites', '--yes']
    if org_id:
        cmd.extend(['--id', org_id])
    else:
        cmd.extend(['--limit', str(limit)])
    
    cli_result = run_cli_command(cmd)
    if not cli_result['success']:
        return jsonify(cli_result), 500
        
    return jsonify({
        'message': 'Website discovery finished.',
        'success': True,
        'output': cli_result['stdout']
    })


@app.route('/api/organizations/generate-searchable', methods=['POST'])
def generate_org_searchable():
    data = request.json or {}
    cmd = ['generate-org-searchable', '--limit', str(data.get('limit', 50)), '--yes']
    if data.get('id'):
        cmd.extend(['--id', data.get('id')])
    
    cli_result = run_cli_command(cmd)
    if not cli_result['success']:
        return jsonify(cli_result), 500
        
    return jsonify({ 'message': 'Searchable text generation completed', 'success': True, 'output': cli_result['stdout'] })


@app.route('/api/issuers/generate-searchable', methods=['POST'])
def generate_issuer_searchable():
    data = request.json or {}
    cmd = ['generate-issuer-searchable', '--limit', str(data.get('limit', 50)), '--yes']
    if data.get('id'):
        cmd.extend(['--id', data.get('id')])
        
    cli_result = run_cli_command(cmd)
    if not cli_result['success']:
        return jsonify(cli_result), 500
        
    return jsonify({ 'message': 'Issuer searchable text generation completed', 'success': True, 'output': cli_result['stdout'] })

# ============================================================================
# QUERIES
# ============================================================================

@app.route('/api/queries/generate', methods=['POST'])
def generate_queries():
    data = request.json or {}
    db = SessionLocal()
    try:
        count_before = db.query(Query).count()
        cmd = ['generate-queries', '--limit', str(data.get('limit', 5)), '--yes']
        
        cli_result = run_cli_command(cmd)
        if not cli_result['success']:
            return jsonify(cli_result), 500

        count_after = db.query(Query).count()
        return jsonify({
            'message': 'Query generation completed',
            'new_queries': count_after - count_before,
            'total_queries': count_after,
            'success': True,
            'output': cli_result['stdout']
        })
    finally:
        db.close()

@app.route('/api/queries', methods=['GET'])
def get_queries():
    db = SessionLocal()
    try:
        page = int(request.args.get('page', 1))
        limit = int(request.args.get('limit', 20))
        query = db.query(Query).join(Organization)
        total = query.count()
        queries = query.order_by(desc(Query.created_at)).offset((page - 1) * limit).limit(limit).all()
        
        return jsonify({
            'data': [{
                'id': str(q.id), 
                'text_query': q.text_query, 
                'query_date': q.query_date.isoformat() if q.query_date else None,
                'created_at': q.created_at.isoformat(),
                'organization_name': q.organization.name if q.organization else "N/A"
            } for q in queries],
            'pagination': { 'page': page, 'limit': limit, 'total': total, 'pages': (total + limit - 1) // limit }
        })
    finally:
        db.close()


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5001, debug=True)


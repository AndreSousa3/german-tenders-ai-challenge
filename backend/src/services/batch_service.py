"""
Batch Service for OpenAI Batch API operations.
"""
import os
import json
import tempfile
import logging
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from openai import OpenAI

logger = logging.getLogger(__name__)


class BatchService:
    """Service for managing OpenAI Batch API operations."""
    
    def __init__(self):
        """Initialize OpenAI client."""
        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            raise ValueError("OPENAI_API_KEY environment variable not set")
        
        self.client = OpenAI(api_key=api_key)
    
    def submit_batch(
        self,
        requests: List[Dict],
        description: str = None
    ) -> Tuple[str, str]:
        """
        Submit a batch job to OpenAI.
        
        Args:
            requests: List of batch request objects
            description: Optional description for the batch
            
        Returns:
            Tuple of (batch_id, input_file_id)
        """
        # Create temporary JSONL file
        with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False) as f:
            for request in requests:
                f.write(json.dumps(request) + '\n')
            temp_file_path = f.name
        
        try:
            # Upload file
            with open(temp_file_path, 'rb') as f:
                file_response = self.client.files.create(
                    file=f,
                    purpose='batch'
                )
            
            input_file_id = file_response.id
            logger.info(f"Uploaded batch file: {input_file_id}")
            
            # Create batch
            batch_response = self.client.batches.create(
                input_file_id=input_file_id,
                endpoint="/v1/chat/completions",
                completion_window="24h",
                metadata={
                    "description": description or "Tender summaries generation",
                    "created_at": datetime.now().isoformat()
                }
            )
            
            batch_id = batch_response.id
            logger.info(f"Created batch: {batch_id}")
            
            return batch_id, input_file_id
            
        finally:
            # Clean up temp file
            os.unlink(temp_file_path)
    
    def check_batch_status(self, batch_id: str) -> Dict:
        """
        Check status of a batch job.
        
        Args:
            batch_id: Batch ID to check
            
        Returns:
            Dictionary with batch status information
        """
        try:
            batch = self.client.batches.retrieve(batch_id)
            
            return {
                'id': batch.id,
                'status': batch.status,
                'created_at': datetime.fromtimestamp(batch.created_at) if batch.created_at else None,
                'completed_at': datetime.fromtimestamp(batch.completed_at) if batch.completed_at else None,
                'failed_at': datetime.fromtimestamp(batch.failed_at) if batch.failed_at else None,
                'request_counts': {
                    'total': batch.request_counts.total if batch.request_counts else 0,
                    'completed': batch.request_counts.completed if batch.request_counts else 0,
                    'failed': batch.request_counts.failed if batch.request_counts else 0
                },
                'output_file_id': batch.output_file_id,
                'error_file_id': batch.error_file_id,
                'metadata': batch.metadata
            }
        except Exception as e:
            logger.error(f"Error checking batch {batch_id}: {e}")
            return {'id': batch_id, 'status': 'error', 'error': str(e)}
    
    def download_batch_results(self, output_file_id: str) -> List[Dict]:
        """
        Download and parse batch results.
        
        Args:
            output_file_id: Output file ID from completed batch
            
        Returns:
            List of result objects
        """
        try:
            # Download file content
            file_response = self.client.files.content(output_file_id)
            content = file_response.read()
            
            # Parse JSONL
            results = []
            for line in content.decode('utf-8').strip().split('\n'):
                if line:
                    results.append(json.loads(line))
            
            return results
            
        except Exception as e:
            logger.error(f"Error downloading batch results {output_file_id}: {e}")
            return []
    
    def parse_batch_results(
        self,
        results: List[Dict]
    ) -> Dict[str, Dict[str, str]]:
        """
        Parse batch results into tender_id -> {summary, searchable_text} mapping.
        
        Args:
            results: List of batch result objects
            
        Returns:
            Dictionary mapping tender_id to summary and searchable_text
        """
        tender_results = {}
        
        for result in results:
            if result.get('response', {}).get('status_code') != 200:
                logger.warning(f"Failed result: {result.get('custom_id')}")
                continue
            
            custom_id = result.get('custom_id', '')
            content = result['response']['body']['choices'][0]['message']['content']
            
            # Parse custom_id: "tender-{uuid}-{type}"
            # UUID has hyphens, so we can't just split('-')
            # Format: "tender-958f3399-1234-5678-90ab-cdef12345678-summary"
            if not custom_id.startswith('tender-'):
                continue
            
            # Remove "tender-" prefix
            remainder = custom_id[7:]  # len("tender-") = 7
            
            # Split by last hyphen to get type
            last_hyphen = remainder.rfind('-')
            if last_hyphen == -1:
                continue
            
            tender_id = remainder[:last_hyphen]
            field_type = remainder[last_hyphen+1:]  # 'summary' or 'searchable'
            
            if tender_id not in tender_results:
                tender_results[tender_id] = {}
            
            if field_type == 'summary':
                tender_results[tender_id]['summary'] = content.strip()
            elif field_type == 'searchable':
                tender_results[tender_id]['searchable_text'] = content.strip()
        
        return tender_results
    
    def list_batches(self, limit: int = 10) -> List[Dict]:
        """
        List recent batch jobs.
        
        Args:
            limit: Maximum number of batches to return
            
        Returns:
            List of batch status dictionaries
        """
        try:
            batches = self.client.batches.list(limit=limit)
            
            return [
                {
                    'id': batch.id,
                    'status': batch.status,
                    'created_at': datetime.fromtimestamp(batch.created_at) if batch.created_at else None,
                    'completed_at': datetime.fromtimestamp(batch.completed_at) if batch.completed_at else None,
                    'request_counts': {
                        'total': batch.request_counts.total if batch.request_counts else 0,
                        'completed': batch.request_counts.completed if batch.request_counts else 0,
                        'failed': batch.request_counts.failed if batch.request_counts else 0
                    }
                }
                for batch in batches.data
            ]
            
        except Exception as e:
            logger.error(f"Error listing batches: {e}")
            return []
    
    def cancel_batch(self, batch_id: str) -> bool:
        """
        Cancel a batch job.
        
        Args:
            batch_id: Batch ID to cancel
            
        Returns:
            True if successfully cancelled
        """
        try:
            self.client.batches.cancel(batch_id)
            logger.info(f"Cancelled batch: {batch_id}")
            return True
        except Exception as e:
            logger.error(f"Error cancelling batch {batch_id}: {e}")
            return False


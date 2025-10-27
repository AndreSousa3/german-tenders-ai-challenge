"""
AI Service for generating summaries and searchable text using OpenAI.
"""
import os
import logging
from typing import Dict, Tuple, Optional
from openai import OpenAI

logger = logging.getLogger(__name__)


class AIService:
    """Service for AI-generated content using OpenAI."""
    
    # Quality levels with token counts (input/output)
    QUALITY_LEVELS = {
        'high': (164, 72),
        'medium': (120, 60),
        'basic': (80, 40),
    }
    
    # GPT-4o-mini pricing (per 1M tokens)
    PRICE_INPUT = 0.150
    PRICE_OUTPUT = 0.600
    
    def __init__(self):
        """Initialize OpenAI client."""
        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            raise ValueError("OPENAI_API_KEY environment variable not set")
        
        self.client = OpenAI(api_key=api_key)
    
    @classmethod
    def calculate_optimal_quality(
        cls,
        num_tenders: int,
        budget: float = 0.02,
        margin: float = 0.15,
        mode: str = 'normal'
    ) -> Tuple[str, int, int]:
        """
        Calculate optimal quality level based on tender count and budget.
        
        Args:
            num_tenders: Number of tenders to process
            budget: Budget in USD (default: 0.02)
            margin: Safety margin as percentage (default: 0.15 = 15%)
            mode: 'normal' or 'batch' (batch gets 50% discount)
            
        Returns:
            Tuple of (quality_level, input_tokens, output_tokens)
        """
        discount = 0.5 if mode == 'batch' else 1.0
        target_budget = budget * (1 - margin)
        max_cost_per_tender = (target_budget / num_tenders) / discount
        
        # Calculate cost for each quality level
        costs = {}
        for level, (input_tok, output_tok) in cls.QUALITY_LEVELS.items():
            cost = (input_tok * cls.PRICE_INPUT + output_tok * cls.PRICE_OUTPUT) / 1_000_000
            costs[level] = cost
        
        # Select best quality that fits budget
        if max_cost_per_tender >= costs['high']:
            return 'high', *cls.QUALITY_LEVELS['high']
        elif max_cost_per_tender >= costs['medium']:
            return 'medium', *cls.QUALITY_LEVELS['medium']
        elif max_cost_per_tender >= costs['basic']:
            return 'basic', *cls.QUALITY_LEVELS['basic']
        else:
            # Calculate minimum viable
            min_output = 30
            min_input = int((max_cost_per_tender * 1_000_000 - min_output * cls.PRICE_OUTPUT) / cls.PRICE_INPUT)
            return 'minimal', max(50, min_input), min_output
    
    @classmethod
    def estimate_cost(
        cls,
        num_tenders: int,
        quality: str,
        mode: str = 'normal'
    ) -> float:
        """
        Estimate cost for processing tenders.
        
        Args:
            num_tenders: Number of tenders
            quality: Quality level ('high', 'medium', 'basic')
            mode: 'normal' or 'batch'
            
        Returns:
            Estimated cost in USD
        """
        if quality not in cls.QUALITY_LEVELS:
            input_tok, output_tok = 100, 50  # Default for 'minimal'
        else:
            input_tok, output_tok = cls.QUALITY_LEVELS[quality]
        
        cost_per_tender = (input_tok * cls.PRICE_INPUT + output_tok * cls.PRICE_OUTPUT) / 1_000_000
        
        if mode == 'batch':
            cost_per_tender *= 0.5
        
        return num_tenders * cost_per_tender
    
    def _build_summary_prompt(self, tender_data: Dict) -> str:
        """Build prompt for summary generation (240 chars max)."""
        return f"""Generate a concise summary (max 240 characters) for this German public tender.

Title: {tender_data.get('title', 'N/A')}
Type: {tender_data.get('contract_type', 'N/A')}
Location: {tender_data.get('execution_location', 'N/A')}
Budget: {tender_data.get('base_price', 'Not specified')} EUR
Issuer: {tender_data.get('issuer_name', 'N/A')}
Deadline: {tender_data.get('submission_deadline_date', 'N/A')}
Description: {tender_data.get('description', 'N/A')[:300]}

Focus on: what is being procured, where, and key requirements.
Output ONLY the summary text, no explanations."""
    
    def _build_searchable_prompt(self, tender_data: Dict, quality: str) -> str:
        """Build prompt for searchable text generation."""
        if quality == 'high':
            return f"""Generate searchable keywords and phrases optimized for RAG semantic search from this German public tender.

Title: {tender_data.get('title', 'N/A')}
Type: {tender_data.get('contract_type', 'N/A')}
Location: {tender_data.get('execution_location', 'N/A')}
Budget: {tender_data.get('base_price', 'Not specified')} EUR
Issuer: {tender_data.get('issuer_name', 'N/A')}
CPV Codes: {', '.join(tender_data.get('cpv_descriptions', []))}
Description: {tender_data.get('description', 'N/A')}

Extract key concepts, skills, requirements, domain-specific terms, and technical keywords.
Include German and English equivalents where relevant.
Output: Space-separated keywords and short phrases for semantic search."""
        
        elif quality == 'medium':
            return f"""Generate searchable keywords for RAG:
{tender_data.get('title', 'N/A')}
{tender_data.get('contract_type', 'N/A')} in {tender_data.get('execution_location', 'N/A')}
Issuer: {tender_data.get('issuer_name', 'N/A')}
CPV: {', '.join(tender_data.get('cpvs', [])[:3])}
{tender_data.get('description', 'N/A')[:200]}

Output: Space-separated keywords with key concepts and technical terms."""
        
        else:  # basic or minimal
            return f"""Keywords for:
{tender_data.get('title', 'N/A')}
{tender_data.get('contract_type', 'N/A')}, {tender_data.get('execution_location', 'N/A')}
{tender_data.get('description', 'N/A')[:100]}
Output: keywords only"""
    
    def generate_content(
        self,
        tender_data: Dict,
        quality: str = 'medium'
    ) -> Tuple[str, str, int, int]:
        """
        Generate both summary and searchable_text for a tender.
        
        Args:
            tender_data: Dictionary with tender information
            quality: Quality level ('high', 'medium', 'basic', 'minimal')
            
        Returns:
            Tuple of (summary, searchable_text, total_input_tokens, total_output_tokens)
        """
        total_input = 0
        total_output = 0
        
        # Generate summary (doesn't count towards budget)
        summary_prompt = self._build_summary_prompt(tender_data)
        summary_response = self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are a helpful assistant that creates concise tender summaries."},
                {"role": "user", "content": summary_prompt}
            ],
            max_tokens=60,  # ~240 chars (4 chars per token)
            temperature=0.3
        )
        
        summary = summary_response.choices[0].message.content.strip()
        
        # Track tokens (for reporting, not budget)
        total_input += summary_response.usage.prompt_tokens
        total_output += summary_response.usage.completion_tokens
        
        # Generate searchable_text (counts towards budget)
        # Use quality level output tokens from QUALITY_LEVELS
        _, output_tokens = self.QUALITY_LEVELS.get(quality, (100, 50))
        
        searchable_prompt = self._build_searchable_prompt(tender_data, quality)
        searchable_response = self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are a helpful assistant that generates searchable keywords for tender matching."},
                {"role": "user", "content": searchable_prompt}
            ],
            max_tokens=output_tokens,
            temperature=0.3
        )
        
        searchable_text = searchable_response.choices[0].message.content.strip()
        
        # Track tokens (these count towards budget)
        total_input += searchable_response.usage.prompt_tokens
        total_output += searchable_response.usage.completion_tokens
        
        return summary, searchable_text, total_input, total_output
    
    def prepare_batch_requests(
        self,
        tenders_data: list[Dict],
        quality: str = 'medium'
    ) -> list[Dict]:
        """
        Prepare batch requests for OpenAI Batch API.
        
        Args:
            tenders_data: List of tender dictionaries
            quality: Quality level
            
        Returns:
            List of batch request objects
        """
        requests = []
        
        for i, tender_data in enumerate(tenders_data):
            # Summary request
            summary_prompt = self._build_summary_prompt(tender_data)
            requests.append({
                "custom_id": f"tender-{tender_data['id']}-summary",
                "method": "POST",
                "url": "/v1/chat/completions",
                "body": {
                    "model": "gpt-4o-mini",
                    "messages": [
                        {"role": "system", "content": "You are a helpful assistant that creates concise tender summaries."},
                        {"role": "user", "content": summary_prompt}
                    ],
                    "max_tokens": 60,
                    "temperature": 0.3
                }
            })
            
            # Searchable text request
            _, output_tokens = self.QUALITY_LEVELS.get(quality, (100, 50))
            searchable_prompt = self._build_searchable_prompt(tender_data, quality)
            requests.append({
                "custom_id": f"tender-{tender_data['id']}-searchable",
                "method": "POST",
                "url": "/v1/chat/completions",
                "body": {
                    "model": "gpt-4o-mini",
                    "messages": [
                        {"role": "system", "content": "You are a helpful assistant that generates searchable keywords for tender matching."},
                        {"role": "user", "content": searchable_prompt}
                    ],
                    "max_tokens": output_tokens,
                    "temperature": 0.3
                }
            })
        
        return requests


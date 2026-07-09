"""
production_engine/ai/prompt_builder.py
========================================
Centralized prompt template management.

All prompt construction lives here — never scattered across modules.
Prompts are versioned so we can A/B test different templates and measure
which one produces better results.

Current entity type: Investor / Venture Capital contacts.
"""

from __future__ import annotations

import re

# Current prompt version — increment when changing the template
PROMPT_VERSION = "v2"


def clean_entity_name(name: str) -> str:
    """
    Normalise an entity name before using it in a prompt.

    - Strips leading/trailing whitespace and punctuation
    - Removes common placeholder patterns (N/A, -, None)
    - Returns empty string if name is unusable
    """
    if not name:
        return ""
    name = name.strip()
    # Remove leading dashes, N/A, placeholders
    name = re.sub(r"^(?i:n/a|none|-|null|\s)+", "", name).strip()
    # Remove trailing punctuation
    name = name.rstrip(".,;:-")
    return name


def build_investor_prompt(
    entity_name: str,
    *,
    existing_website: str = "",
    specialty: str = "",
    npi: str = "",
) -> str:
    """
    Build the structured prompt for investor/VC contact research.

    Args:
        entity_name:      Full name or company name to research.
        existing_website: If we already have the website, include it for context.
        specialty:        Entity's area of focus (optional context).
        npi:              NPI number — included if this is a healthcare record.

    Returns:
        Prompt string ready to send to any AI provider.
    """
    cleaned = clean_entity_name(entity_name)
    if not cleaned:
        cleaned = entity_name  # Use raw name as last resort

    context_parts = []
    if existing_website:
        context_parts.append(f"Website: {existing_website}")
    if specialty:
        context_parts.append(f"Specialty/Focus: {specialty}")
    if npi:
        context_parts.append(f"NPI: {npi}")

    context_block = "\n".join(context_parts)
    context_line = f"\nAdditional context:\n{context_block}\n" if context_block else ""

    prompt = f"""Search the web to find verified business contact details for:
Name: {cleaned}{context_line}
Find their:
1. Business email address
2. Direct phone number
3. City and State (location)
4. The source website URL where you found this information

Return ONLY a valid JSON object in exactly this format. No explanations. No markdown. Just the JSON:
{{"city": "", "state": "", "email": "", "phone": "", "source_website": ""}}

Rules:
- If a field is not found, leave it as an empty string "".
- Do not write "N/A", "Not Available", "Unknown", or null — use "" instead.
- email must be a real, verifiable business email (not info@example.com placeholders).
- phone must include area code.
- source_website must be the actual URL where you found the data."""

    return prompt


def build_generic_prompt(entity_name: str) -> str:
    """
    Minimal fallback prompt for when specialty context is not available.
    """
    cleaned = clean_entity_name(entity_name)
    prompt = f"""Find the business contact information for: {cleaned}

Return ONLY this JSON (no other text):
{{"city": "", "state": "", "email": "", "phone": "", "source_website": ""}}"""
    return prompt

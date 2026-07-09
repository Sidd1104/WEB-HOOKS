import re

def clean_investor_name(name: str) -> str:
    """
    Cleans the target name by removing leading/trailing punctuation, dashes, 
    and common placeholders like N/A.
    """
    if not name:
        return ""
    name = name.strip()
    # Remove leading '-' or 'N/A' or 'N/A ' (case insensitive)
    name = re.sub(r'^(?i:n/a|none|-|\s)+', '', name).strip()
    return name

def generate_prompt(npi: str, first_name: str, last_name: str, specialty: str) -> str:
    """
    Generates the JSON-focused prompt string tailored for crypto investors / venture capital firms.
    Ignores medical-specific fields like NPI and specialty.
    """
    full_name = f"{first_name or ''} {last_name or ''}".strip()
    cleaned_name = clean_investor_name(full_name)
    
    if not cleaned_name:
        cleaned_name = clean_investor_name(first_name or last_name or npi)

    prompt = f"""Search the web to find the official business contact details for: {cleaned_name}

Specifically, search for their:
1. Business Email Address
2. Complete Phone Number
3. City & State (or Location)
4. Source website URL where you found the info

Return the final result ONLY in this JSON format:
{{
"city": "",
"state": "",
"email": "",
"phone": "",
"source_website": ""
}}

If a field is not found, leave it empty. Do not write "N/A" or "Not Available". Do not explain anything."""

    return prompt

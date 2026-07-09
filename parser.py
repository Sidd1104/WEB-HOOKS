import re
import json
from typing import Dict, Optional

def _clean_value(val: str) -> Optional[str]:
    """Cleans a value and maps common 'Not found' phrases to empty strings."""
    if not val:
        return ""
    val = str(val).strip()
    lower_val = val.lower()
    invalid_phrases = ["not available", "unknown", "none", "n/a", "null", "undefined"]
    if lower_val in invalid_phrases:
        return ""
    return val

def validate_email(email_str: str) -> str:
    """Validates and normalizes email addresses."""
    email_str = _clean_value(email_str)
    if not email_str:
        return ""
    # Lowercase & strip
    email_clean = email_str.lower()
    # Basic email regex validation
    email_pattern = re.compile(r'^[\w\.-]+@[\w\.-]+\.[a-zA-Z]{2,}$')
    if email_pattern.match(email_clean):
        return email_clean
    return ""

def validate_phone(phone_str: str) -> str:
    """Validates, cleans, and normalizes phone numbers (US and international)."""
    phone_str = _clean_value(phone_str)
    if not phone_str:
        return ""
    
    # Strip everything except digits
    digits = re.sub(r'\D', '', phone_str)
    
    # Validate length bounds (10 to 15 digits)
    if len(digits) >= 10 and len(digits) <= 15:
        # Format 10 digit US number: (XXX) XXX-XXXX
        if len(digits) == 10:
            return f"({digits[0:3]}) {digits[3:6]}-{digits[6:10]}"
        # Format 11 digit US number with country code 1: +1 (XXX) XXX-XXXX
        elif len(digits) == 11 and digits.startswith('1'):
            return f"+1 ({digits[1:4]}) {digits[4:7]}-{digits[7:11]}"
        # Return prepended plus for general international numbers
        return f"+{digits}"
    return ""

def validate_website(url_str: str) -> str:
    """Validates and normalizes website URLs."""
    url_str = _clean_value(url_str)
    if not url_str:
        return ""
        
    url_clean = url_str.strip()
    
    # Prepend https:// if protocol is missing
    if not url_clean.startswith("http://") and not url_clean.startswith("https://"):
        url_clean = "https://" + url_clean
        
    # Basic website URL regex validation (protocol + domain + optional path)
    url_pattern = re.compile(
        r'^https?://(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(?::\d+)?(?:/[^\s]*)?$'
    )
    if url_pattern.match(url_clean):
        return url_clean
    return ""

def parse_ai_response(response_text: str) -> Dict[str, Optional[str]]:
    """
    Parses the AI response text to extract City, State, Email, Phone, and Source Website.
    Enforces JSON schema validation first, then falls back to regex.
    Applies normalization to extracted values.
    """
    result = {
        'city': "",
        'state': "",
        'email': "",
        'phone': "",
        'source_website': ""
    }
    
    if not response_text:
        return result
        
    # Attempt to extract JSON block
    json_matches = re.findall(r'\{[^{}]*\}', response_text)
    if json_matches:
        last_json = json_matches[-1]
        try:
            data = json.loads(last_json)
            # Ensure JSON keys map properly to schema, default to empty string
            result['city'] = _clean_value(data.get('city', ''))
            result['state'] = _clean_value(data.get('state', ''))
            result['email'] = validate_email(data.get('email', ''))
            result['phone'] = validate_phone(data.get('phone', ''))
            result['source_website'] = validate_website(data.get('source_website', ''))
            return result
        except json.JSONDecodeError:
            pass # Fallback to regex if JSON is malformed
            
    # Fallback parsing using Regex
    city_hint = re.search(r'City:?\s*([A-Za-z\s]+)', response_text, re.IGNORECASE)
    if city_hint:
        result['city'] = _clean_value(city_hint.group(1))

    state_hint = re.search(r'State:?\s*([A-Za-z\s]+)', response_text, re.IGNORECASE)
    if state_hint:
        result['state'] = _clean_value(state_hint.group(1))

    email_match = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', response_text)
    if email_match:
        result['email'] = validate_email(email_match.group(0))

    phone_hint = re.search(r'Phone:?\s*([+]?[\d\s\-\(\)]{10,20})', response_text, re.IGNORECASE)
    if phone_hint:
        result['phone'] = validate_phone(phone_hint.group(1))
            
    website_hint = re.search(r'Website:?\s*(https?://[^\s]+|www\.[^\s]+|[a-zA-Z0-9\.-]+\.[a-zA-Z]{2,})', response_text, re.IGNORECASE)
    if website_hint:
        result['source_website'] = validate_website(website_hint.group(1))
            
    return result

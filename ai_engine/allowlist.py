"""
Global allowlist for known-safe values that should never be flagged.
Used by all detectors to avoid false positives on documentation examples.
"""

# Known-safe dummy placeholders
_DUMMY_PLACEHOLDERS = {
    "your_api_key_here",
    "example_token",
    "insert_key_here",
    "your_key_here",
    "api_key_here",
    "secret_key_here",
    "password_here",
    "token_here",
    "xxxxxxxxxxxxxxxxxxxx",
    "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
}

# AWS documentation examples (not real credentials)
_AWS_EXAMPLES = {
    "AKIAIOSFODNN7EXAMPLE",
    "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    "WJALRXUTNFEMI/K7MDENG/BPXRFIYEXAMPLEKEY",
}

# Common example values from documentation
_EXAMPLE_VALUES = {
    "example.com",
    "example.org",
    "example.net",
    "test@example.com",
    "user@example.com",
    "admin@example.com",
    "123-45-6789",  # Example SSN
    "555-123-4567",  # Example phone
    "4111-1111-1111-1111",  # Example credit card (Visa test)
    "sk_test_1234567890abcdef",  # Stripe test key
    "sk_live_1234567890abcdef",  # Stripe live key pattern
    "AWS",  # Common cloud provider abbreviation
    "GCP",  # Google Cloud Platform
    "Azure",  # Microsoft Azure
}

# Combine all allowlisted values
ALLOWLIST = _DUMMY_PLACEHOLDERS | _AWS_EXAMPLES | _EXAMPLE_VALUES


def is_allowlisted(value: str) -> bool:
    """Check if a value is in the global allowlist (exact match, case-insensitive)."""
    return value.upper() in {v.upper() for v in ALLOWLIST}


def contains_allowlisted(value: str) -> bool:
    """Check if the value contains any allowlisted token as a whole word."""
    import re
    for allowed in ALLOWLIST:
        # Use word boundaries for exact matching
        pattern = r'\b' + re.escape(allowed) + r'\b'
        if re.search(pattern, value, re.IGNORECASE):
            return True
    return False


def is_allowlisted_substring(text: str) -> bool:
    """Check if any allowlisted value appears as a whole word in text."""
    import re
    for allowed in ALLOWLIST:
        # Use word boundaries for exact matching
        pattern = r'\b' + re.escape(allowed) + r'\b'
        if re.search(pattern, text, re.IGNORECASE):
            return True
    return False
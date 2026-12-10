"""
Finding family classification for policy aggregation.

Maps detector categories to high-level families so that policies can match
by family (e.g., CREDENTIALS covers both regex AWS keys and ML CREDENTIALS).
"""

# Mapping from detector category to family
CATEGORY_TO_FAMILY = {
    # Credentials
    "AWS_ACCESS_KEY": "CREDENTIALS",
    "AWS_SECRET_KEY": "CREDENTIALS",
    "OPENAI_API_KEY": "CREDENTIALS",
    "ANTHROPIC_API_KEY": "CREDENTIALS",
    "GOOGLE_API_KEY": "CREDENTIALS",
    "STRIPE_API_KEY": "CREDENTIALS",
    "GITHUB_TOKEN": "CREDENTIALS",
    "SLACK_TOKEN": "CREDENTIALS",
    "GENERIC_API_KEY_CONTEXT": "CREDENTIALS",
    "GENERIC_BEARER_TOKEN": "CREDENTIALS",
    "JWT_TOKEN": "CREDENTIALS",
    "GENERIC_PASSWORD": "CREDENTIALS",
    "PRIVATE_KEY": "CREDENTIALS",
    "PRIVATE_KEY_BLOCK": "CREDENTIALS",
    "PRIVATE_KEY_HEADER": "CREDENTIALS",
    "HIGH_ENTROPY_STRING": "CREDENTIALS",
    
    # PII
    "PII_PERSON": "PII",
    "PII_EMAIL_ADDRESS": "PII",
    "PII_PHONE_NUMBER": "PII",
    "PII_US_SSN": "PII",
    "PII_US_DRIVER_LICENSE": "PII",
    "PII_US_PASSPORT": "PII",
    "PII_US_ITIN": "PII",
    "PII_CREDIT_CARD": "PII",
    "PII_US_BANK_NUMBER": "PII",
    "PII_MEDICAL_LICENSE": "PII",
    "PII_IP_ADDRESS": "PII",
    "PII_MAC_ADDRESS": "PII",
    "PII_LOCATION": "PII",
    "PII_DATE_TIME": "PII",
    "PII_NRP": "PII",
    "PII_URL": "PII",
    
    # Financial
    "FINANCIAL_DATA": "FINANCIAL",
    "CREDIT_CARD": "FINANCIAL",
    "BANK_ACCOUNT": "FINANCIAL",
    "SWIFT_CODE": "FINANCIAL",
    "IBAN": "FINANCIAL",
    "ROUTING_NUMBER": "FINANCIAL",
    
    # Legal
    "LEGAL_DATA": "LEGAL",
    "LEGAL_CASE_NUMBER": "LEGAL",
    "LEGAL_CITATION": "LEGAL",
    
    # Source Code
    "SOURCE_CODE": "SOURCE_CODE",
    "CODE_SNIPPET": "SOURCE_CODE",
    "PROGRAMMING_LANGUAGE": "SOURCE_CODE",
    
    # Other
    "UNANALYSABLE_FILE": "OTHER",
    "AGENT_ERROR": "OTHER",
    "SAFE": "OTHER",
}


def get_family(category: str) -> str:
    """Get the family for a given category."""
    return CATEGORY_TO_FAMILY.get(category.upper(), "OTHER")


def get_family_for_finding(finding: dict) -> str:
    """Extract family from a finding dict."""
    category = finding.get("category", "UNKNOWN")
    return get_family(category)


def add_family_to_findings(findings: list) -> list:
    """Add family field to each finding."""
    for finding in findings:
        finding["family"] = get_family_for_finding(finding)
    return findings
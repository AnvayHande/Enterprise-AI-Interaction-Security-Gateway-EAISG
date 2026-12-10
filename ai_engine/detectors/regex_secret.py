import re
import math
from typing import List, Dict, Any, Pattern

from ai_engine.families import get_family

class RegexSecretDetector:
    def __init__(self):
        # Expanded set of patterns based on detect-secrets/gitleaks
        # Precompile all patterns for performance
        self.patterns: Dict[str, Pattern] = {
            "OPENAI_API_KEY": re.compile(r"\bsk-(?:proj-)?[a-zA-Z0-9_\-]{20,}\b"),
            "ANTHROPIC_API_KEY": re.compile(r"\bsk-ant-[a-zA-Z0-9_\-]{20,}\b"),
            "GOOGLE_API_KEY": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
            # AWS access key: specific prefixes, exactly 20 chars, case sensitive
            "AWS_ACCESS_KEY": re.compile(r"\b(?:A3T[A-Z0-9]|AKIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ASIA)[A-Z0-9]{16}\b"),
            "AWS_SECRET_KEY": re.compile(r"(?i)(?:aws_secret|aws_secret_access_key|secret_key)[\s:=]+['\"]?([0-9a-zA-Z\/+]{40})['\"]?"),
            "GENERIC_PASSWORD": re.compile(r"(?i)(?:password|passwd|db_password)\s*[:=]\s*['\"]?([^\s'\"]{6,})['\"]?"),
            "STRIPE_API_KEY": re.compile(r"\b(?:sk|pk)_(?:live|test)_[0-9a-zA-Z]{24,}\b"),
            "JWT_TOKEN": re.compile(r"\beyJ[a-zA-Z0-9_-]{10,}\.eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\b"),
            "GENERIC_BEARER_TOKEN": re.compile(r"(?i)bearer\s+[a-zA-Z0-9_\-\.]{20,}"),
            # Full PEM blocks including PKCS8 (PRIVATE KEY) and ENCRYPTED PRIVATE KEY
            "PRIVATE_KEY_BLOCK": re.compile(
                r"-----BEGIN (?:RSA|OPENSSH|DSA|EC|PGP|ENCRYPTED )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA|OPENSSH|DSA|EC|PGP|ENCRYPTED )?PRIVATE KEY-----",
                re.MULTILINE
            ),
            "GITHUB_TOKEN": re.compile(r"(?i)gh[p|u|s|r]_[A-Za-z0-9_]{36}"),
            "SLACK_TOKEN": re.compile(r"xox[baprs]-[0-9]{10,13}-[a-zA-Z0-9]{24}"),
            "GENERIC_API_KEY_CONTEXT": re.compile(r"(?i)(api[_\s-]?key).{0,30}[a-zA-Z0-9]{8,}"),
            # PII patterns with bounded quantifiers to prevent ReDoS
            "US_SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
            "EMAIL_ADDRESS": re.compile(r"\b[a-zA-Z0-9._%+-]{1,64}@[a-zA-Z0-9.-]{1,255}\.[a-zA-Z]{2,}\b"),
        }
        
        # Explicit allowlist for known-safe dummy placeholders only
        # Use exact matching (case-insensitive) not substring
        self.allowlist = {
            "your_api_key_here",
            "example_token",
            "insert_key_here",
            # AWS documentation examples (not real credentials)
            "AKIAIOSFODNN7EXAMPLE",
            "WJALRXUTNFEMI/K7MDENG/BPXRFIYEXAMPLEKEY",
        }
        
    def _shannon_entropy(self, data: str) -> float:
        if not data:
            return 0
        entropy = 0
        for x in set(data):
            p_x = float(data.count(x))/len(data)
            entropy += - p_x * math.log2(p_x)
        return entropy

    def _is_allowlisted(self, evidence: str) -> bool:
        # Exact case-insensitive match, not substring
        return evidence.upper() in self.allowlist
        
    def _validate_aws_key(self, key: str) -> bool:
        # AWS access keys: 20 chars, specific prefixes
        if len(key) != 20:
            return False
        valid_prefixes = ("A3T", "AKIA", "AGPA", "AIDA", "AROA", "AIPA", "ANPA", "ANVA", "ASIA")
        return key.startswith(valid_prefixes)

    def analyze(self, text: str) -> List[Dict[str, Any]]:
        findings = []
        
        # 1. Regex Matching
        for category, pattern in self.patterns.items():
            for match in pattern.finditer(text):
                evidence = match.group(0)
                if self._is_allowlisted(evidence):
                    continue
                    
                if category == "AWS_ACCESS_KEY" and not self._validate_aws_key(evidence.strip()):
                    continue

                # For PEM blocks, keep full evidence for sanitization
                if category == "PRIVATE_KEY_BLOCK":
                    finding = {
                        "category": "PRIVATE_KEY",
                        "confidence": 0.99,
                        "detector_source": "REGEX",
                        "evidence": evidence,  # Full PEM block for sanitization
                        "start_idx": match.start(),
                        "end_idx": match.end()
                    }
                else:
                    finding = {
                        "category": category,
                        "confidence": 0.99, # Regex matches are usually high confidence
                        "detector_source": "REGEX",
                        "evidence": evidence[:5] + "...", # Redact the actual secret
                        "start_idx": match.start(),
                        "end_idx": match.end()
                    }
                finding["family"] = get_family(category)
                findings.append(finding)
                
        # 2. Entropy Check
        for match in re.finditer(r'\b[a-zA-Z0-9_\-]{16,}\b', text):
            word = match.group(0)
            if self._is_allowlisted(word):
                continue
                
            # High entropy strings > 4.5 bits/char are often random tokens/secrets
            if self._shannon_entropy(word) > 4.5:
                # To prevent double counting if regex already caught it
                if not any(f["evidence"].startswith(word[:5]) for f in findings):
                    finding = {
                        "category": "HIGH_ENTROPY_STRING",
                        "confidence": 0.8,
                        "detector_source": "ENTROPY",
                        "evidence": word[:5] + "...",
                        "start_idx": match.start(),
                        "end_idx": match.end()
                    }
                    finding["family"] = get_family("HIGH_ENTROPY_STRING")
                    findings.append(finding)
                    
        return findings

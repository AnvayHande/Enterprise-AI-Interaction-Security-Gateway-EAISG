import re
from typing import List, Dict, Any

from ai_engine.families import get_family

class FinancialLegalDetector:
    def __init__(self):
        # Precompiled alternation patterns for performance
        self.financial_pattern = re.compile(
            r"\b(?:EBITDA|quarterly earnings|balance sheet|cash flow statement|wire transfer|routing number|account number|profit margin|M&A|merger)\b",
            re.IGNORECASE
        )
        
        self.legal_pattern = re.compile(
            r"\b(?:confidential|nondisclosure|NDA|lawsuit|subpoena|settlement agreement|intellectual property|trade secret|patent pending|privileged and confidential)\b",
            re.IGNORECASE
        )
        
    def analyze(self, text: str) -> List[Dict[str, Any]]:
        findings = []
        
        # Financial - single pass with alternation
        fin_matches = [m.group(0) for m in self.financial_pattern.finditer(text)]
        if fin_matches:
            confidence = min(0.95, 0.5 + 0.1 * len(fin_matches))
            finding = {
                "category": "FINANCIAL_DATA",
                "confidence": confidence,
                "detector_source": "KEYWORD",
                "evidence": f"Matched keywords: {', '.join(fin_matches[:3])}"
            }
            finding["family"] = get_family("FINANCIAL_DATA")
            findings.append(finding)
            
        # Legal - single pass with alternation
        leg_matches = [m.group(0) for m in self.legal_pattern.finditer(text)]
        if leg_matches:
            confidence = min(0.95, 0.5 + 0.1 * len(leg_matches))
            finding = {
                "category": "LEGAL_DATA",
                "confidence": confidence,
                "detector_source": "KEYWORD",
                "evidence": f"Matched keywords: {', '.join(leg_matches[:3])}"
            }
            finding["family"] = get_family("LEGAL_DATA")
            findings.append(finding)
            
        return findings

import re
from typing import List, Dict, Any

from ai_engine.families import get_family

class SourceCodeDetector:
    def __init__(self):
        # Precompiled alternation pattern for performance
        self.code_pattern = re.compile(
            r"(?:"
            r"\bdef\s+[a-zA-Z_][a-zA-Z0-9_]*\s*\("
            r"|\bclass\s+[a-zA-Z_][a-zA-Z0-9_]*\s*:"
            r"|\bimport\s+[a-zA-Z0-9_\.]+"
            r"|\bfrom\s+[a-zA-Z0-9_\.]+\s+import\s+"
            r"|\bpublic\s+class\s+[a-zA-Z_]"
            r"|\bSystem\.out\.println"
            r"|\bconsole\.log\s*\("
            r"|\bconst\s+[a-zA-Z_]+\s*=\s*"
            r"|\bfunction\s+[a-zA-Z_]+\s*\("
            r"|\bvar\s+[a-zA-Z_]+\s*="
            r")",
            re.MULTILINE
        )
        
    def analyze(self, text: str) -> List[Dict[str, Any]]:
        findings = []
        matches = list(self.code_pattern.finditer(text))
        match_count = len(matches)
        
        if match_count > 0:
            # Confidence tiered: 1 match = low, 2 = med, 3+ = high
            confidence = 0.5 if match_count == 1 else 0.7 if match_count == 2 else 0.95
            
            matched_patterns = [m.group(0) for m in matches[:3]]
            finding = {
                "category": "SOURCE_CODE",
                "confidence": confidence,
                "detector_source": "HEURISTIC",
                "evidence": f"Matched patterns: {', '.join(matched_patterns)}"
            }
            finding["family"] = get_family("SOURCE_CODE")
            findings.append(finding)
            
        return findings

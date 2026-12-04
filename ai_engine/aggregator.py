import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class RiskAggregator:
    def __init__(self, boost_amount: float = 0.15, max_score: float = 1.0):
        self.boost_amount = boost_amount
        self.max_score = max_score

    def deduplicate_and_score(
        self,
        findings: List[Dict[str, Any]],
        weights: Optional[Dict[str, Any]] = None,
    ) -> Tuple[float, Dict[str, Any]]:
        """
        Takes a raw list of findings, groups them by category, and applies an
        agreement boost. ``weights`` can override the boost/max values from the
        governance settings page.
        """
        weights = weights or {}
        boost_amount = float(weights.get("boost_amount", self.boost_amount))
        max_score = float(weights.get("max_score", self.max_score))

        # SAFE is an informational label, not a risk category.
        risk_findings = [
            finding
            for finding in findings
            if finding.get("category", "").upper() != "SAFE"
        ]

        if not risk_findings:
            return 0.0, {
                "logic": "no_findings",
                "final_score": 0.0,
                "categories": {},
                "driving_category": None,
            }

        categories: Dict[str, List[Dict[str, Any]]] = {}
        for finding in risk_findings:
            category = finding.get("category", "UNKNOWN")
            categories.setdefault(category, []).append(finding)

        breakdown = {
            "logic": "max_severity_with_agreement_boost",
            "boost_amount": boost_amount,
            "max_score": max_score,
            "categories": {},
            "final_score": 0.0,
            "driving_category": None,
        }

        overall_max = 0.0
        driving_cat = None

        for category, category_findings in categories.items():
            max_conf = max(
                [float(f.get("confidence", 0.0)) for f in category_findings],
                default=0.0,
            )
            unique_sources = {
                f.get("detector_source", "UNKNOWN") for f in category_findings
            }

            agreement_count = max(0, len(unique_sources) - 1)
            boost = agreement_count * boost_amount
            adjusted_score = min(max_conf + boost, max_score)

            breakdown["categories"][category] = {
                "base_confidence": max_conf,
                "independent_sources": sorted(unique_sources),
                "agreement_boost_applied": boost,
                "adjusted_score": adjusted_score,
            }

            if adjusted_score > overall_max:
                overall_max = adjusted_score
                driving_cat = category

        breakdown["final_score"] = overall_max
        breakdown["driving_category"] = driving_cat
        return overall_max, breakdown

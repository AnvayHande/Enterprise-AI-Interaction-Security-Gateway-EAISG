from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import NlpEngineProvider
from typing import List, Dict, Any, Optional

from ai_engine.families import get_family

# Entity types disabled because they generate excessive false positives on
# technical/academic/administrative content (dates, days, holidays, locations,
# programming languages, etc.) while adding little real PII detection value.
# The SpacyRecognizer handles DATE_TIME/LOCATION/NRP/PERSON together, so we
# filter results by entity type instead of removing recognizers from the
# registry (which is unreliable for shared recognizers).
# Default: disable low-value entities, but enable PHONE_NUMBER and EMAIL_ADDRESS
_DEFAULT_DISABLED_ENTITIES = {
    "DATE_TIME",        # dates, days, academic terms, years — not confidential
    "LOCATION",         # places, algorithm terms — not reliably PII
    "NRP",              # nationalities, programming languages — not reliably PII
    "URL",              # short dot-separated strings like "B.Tech" — not reliably PII
}

# PERSON entity values that Presidio commonly mislabels as people but are
# actually titles, holidays, festivals, or generic terms — not confidential.
# Use exact whole-value matching (case-insensitive), not substring matching.
_DISABLED_PERSON_VALUES = {
    "dean", "professor", "mr", "mrs", "ms", "dr", "sir", "madam",
    "christmas", "diwali", "holi", "eid", "vijaya dashami", "dussehra",
    "anant chaturdashi", "gurunanak jayanti", "mahatma gandhi jayanti",
    "ganesh chaturthi", "gauri pujan", "shri ganesh chaturthi",
    "mid-semester", "commencement",
    # Generic role/title terms that Presidio misclassifies as names
    "candidate", "applicant", "employee", "student", "author", "user",
    "manager", "director", "engineer", "developer", "analyst", "consultant",
    "administrator", "coordinator", "specialist", "representative", "associate",
    "assistant", "executive", "officer", "lead", "head", "chief", "president",
    "vice", "senior", "junior", "principal", "staff", "team", "member",
    "client", "customer", "partner", "vendor", "supplier", "contractor",
    "recruiter", "hiring", "interviewer", "reviewer", "approver", "owner",
    "creator", "editor", "contributor", "collaborator", "participant",
    "attendee", "speaker", "presenter", "organizer", "host", "guest",
}

# Default per-entity confidence thresholds (can be overridden via config)
_DEFAULT_ENTITY_THRESHOLDS = {
    "PERSON": 0.85,
    "EMAIL_ADDRESS": 0.7,
    "PHONE_NUMBER": 0.7,
    "US_SSN": 0.9,
    "US_DRIVER_LICENSE": 0.8,
    "CREDIT_CARD": 0.85,
    "US_BANK_NUMBER": 0.8,
    "US_PASSPORT": 0.85,
    "US_ITIN": 0.85,
    "MEDICAL_LICENSE": 0.8,
    "DATE_TIME": 0.8,
    "LOCATION": 0.8,
    "NRP": 0.8,
    "URL": 0.8,
    "IP_ADDRESS": 0.8,
    "MAC_ADDRESS": 0.8,
}


class PresidioPIIDetector:
    def __init__(
        self,
        locales: List[str] = ["en"],
        disabled_entities: Optional[set] = None,
        entity_thresholds: Optional[Dict[str, float]] = None,
    ):
        self.locales = locales
        # Allow customization of disabled entities and thresholds
        self.disabled_entities = disabled_entities if disabled_entities is not None else _DEFAULT_DISABLED_ENTITIES
        self.entity_thresholds = entity_thresholds if entity_thresholds is not None else _DEFAULT_ENTITY_THRESHOLDS

        # Setting up the analyzer engine with proper NLP engine
        nlp_engine = NlpEngineProvider().create_engine()
        registry = RecognizerRegistry()
        registry.load_predefined_recognizers()

        # Example: Add custom context for US_SSN
        ssn_recognizer = registry.get_recognizers(language="en", entities=["US_SSN"])
        if ssn_recognizer:
            ssn_recognizer[0].context = ["social security", "ssn", "social"]

        self.analyzer = AnalyzerEngine(nlp_engine=nlp_engine, registry=registry)

    def analyze(self, text: str, min_confidence: float = 0.7) -> List[Dict[str, Any]]:
        findings = []
        for locale in self.locales:
            # Use the lowest threshold to let Presidio find all candidates,
            # then filter by per-entity thresholds
            results = self.analyzer.analyze(
                text=text,
                language=locale,
                score_threshold=min_confidence
            )
            for result in results:
                # Skip entity types that produce excessive false positives on
                # technical/academic/administrative content.
                if result.entity_type in self.disabled_entities:
                    continue
                # Skip PERSON matches that are actually titles/holidays/generic
                # terms rather than real people's names. Use EXACT matching.
                if result.entity_type == "PERSON":
                    person_value = text[result.start:result.end].strip().lower()
                    if person_value in _DISABLED_PERSON_VALUES:
                        continue
                # Apply per-entity threshold
                entity_threshold = self.entity_thresholds.get(result.entity_type, 0.7)
                if result.score < entity_threshold:
                    continue
                finding = {
                    "category": f"PII_{result.entity_type}",
                    "confidence": result.score,
                    "detector_source": "PRESIDIO",
                    "evidence": text[result.start:result.end],
                    "start_idx": result.start,
                    "end_idx": result.end
                }
                finding["family"] = get_family(f"PII_{result.entity_type}")
                findings.append(finding)
        return findings

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import NlpEngineProvider
from typing import List, Dict, Any

# Entity types disabled because they generate excessive false positives on
# technical/academic/administrative content (dates, days, holidays, locations,
# programming languages, etc.) while adding little real PII detection value.
# The SpacyRecognizer handles DATE_TIME/LOCATION/NRP/PERSON together, so we
# filter results by entity type instead of removing recognizers from the
# registry (which is unreliable for shared recognizers).
_DISABLED_ENTITIES = {
    "DATE_TIME",        # dates, days, academic terms, years — not confidential
    "LOCATION",         # places, algorithm terms — not reliably PII
    "NRP",              # nationalities, programming languages — not reliably PII
    "URL",              # short dot-separated strings like "B.Tech" — not reliably PII
    "EMAIL_ADDRESS",    # often user's own contact info in resumes/docs — not confidential in this context
    "PHONE_NUMBER",     # often user's own contact info — not confidential in this context
}

# PERSON entity values that Presidio commonly mislabels as people but are
# actually titles, holidays, festivals, or generic terms — not confidential.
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


class PresidioPIIDetector:
    def __init__(self, locales: List[str] = ["en"]):
        self.locales = locales

        # Setting up the analyzer engine with proper NLP engine
        nlp_engine = NlpEngineProvider().create_engine()
        registry = RecognizerRegistry()
        registry.load_predefined_recognizers()

        # Example: Add custom context for US_SSN
        ssn_recognizer = registry.get_recognizers(language="en", entities=["US_SSN"])
        if ssn_recognizer:
            ssn_recognizer[0].context = ["social security", "ssn", "social"]

        self.analyzer = AnalyzerEngine(nlp_engine=nlp_engine, registry=registry)

    def analyze(self, text: str, min_confidence: float = 0.9) -> List[Dict[str, Any]]:
        findings = []
        for locale in self.locales:
            results = self.analyzer.analyze(
                text=text,
                language=locale,
                score_threshold=min_confidence
            )
            for result in results:
                # Skip entity types that produce excessive false positives on
                # technical/academic/administrative content.
                if result.entity_type in _DISABLED_ENTITIES:
                    continue
                # Skip PERSON matches that are actually titles/holidays/generic
                # terms rather than real people's names.
                if result.entity_type == "PERSON":
                    person_value = text[result.start:result.end].strip().lower()
                    if any(
                        excluded in person_value or person_value in excluded
                        for excluded in _DISABLED_PERSON_VALUES
                    ):
                        continue
                findings.append({
                    "category": f"PII_{result.entity_type}",
                    "confidence": result.score,
                    "detector_source": "PRESIDIO",
                    "evidence": text[result.start:result.end],
                    "start_idx": result.start,
                    "end_idx": result.end
                })
        return findings

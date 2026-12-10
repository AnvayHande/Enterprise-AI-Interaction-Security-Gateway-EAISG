import hashlib
import os
import joblib
import logging
from typing import List, Dict, Any

from ai_engine.families import get_family

logger = logging.getLogger(__name__)

# Expected SHA-256 hash of the model file (set after training)
MODEL_SHA256 = os.getenv("ML_MODEL_SHA256", "")

class MLClassifier:
    def __init__(self):
        self.model_path = os.path.join(os.path.dirname(__file__), 'models', 'baseline_model.joblib')
        self.pipeline = None
        self.is_available = False
        
        if os.path.exists(self.model_path):
            # Verify model integrity
            if MODEL_SHA256:
                try:
                    with open(self.model_path, "rb") as f:
                        file_hash = hashlib.sha256(f.read()).hexdigest()
                    if file_hash != MODEL_SHA256:
                        logger.error(f"ML model hash mismatch! Expected {MODEL_SHA256}, got {file_hash}. Model may be tampered.")
                        self.pipeline = None
                        self.is_available = False
                        return
                except Exception as e:
                    logger.error(f"Failed to verify ML model hash: {e}")
                    self.pipeline = None
                    self.is_available = False
                    return
            
            try:
                self.pipeline = joblib.load(self.model_path)
                self.is_available = True
                self.classes = self.pipeline.classes_
            except Exception as e:
                logger.error(f"Failed to load ML model: {e}")
        else:
            logger.warning(f"ML model not found at {self.model_path}. Run ml/train.py first.")

    from core.cache import cached

    @cached("ml_classifier")
    def analyze(self, text: str) -> List[Dict[str, Any]]:
        if not self.is_available or not text.strip():
            return []
            
        findings = []
        try:
            # Predict probabilities
            probs = self.pipeline.predict_proba([text])[0]
            
            # Find the class with the highest probability
            max_prob_idx = probs.argmax()
            predicted_class = self.classes[max_prob_idx]
            confidence = probs[max_prob_idx]
            
            # Only report if it's not SAFE and confidence is reasonably high (> 0.6)
            if predicted_class != "SAFE" and confidence > 0.6:
                finding = {
                    "category": predicted_class, # Maps to FINANCIAL, LEGAL, etc.
                    "confidence": float(confidence),
                    "detector_source": "ML_BASELINE",
                    # Never persist raw prompt text as evidence.
                    "evidence": f"ML classifier flagged this text as {predicted_class}.",
                }
                finding["family"] = get_family(predicted_class)
                findings.append(finding)
        except Exception as e:
            logger.error(f"Error during ML prediction: {e}")
            
        return findings

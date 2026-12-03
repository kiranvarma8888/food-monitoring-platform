from pathlib import Path
from ultralytics import YOLO

class FreshnessClassifier:
    def __init__(self, model_path=None):
        if model_path is None:
            base_dir = Path(__file__).resolve().parent.parent.parent
            model_path = base_dir / "backend" / "models" / "best.pt"

        self.model_path = str(model_path)
        self.model = YOLO(self.model_path)

    def classify(self, image_path: str):
        """
        Classify freshness and food category of an image.
        Returns (class_id, class_name, confidence).
        """
        results = self.model.predict(source=image_path, verbose=False)
        result = results[0]

        if hasattr(result, 'probs') and result.probs is not None:
            class_id = int(result.probs.top1)
            confidence = float(result.probs.top1conf)
            class_name = self.model.names[class_id]
        else:
            class_id = 0
            confidence = 0.0
            class_name = "Unknown"

        return class_id, class_name, confidence

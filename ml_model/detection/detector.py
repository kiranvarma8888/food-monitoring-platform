from pathlib import Path
from ultralytics import YOLO

class FruitDetector:
    def __init__(self, model_path=None):
        if model_path is None:
            base_dir = Path(__file__).resolve().parent.parent.parent
            candidates = [
                base_dir / "fresh" / "Image Analysis & Freshness" / "yolov8n-seg.pt",
                base_dir / "backend" / "models" / "yolov8n-seg.pt",
                base_dir / "backend" / "models" / "yolov8n.pt",
                base_dir / "ml_model" / "weights" / "yolov8n-seg.pt"
            ]
            for p in candidates:
                if p.exists():
                    model_path = p
                    break
            if model_path is None:
                model_path = "yolov8n-seg.pt"

        self.model_path = str(model_path)
        self.model = YOLO(self.model_path)

    def detect(self, image_path: str):
        """
        Detect food items in an image using YOLOv8.
        Returns a list of detections sorted by confidence:
        [{'class_id': int, 'class_name': str, 'confidence': float, 'bbox': [x1, y1, x2, y2]}]
        """
        results = self.model.predict(source=image_path, conf=0.2, verbose=False)
        detections = []

        # COCO food class IDs: 46 (banana), 47 (apple), 48 (sandwich), 49 (orange),
        # 50 (broccoli), 51 (carrot), 52 (hot dog), 53 (pizza), 54 (donut), 55 (cake)
        food_class_ids = {46, 47, 48, 49, 50, 51, 52, 53, 54, 55}

        if results and len(results) > 0:
            result = results[0]
            if hasattr(result, 'boxes') and result.boxes is not None and len(result.boxes) > 0:
                for box in result.boxes:
                    coords = box.xyxy[0].tolist()
                    x1, y1, x2, y2 = [round(c, 2) for c in coords]
                    cls = int(box.cls[0])
                    conf = float(box.conf[0])
                    class_name = self.model.names.get(cls, f"Class_{cls}")
                    detections.append({
                        "class_id": cls,
                        "class_name": class_name,
                        "confidence": round(conf, 4),
                        "bbox": [x1, y1, x2, y2],
                        "is_food": cls in food_class_ids
                    })

        # Prioritize food detections if any are found, otherwise sort by confidence
        food_dets = [d for d in detections if d["is_food"]]
        if food_dets:
            food_dets.sort(key=lambda d: d["confidence"], reverse=True)
            return food_dets

        detections.sort(key=lambda d: d["confidence"], reverse=True)
        return detections

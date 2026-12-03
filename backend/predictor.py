import os
import tempfile
import uuid
from pathlib import Path
from typing import Optional

# Ensure Ultralytics config writes to a writable workspace cache location in restricted environments
_ULTRA_DIR = Path(__file__).resolve().parent.parent / "ml_model" / ".ultralytics"
_ULTRA_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("YOLO_CONFIG_DIR", str(_ULTRA_DIR))

import cv2
import numpy as np

from ml_model.detection.detector import FruitDetector
from ml_model.segmentation.sam_segment import FruitSegmenter
from ml_model.classification.classifier import FreshnessClassifier
from ml_model.rotten_detection.rotten_detector import RottenSpotDetector

# Output paths
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "ml_model" / "outputs"
ROTTEN_DIR = OUTPUT_DIR / "rotten"
SEGMENTED_DIR = OUTPUT_DIR / "segmented"

ROTTEN_DIR.mkdir(parents=True, exist_ok=True)
SEGMENTED_DIR.mkdir(parents=True, exist_ok=True)

# Lazy/singleton initialization of pipeline models
_fruit_detector = None
_sam_segmenter = None
_freshness_classifier = None
_rotten_detector = None

_LABEL_NORMALIZATION = {
    "Capciscum": "Capsicum",
    "Bittergroud": "Bittergourd",
    "Okara": "Okra",
}


def get_fruit_detector():
    global _fruit_detector
    if _fruit_detector is None:
        _fruit_detector = FruitDetector()
    return _fruit_detector


def get_sam_segmenter():
    global _sam_segmenter
    if _sam_segmenter is None:
        _sam_segmenter = FruitSegmenter()
    return _sam_segmenter


def get_freshness_classifier():
    global _freshness_classifier
    if _freshness_classifier is None:
        _freshness_classifier = FreshnessClassifier()
    return _freshness_classifier


def get_rotten_detector():
    global _rotten_detector
    if _rotten_detector is None:
        _rotten_detector = RottenSpotDetector()
    return _rotten_detector


def predict_image(image_path: str, artifact_id: Optional[str] = None):
    """
    Complete ML Pipeline:
    1. YOLO Fruit Detection (isolates fruit bounding box)
    2. SAM2 Fruit Segmentation (segments fruit using detection bbox)
    3. 26-Class Freshness Classification (identifies food category & freshness state)
    4. Rotten Spot Detection (identifies rotten spots and percentage on segmented fruit)
    5. Save unique per-prediction output artifacts & return result dict
    """
    image_p = Path(image_path)
    if not image_p.exists():
        raise FileNotFoundError(f"Image not found at {image_path}")

    img_bgr = cv2.imread(str(image_p))
    if img_bgr is None:
        raise ValueError(f"Could not decode image at {image_path}")
    h, w, _ = img_bgr.shape

    artifact_token = artifact_id or uuid.uuid4().hex

    # ---------------------------------------------------------
    # 1. YOLO Fruit Detection
    # ---------------------------------------------------------
    detector = get_fruit_detector()
    detections = detector.detect(str(image_p))

    if detections:
        top_box = detections[0]["bbox"]
        bbox = [top_box[0], top_box[1], top_box[2], top_box[3]]
    else:
        bbox = [0, 0, w, h]

    # ---------------------------------------------------------
    # 2. SAM2 Fruit Segmentation
    # ---------------------------------------------------------
    segmenter = get_sam_segmenter()
    _img_rgb, fruit_mask = segmenter.segment(str(image_p), bbox)

    mask_u8 = (fruit_mask.astype(np.uint8)) * 255
    segmented_fruit = cv2.bitwise_and(img_bgr, img_bgr, mask=mask_u8)

    seg_output_path = SEGMENTED_DIR / f"{artifact_token}_segmented.png"
    cv2.imwrite(str(seg_output_path), segmented_fruit)

    # ---------------------------------------------------------
    # 3. Freshness Classification (26-Class Model)
    # ---------------------------------------------------------
    classifier = get_freshness_classifier()
    _class_id, class_name, raw_conf = classifier.classify(str(image_p))

    class_name_clean = class_name.strip()
    if class_name_clean.lower().startswith("fresh"):
        freshness_status = "Fresh"
    elif class_name_clean.lower().startswith("rotten"):
        freshness_status = "Spoiled"
    else:
        freshness_status = "Fresh"

    food_category = class_name_clean
    for prefix in ("Fresh", "Rotten", "fresh", "rotten"):
        if food_category.startswith(prefix):
            food_category = food_category[len(prefix):]
            break

    food_category = _LABEL_NORMALIZATION.get(food_category, food_category) or "Fruit"

    # ---------------------------------------------------------
    # 4. Rotten Spot Detection
    # ---------------------------------------------------------
    rotten_detector = get_rotten_detector()
    annotated_img, rotten_mask, rotten_area_percent, rotten_regions = rotten_detector.detect(segmented_fruit)

    rotten_output_path = None
    rotten_mask_path = None

    if freshness_status == "Spoiled" or rotten_regions > 0 or rotten_area_percent > 0.5:
        if rotten_area_percent > 3.0:
            freshness_status = "Spoiled"

        out_img_path = ROTTEN_DIR / f"{artifact_token}_rotten.png"
        out_mask_path = ROTTEN_DIR / f"{artifact_token}_rotten_mask.png"

        cv2.imwrite(str(out_img_path), annotated_img)
        cv2.imwrite(str(out_mask_path), rotten_mask)

        rotten_output_path = str(out_img_path)
        rotten_mask_path = str(out_mask_path)
    else:
        rotten_regions = 0
        rotten_area_percent = 0.0

    return {
        "food_category": food_category,
        "freshness_status": freshness_status,
        "confidence": round(float(raw_conf), 4),
        "rotten_regions": int(rotten_regions),
        "rotten_area_percent": round(float(rotten_area_percent), 2),
        "rotten_output_path": rotten_output_path,
        "rotten_mask_path": rotten_mask_path,
        "segmented_output_path": str(seg_output_path),
    }

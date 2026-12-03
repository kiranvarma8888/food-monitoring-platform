import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2
import numpy as np

from ml_model.segmentation.sam_segment import FruitSegmenter
from ml_model.rotten_detection.rotten_detector import RottenSpotDetector

BASE_DIR = Path(__file__).resolve().parent.parent
IMAGE_PATH = BASE_DIR / "test_samples" / "images_apple.jpg"
if not IMAGE_PATH.exists():
    IMAGE_PATH = PROJECT_ROOT / "fresh" / "Image Analysis & Freshness" / "AI_Prediction_Result.jpg"

OUTPUT_PATH = BASE_DIR / "debug_full_rotten_result.jpg"
SEGMENTED_PATH = BASE_DIR / "debug_segmented_fruit.jpg"
MASK_PATH = BASE_DIR / "debug_sam_mask.png"

BBOX = [197.47, 81.225, 494.45, 368.51]

print("Loading SAM2...")
segmenter = FruitSegmenter()

print("Loading rotten detector...")
detector = RottenSpotDetector()

print("Segmenting fruit...")
image_rgb, fruit_mask = segmenter.segment(
    str(IMAGE_PATH),
    BBOX
)

# RGB -> BGR
image_bgr = cv2.cvtColor(
    image_rgb,
    cv2.COLOR_RGB2BGR
)

# SAM2 mask
mask = (
    fruit_mask.astype(np.uint8) * 255
)

# Save mask
cv2.imwrite(
    str(MASK_PATH),
    mask
)

# Create segmented fruit
segmented_fruit = cv2.bitwise_and(
    image_bgr,
    image_bgr,
    mask=mask
)

# Save segmented fruit
cv2.imwrite(
    str(SEGMENTED_PATH),
    segmented_fruit
)

print("Saved segmented fruit:")
print(SEGMENTED_PATH)

print("Detecting rotten regions...")
(
    annotated,
    rotten_mask,
    rotten_percentage,
    rotten_regions
) = detector.detect(
    segmented_fruit
)

cv2.imwrite(
    str(OUTPUT_PATH),
    annotated
)

cv2.imwrite(
    str(BASE_DIR / "debug_rotten_mask.png"),
    rotten_mask
)

print()
print("================================")
print("RESULT")
print("================================")
print(f"Rotten Percentage : {rotten_percentage:.2f}%")
print(f"Rotten Regions    : {rotten_regions}")
print(f"Output Image      : {OUTPUT_PATH}")
print("================================")

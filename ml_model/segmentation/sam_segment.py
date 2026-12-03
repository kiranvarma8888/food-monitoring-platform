import numpy as np
from PIL import Image
from pathlib import Path

class FruitSegmenter:
    def __init__(self, checkpoint=None, config=None):
        base_dir = Path(__file__).resolve().parent.parent
        self.checkpoint = checkpoint or (base_dir / "weights" / "sam2.1_hiera_small.pt")
        self.sam_model = None

        try:
            from ultralytics import SAM
            if Path(self.checkpoint).exists():
                try:
                    self.sam_model = SAM(str(self.checkpoint))
                    print("FruitSegmenter initialized with custom SAM model:", self.checkpoint)
                except Exception:
                    self.sam_model = SAM("sam2.1_s.pt")
                    print("FruitSegmenter initialized with Ultralytics SAM2 small model")
            else:
                self.sam_model = SAM("sam2.1_s.pt")
                print("FruitSegmenter initialized with Ultralytics SAM2 small model")
        except Exception as e:
            print("FruitSegmenter SAM load warning:", e)

    def segment(self, image_path: str, bbox: list = None):
        """
        Segment the fruit image given a bounding box [x1, y1, x2, y2].
        Returns (image_np, mask_binary_bool).
        """
        with Image.open(image_path) as img:
            img_rgb = img.convert("RGB")
            img_np = np.array(img_rgb)

        h, w, _ = img_np.shape

        if bbox is None:
            bbox = [0, 0, w, h]

        mask = None
        if self.sam_model is not None:
            try:
                results = self.sam_model.predict(source=image_path, bboxes=[bbox], verbose=False)
                if results and results[0].masks is not None:
                    mask_data = results[0].masks.data[0].cpu().numpy()
                    if mask_data.shape != (h, w):
                        mask_img = Image.fromarray((mask_data * 255).astype(np.uint8))
                        mask_img = mask_img.resize((w, h), Image.NEAREST)
                        mask = np.array(mask_img) > 127
                    else:
                        mask = mask_data > 0.5
            except Exception as e:
                print("SAM segmentation predict exception, using bounding box mask fallback:", e)

        if mask is None:
            mask = np.zeros((h, w), dtype=bool)
            x1, y1, x2, y2 = map(int, bbox)
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w, x2), min(h, y2)
            mask[y1:y2, x1:x2] = True

        return img_np, mask

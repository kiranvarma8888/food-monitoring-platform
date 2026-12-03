from pathlib import Path
import joblib
import pandas as pd

class ShelfLifePredictor:
    """
    Predict remaining shelf life in days based on 29 food & storage input features.
    """
    def __init__(self, model_path=None):
        base_dir = Path(__file__).resolve().parent.parent
        self.model_path = model_path or (base_dir / "weights" / "shelf_life_model.joblib")
        self.categorical_features = ['Food_Type', 'Variety']
        self.model = None

        if Path(self.model_path).exists():
            try:
                self.model = joblib.load(str(self.model_path))
                print("ShelfLifePredictor loaded model from:", self.model_path)
            except Exception as e:
                print("ShelfLifePredictor joblib load error:", e)

    def predict(self, data: dict) -> float:
        """
        Predict remaining shelf life in days.
        """
        if self.model is not None:
            try:
                df = pd.DataFrame([data])
                for col in self.categorical_features:
                    if col in df.columns:
                        df[col] = df[col].astype(str)
                prediction = float(self.model.predict(df)[0])
                return max(0.0, prediction)
            except Exception as e:
                print("ShelfLifePredictor inference error, using domain model fallback:", e)

        # Domain knowledge shelf-life model fallback
        # Base shelf life according to food type (in days at optimal 4°C)
        food_type = str(data.get("Food_Type", "Fruits")).strip().capitalize()
        base_shelf_life_map = {
            "Apple": 14.0,
            "Banana": 7.0,
            "Orange": 14.0,
            "Mango": 8.0,
            "Strawberry": 4.0,
            "Tomato": 7.0,
            "Potato": 30.0,
            "Carrot": 21.0,
            "Cucumber": 7.0,
            "Bellpepper": 10.0,
            "Capsicum": 10.0,
            "Fruits": 10.0,
            "Vegetables": 10.0,
            "Dairy Products": 12.0,
            "Meat & Poultry": 4.0,
            "Seafood": 3.0,
            "Bakery Products": 5.0,
            "Packaged Foods": 30.0
        }
        base_days = base_shelf_life_map.get(food_type, 10.0)

        # Freshness score factor (0 to 1)
        freshness_score = float(data.get("Freshness_Score", 80.0))
        freshness_factor = max(0.0, min(1.0, freshness_score / 100.0))

        # Temperature penalty: optimal temperature ~4°C. Above 4°C accelerates decay Q10 rule (~2x rate per 10°C)
        temp_c = float(data.get("Storage_Temperature_C", 4.0))
        temp_diff = max(0.0, temp_c - 4.0)
        temp_factor = max(0.2, 1.0 - (temp_diff * 0.05))

        # Spoilage score factor
        spoilage_score = float(data.get("Spoilage_Score", 0.0))
        spoilage_factor = max(0.1, 1.0 - (spoilage_score / 100.0))

        # Mold / Rot penalty
        mold = int(data.get("Mold_Present", 0))
        rot = int(data.get("Rot", 0))
        disease_penalty = 0.2 if (mold or rot) else 1.0

        estimated_days = base_days * freshness_factor * temp_factor * spoilage_factor * disease_penalty
        return round(max(0.0, float(estimated_days)), 2)

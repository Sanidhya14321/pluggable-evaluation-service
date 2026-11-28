"""Model wrapper classes stored inside model.joblib. They live in their own module (never run
as __main__), so a pickle written by `python -m ml_target.train` loads in the service too."""

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV

from ml_target.data import MISSING


class OrdinalCategories:
    """HGB with native categoricals: an ordinal encoding fixed on train, unknown → "missing"."""

    def __init__(self, cats: list[str]):
        self.cats = cats
        self.levels: dict[str, list[str]] = {}

    def encode(self, x: pd.DataFrame) -> pd.DataFrame:
        x = x.copy()
        for c in self.cats:
            levels = self.levels[c]
            known = x[c].where(x[c].isin(levels), MISSING)
            x[c] = pd.Categorical(known, categories=levels)
        return x


class GBMPipeline:
    """Encoder + calibrated HGB. predict_proba takes raw feature frames."""

    def __init__(self, enc: OrdinalCategories, calibrated: CalibratedClassifierCV):
        self.enc, self.calibrated = enc, calibrated

    def predict_proba(self, x: pd.DataFrame) -> np.ndarray:
        return self.calibrated.predict_proba(self.enc.encode(x))

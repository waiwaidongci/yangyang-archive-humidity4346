"""Group humidity buffers probabilistically so mixed responses stay visible."""
import numpy as np
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import StandardScaler

from src.domain.numeric import matrix, number


FIELDS = ["rise_delta", "decay_hours", "temp_c"]


def evaluate(rows, params):
    data = matrix(rows, FIELDS)
    if len(np.unique(data, axis=0)) < params.components:
        raise ValueError("The mixture needs at least one distinct observation per component.")
    scale = StandardScaler().fit(data)
    standardized = scale.transform(data)
    model = GaussianMixture(n_components=params.components, reg_covar=1e-4, n_init=3, random_state=37).fit(standardized)
    probabilities = model.predict_proba(standardized)
    groups = probabilities.argmax(axis=1)
    confidence = probabilities.max(axis=1)
    ambiguity = confidence < 0.8
    centers = scale.inverse_transform(model.means_)
    return {
        "metrics": {"ambiguous_fraction": number(ambiguity.mean()), "bic": number(model.bic(standardized))},
        "diagnostics": {
            "components": [
                {"component": i, "center": dict(zip(FIELDS, map(number, center))), "weight": number(weight)}
                for i, (center, weight) in enumerate(zip(centers, model.weights_))
            ],
            "posterior_threshold": 0.8,
        },
        "records": [
            {"id": row["id"], "component": int(group), "component_probability": number(score), "review": bool(check)}
            for row, group, score, check in zip(rows, groups, confidence, ambiguity)
        ],
    }

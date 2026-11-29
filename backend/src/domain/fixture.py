"""Generate the deterministic synthetic observation batch."""
import numpy as np


def observation(i, rng):
    group = i % 2
    if i % 19 == 0:
        return {"rise_delta": rng.normal(13, 0.7), "decay_hours": rng.normal(25, 1.2),
                "temp_c": rng.normal(21, 1.5)}
    return {"rise_delta": max(0, rng.normal((8.5, 17.5)[group], 2.4)), "decay_hours": max(0, rng.normal((35, 15)[group], 4.65)),
            "temp_c": rng.normal(21, 1.5)}


def sample_rows():
    rng = np.random.default_rng(567)
    rows = []
    for i in range(180):
        measurements = observation(i, rng)
        values = {key: value.item() if isinstance(value, np.generic) else value for key, value in measurements.items()}
        rows.append({"id": f"archive-{i + 1:03d}", **values})
    return rows

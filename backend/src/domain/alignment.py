"""Match group labels between two versions of the same observation batch.

The refit may renumber its mixture components arbitrarily: component 1 of the
new version can be component 0 of the previous one.  Handlers must not see
that as a reclassification, so the two label spaces are aligned by a maximum
weight one-to-one assignment.  Each pair is weighted by the number of
specimens that would keep their published group, which is exactly the
quantity the handoff rule asks us to maximise.
"""
import numpy as np
from scipy.optimize import linear_sum_assignment


def align(published, components, component_count):
    """Return ``new component -> published group label``.

    ``published`` maps specimen id to the group label it currently carries in
    the published version.  ``components`` maps specimen id to the component
    index the refit produced.  An empty ``published`` set means this is the
    first publication, so component indices are used verbatim.
    """
    if component_count < 1:
        raise ValueError("A mixture needs at least one component.")
    if not published:
        return {component: component for component in range(component_count)}

    old_labels = sorted(set(published.values()))
    index = {label: position for position, label in enumerate(old_labels)}
    weights = np.zeros((len(old_labels), component_count), dtype=np.int64)
    for specimen_id, component in components.items():
        label = published.get(specimen_id)
        if label is not None and 0 <= component < component_count:
            weights[index[label], component] += 1

    rows, columns = linear_sum_assignment(-weights)
    mapping = {}
    taken = set()
    for row, column in zip(rows, columns):
        label = old_labels[int(row)]
        mapping[int(column)] = label
        taken.add(label)

    # Components that could not be matched one-to-one are genuinely new
    # groups.  Give them fresh labels so they never alias an existing group.
    next_label = max(old_labels) + 1
    for component in range(component_count):
        if component in mapping:
            continue
        while next_label in taken:
            next_label += 1
        mapping[component] = next_label
        taken.add(next_label)
    return mapping

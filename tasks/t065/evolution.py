"""Search small cap factors, then take their Cartesian product.

A zero-sum triple in a cap factor has three equal entries: exactly two
equal entries would force the third equal in characteristic three.
Thus a Cartesian product of two caps is a cap.
"""

from itertools import product
import os
import random
import time

from tasks.t065.init_program import run_code as initial_program


def _factor_search(dimension, initial, rng, deadline, trial_limit=20000):
    points = list(product(range(3), repeat=dimension))
    index = {point: i for i, point in enumerate(points)}
    third = [[index[tuple((-x-y) % 3 for x, y in zip(a, b))]
              for b in points] for a in points]

    def repair(selected):
        blocked = set(selected)
        for i, a in enumerate(selected):
            for b in selected[:i]:
                blocked.add(third[a][b])
        order = list(range(len(points)))
        rng.shuffle(order)
        for candidate in order:
            if candidate not in blocked:
                for old in selected:
                    blocked.add(third[candidate][old])
                selected.append(candidate)
                blocked.add(candidate)
        return selected

    best = repair([index[tuple(point)] for point in initial])
    current = best[:]
    trials = 0
    for trial in range(trial_limit):
        if deadline is not None and time.monotonic() >= deadline:
            break
        remove = rng.randint(2, min(10, len(current)))
        candidate = repair(rng.sample(current, len(current) - remove))
        if len(candidate) >= len(current) or rng.random() < .03:
            current = candidate
        if len(candidate) > len(best):
            best = candidate[:]
        if trial % 100 == 99:
            current = best[:]
        trials += 1
    return [points[i] for i in best], trials


def run_code():
    if os.environ.get('MATHBENCH_CONFIG_ID', 'T065-C01') != 'T065-C01':
        raise ValueError('unsupported configuration')
    seed = int(os.environ.get('MATHBENCH_SEED', '0'))
    rng = random.Random(seed)
    seconds_text = os.environ.get('MATHBENCH_SEARCH_SECONDS')
    seconds = float(seconds_text) if seconds_text else None
    if seconds is not None and seconds <= 0:
        return initial_program()
    initial = initial_program()['points']
    factors, trials = [], []
    for start, end in ((0, 3), (3, 7)):
        projection = sorted({tuple(point[start:end]) for point in initial})
        deadline = time.monotonic() + seconds / 2 if seconds else None
        factor, count = _factor_search(end-start, projection, rng, deadline)
        factors.append(factor)
        trials.append(count)
    return {'points': [list(a+b) for a in factors[0] for b in factors[1]],
            'search_metadata': {'algorithm': 'small-factor cap deletion/repair and Cartesian product',
                                'seed': seed, 'factor_sizes': [len(f) for f in factors],
                                'factor_trials': trials, 'factor_trial_limit': 20000,
                                'wall_clock_cutoff_seconds': seconds_text,
                                'comparison_data_read': False}}

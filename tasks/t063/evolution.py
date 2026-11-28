"""Seeded destroy-and-repair search using exact AP-completion counts."""

import os
import random
import time

from tasks.t063.init_program import run_code as initial_program

N = 212


def _block_pair(a, b, blocked):
    for value in (2 * a - b, 2 * b - a):
        if 1 <= value <= N:
            blocked[value] = True
    if (a + b) % 2 == 0:
        blocked[(a + b) // 2] = True


def _repair(selected, rng):
    blocked = [False] * (N + 1)
    for i, a in enumerate(selected):
        blocked[a] = True
        for b in selected[:i]:
            _block_pair(a, b, blocked)
    order = list(range(1, N + 1))
    rng.shuffle(order)
    for value in order:
        if not blocked[value]:
            for old in selected:
                _block_pair(value, old, blocked)
            selected.append(value)
            blocked[value] = True
    return selected


def run_code():
    if os.environ.get('MATHBENCH_CONFIG_ID', 'T063-C01') != 'T063-C01':
        raise ValueError('unsupported configuration')
    seed = int(os.environ.get('MATHBENCH_SEED', '0'))
    rng = random.Random(seed)
    seconds = os.environ.get('MATHBENCH_SEARCH_SECONDS')
    if seconds is not None and float(seconds) <= 0:
        return initial_program()
    deadline = time.monotonic() + float(seconds) if seconds else None
    best = _repair(initial_program()['elements'], rng)
    current = best[:]
    trials = 0
    for trial in range(10000):
        if deadline is not None and time.monotonic() >= deadline:
            break
        removed = rng.randint(2, min(18, len(current)))
        kept = rng.sample(current, len(current) - removed)
        candidate = _repair(kept, rng)
        if len(candidate) >= len(current) or rng.random() < 0.01:
            current = candidate
        if len(candidate) > len(best):
            best = candidate[:]
        if trial % 200 == 199:
            current = best[:]
        trials += 1
    return {'elements': sorted(best), 'search_metadata': {
        'algorithm': 'random deletion and exact AP-completion greedy repair',
        'seed': seed, 'trials': trials, 'trial_limit': 10000,
        'wall_clock_cutoff_seconds': seconds, 'comparison_data_read': False}}

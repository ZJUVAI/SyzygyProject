"""Recursive Schur lifting followed by seeded suffix repair.

For a valid k-coloring C of [1,n], copy each old class to its translate
by 2*n+1 and give [n+1,2*n+1] a new color. Each resulting class is
sum-free: old/old sums cannot enter the high copy, old/high membership
reduces to the original constraint, and high/high sums leave the range.
"""

import os
import random
import time

from tasks.t067.init_program import run_code as initial_program


def _extend(colors, rng):
    masks = [0] * 6
    for number, color in enumerate(colors, 1):
        masks[color] |= 1 << number
    while True:
        number = len(colors) + 1
        allowed = []
        for color, mask in enumerate(masks):
            # Reflect the class through the new number. A common element
            # gives a forbidden pair, including two equal terms.
            members = mask
            valid = True
            while members:
                bit = members & -members
                x = bit.bit_length() - 1
                if x <= number // 2 and (mask >> (number - x)) & 1:
                    valid = False
                    break
                members ^= bit
            if valid:
                allowed.append(color)
        if not allowed:
            return colors
        color = rng.choice(allowed)
        colors.append(color)
        masks[color] |= 1 << number


def run_code():
    if os.environ.get('MATHBENCH_CONFIG_ID', 'T067-C01') != 'T067-C01':
        raise ValueError('unsupported configuration')
    seed = int(os.environ.get('MATHBENCH_SEED', '0'))
    rng = random.Random(seed)
    best = initial_program()['colors']
    seconds = os.environ.get('MATHBENCH_SEARCH_SECONDS')
    if seconds is not None and float(seconds) <= 0:
        return initial_program()
    for color in range(2, 6):
        n = len(best)
        best = best + [color] * (n + 1) + best
    lifted_length = len(best)
    deadline = time.monotonic() + float(seconds) if seconds else None
    trials = 0
    for trial in range(400):
        if deadline is not None and time.monotonic() >= deadline:
            break
        removed = rng.randint(1, min(100, len(best) // 2))
        candidate = _extend(best[:-removed], rng)
        trials += 1
        if len(candidate) > len(best):
            best = candidate
    return {'n': len(best), 'colors': best, 'search_metadata': {
        'algorithm': 'recursive sum-free interval lifting and random suffix repair',
        'seed': seed, 'lifted_length': lifted_length, 'repair_trials': trials,
        'trial_limit': 400, 'wall_clock_cutoff_seconds': seconds,
        'comparison_data_read': False}}

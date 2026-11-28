"""Run bounded breadth and depth search, keeping task-local replay evidence."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mathbench.evaluate import evaluate_candidate
from mathbench.registry import INITIAL_TASKS, load_config, resolve_task_id
from mathbench.replay import replay


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')
    temporary.replace(path)


def value(result):
    if result.get('validity') != 1:
        return None
    return Fraction(str(result.get('objective_value', result['objective'])))


def select_best(attempts, direction):
    valid = [a for a in attempts if value(a['result']) is not None]
    if not valid:
        return None
    choose = min if direction == 'minimize' else max
    return choose(valid, key=lambda a: value(a['result']))


def depth_order(states, round_number):
    """Visit improving tasks first, then rotate all other tasks without exclusion."""
    improved, others = [], []
    for task, state in states.items():
        best = select_best(state['attempts'], state['direction'])
        start = next((a for a in state['attempts'] if a['program'] == 'init_program.py'), None)
        gain = False
        if best and start and value(start['result']) is not None:
            a, b = value(best['result']), value(start['result'])
            gain = a < b if state['direction'] == 'minimize' else a > b
        (improved if gain else others).append(task)
    if others:
        offset = round_number % len(others)
        others = others[offset:] + others[:offset]
    return improved + others


@contextmanager
def controls(seconds, warm_start=None):
    keys = ('MATHBENCH_SEARCH_SECONDS', 'MATHBENCH_EVOLUTION_SECONDS', 'MATHBENCH_WARM_START')
    old = {key: os.environ.get(key) for key in keys}
    try:
        os.environ[keys[0]] = os.environ[keys[1]] = str(seconds)
        os.environ.pop(keys[2], None)
        if warm_start is not None:
            os.environ[keys[2]] = str(warm_start)
        yield
    finally:
        for key, previous in old.items():
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous


def attempt(task, state, folder, name, program, seed, seconds, warm_start=None):
    existing = next((a for a in state['attempts'] if a['name'] == name), None)
    if existing is not None:
        return
    source = ROOT / 'tasks' / task.lower() / program
    output = folder / name
    output.mkdir(parents=True, exist_ok=True)
    # Save the entry and hash all task source files. Imports still use the checkout.
    contents = source.read_bytes()
    (output / 'program.py').write_bytes(contents)
    hashes = {}
    for path in source.parent.iterdir():
        if path.suffix in ('.py', '.cpp', '.h', '.hpp') and path.name not in ('human.py', 'reference.py'):
            data = path.read_bytes()
            target = output / 'sources' / path.name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data)
            hashes[path.name] = hashlib.sha256(data).hexdigest()
    metadata = dict(name=name, program=program, seed=seed, seconds=seconds,
                    source_sha256=hashes, started_utc=datetime.now(timezone.utc).isoformat(),
                    warm_start=str(warm_start) if warm_start else None,
                    warm_start_sha256=hashlib.sha256(warm_start.read_bytes()).hexdigest() if warm_start else None)
    save(output / 'attempt.json', metadata)
    with controls(seconds, warm_start):
        result = evaluate_candidate(task, source, state['config_id'], strict=True,
                                    seed=seed, output_dir=output,
                                    generation_timeout=state['settings'].get('generation_seconds', 300),
                                    verification_timeout=state['settings'].get('verification_seconds', 60))
    metadata['result'] = result
    metadata['witness'] = str((output / 'solution.json').relative_to(ROOT)) if result['validity'] == 1 else None
    state['attempts'].append(metadata)
    save(folder / 'campaign.json', state)
    print(task, name, result.get('objective'), result.get('error', ''), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tasks', nargs='+', default=list(INITIAL_TASKS))
    parser.add_argument('--label', default=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S'))
    parser.add_argument('--breadth-seconds', type=float, default=5)
    parser.add_argument('--depth-seconds', type=float, default=30)
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--seeds', nargs='+', type=int, default=[0, 1])
    parser.add_argument('--cpu', type=int, help='Pin this campaign to one available CPU')
    parser.add_argument('--generation-seconds', type=float, default=300)
    parser.add_argument('--verification-seconds', type=float, default=60)
    args = parser.parse_args(argv)
    if not args.label or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in args.label):
        parser.error('label must contain only letters, digits, underscores, or hyphens')
    if not (0 < args.breadth_seconds <= 240 and 0 < args.depth_seconds <= 240) or args.rounds < 0:
        parser.error('budgets must be in (0, 240]; rounds must be nonnegative')
    if len(args.seeds) != len(set(args.seeds)):
        parser.error('seeds must be distinct')
    if not (0 < args.generation_seconds <= 300 and 0 < args.verification_seconds <= 60):
        parser.error('generation must be in (0, 300]; verification must be in (0, 60] seconds')
    if args.cpu is not None:
        if not hasattr(os, 'sched_getaffinity') or args.cpu not in os.sched_getaffinity(0):
            parser.error('requested CPU is unavailable')
        os.sched_setaffinity(0, {args.cpu})
    try:
        tasks = list(dict.fromkeys(resolve_task_id(t) for t in args.tasks))
    except ValueError as exc:
        parser.error(str(exc))
    states, folders = {}, {}
    settings = dict(breadth_seconds=args.breadth_seconds, depth_seconds=args.depth_seconds,
                    rounds=args.rounds, seeds=args.seeds, cpu=args.cpu,
                    generation_seconds=args.generation_seconds, verification_seconds=args.verification_seconds)
    for task in tasks:
        config = load_config(task)
        config_hash = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        folder = ROOT / 'tasks' / task.lower() / 'runs' / ('rsi_' + args.label)
        path = folder / 'campaign.json'
        state = json.loads(path.read_text()) if path.exists() else dict(
            task_id=task, config_id=config['id'], direction=config['direction'], settings=settings,
            config_sha256=config_hash,
            scope='AI-assisted local search. No security isolation, model generalization, or public record claim.',
            continuation='Only witnesses from this campaign may be supplied as warm starts.',
            python=sys.version, platform=platform.platform(), attempts=[])
        if (state['settings'] != settings or state['config_id'] != config['id']
                or state.get('config_sha256') != config_hash):
            parser.error('resume settings or configuration changed; use a new label')
        states[task], folders[task] = state, folder
    # Breadth covers every task before depth starts. Invalid attempts remain recorded.
    for task, state in states.items():
        for program in ('init_program.py', 'baseline.py'):
            attempt(task, state, folders[task], program[:-3], program, 0, args.breadth_seconds)
        for seed in args.seeds:
            attempt(task, state, folders[task], f'breadth_{seed}', 'evolution.py', seed, args.breadth_seconds)
    for round_number in range(args.rounds):
        for task in depth_order(states, round_number):
            state = states[task]
            best = select_best(state['attempts'], state['direction'])
            warm = ROOT / best['witness'] if best else None
            for index, seed in enumerate(args.seeds):
                # Alternate continuation with independent restarts to keep diversity.
                attempt(task, state, folders[task], f'depth_{round_number}_{seed}', 'evolution.py',
                        seed + (round_number + 1) * 1000003, args.depth_seconds,
                        warm if index % 2 == 0 else None)
    for task, state in states.items():
        best = select_best(state['attempts'], state['direction'])
        state['best'] = best['name'] if best else None
        if best:
            state['replay'] = replay(task, ROOT / best['witness'], state['config_id'], strict=True,
                                     output_dir=folders[task] / 'replay')
            state['status'] = 'pending_sol_review' if state['replay']['validity'] == 1 else 'replay_failed'
        else:
            state['status'] = 'no_valid_candidate'
        save(folders[task] / 'campaign.json', state)


if __name__ == '__main__':
    main()

"""Repeat a bounded search on every task, with task-local continuation evidence."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mathbench.registry import INITIAL_TASKS, load_config
from mathbench.replay import replay
from scripts.rsi import attempt, save, select_best, value


def prior_best(directory, direction):
    candidates = []
    for path in sorted((directory / 'runs').glob('rsi_astra*/**/result.json')):
        if any('replay' in part or part in ('main_review', 'review', 'sources', 'human') for part in path.parts):
            continue
        result = json.loads(path.read_text())
        witness = path.parent / 'solution.json'
        if result.get('strict') is True and value(result) is not None and witness.is_file():
            candidates.append(dict(result=result, witness=str(witness)))
    return select_best(candidates, direction)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', default='rsi_tune_20261117')
    parser.add_argument('--shard', type=int, default=0)
    parser.add_argument('--shards', type=int, default=1)
    parser.add_argument('--cpu', type=int, required=True)
    parser.add_argument('--seconds', type=float, nargs='+', default=[2, 4, 8])
    parser.add_argument('--generation-seconds', type=float, default=30)
    args = parser.parse_args()
    if not 0 <= args.shard < args.shards or any(not 0 < s <= 240 for s in args.seconds):
        parser.error('invalid shard or exploration budget')
    if not 0 < args.generation_seconds <= 300:
        parser.error('generation budget must be in (0, 300]')
    if not args.label or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in args.label):
        parser.error('invalid label')
    if args.cpu not in os.sched_getaffinity(0):
        parser.error('CPU unavailable')
    os.sched_setaffinity(0, {args.cpu})
    settings = dict(generation_seconds=args.generation_seconds, verification_seconds=60,
                    seconds=args.seconds, cpu=args.cpu)
    states = {}
    for task in INITIAL_TASKS[args.shard::args.shards]:
        directory = ROOT / 'tasks' / task.lower()
        folder = directory / 'runs' / args.label / 'breadth'
        config = load_config(task)
        path = folder / 'campaign.json'
        if path.exists():
            state = json.loads(path.read_text())
            if state['settings'] != settings or state['config'] != config:
                parser.error('resume configuration changed')
        else:
            state = dict(task_id=task, config_id=config['id'], config=config, direction=config['direction'],
                         settings=settings, attempts=[], prior=prior_best(directory, config['direction']),
                         scope='Local continuation from prior RSI witnesses only; no public record claim.')
        states[task] = (state, folder)
    for round_number, seconds in enumerate(args.seconds):
        for task, (state, folder) in states.items():
            options = list(state['attempts']) + ([state['prior']] if state['prior'] else [])
            best = select_best(options, state['direction'])
            warm = Path(best['witness']) if best and round_number % 2 == 1 else None
            if warm and not warm.is_absolute():
                warm = ROOT / warm
            attempt(task, state, folder, f'round_{round_number}', 'evolution.py',
                    20261117 + 1009 * round_number, seconds, warm)
    for task, (state, folder) in states.items():
        best = select_best(state['attempts'], state['direction'])
        state['status'] = 'pending_sol_review' if best else 'no_valid_candidate'
        if best:
            state['best'] = best['name']
            state['replay'] = replay(task, ROOT / best['witness'], state['config_id'], strict=True,
                                     output_dir=folder / 'replay')
            if state['replay']['validity'] != 1:
                state['status'] = 'replay_failed'
        save(folder / 'campaign.json', state)


if __name__ == '__main__':
    main()

"""Compare task-local RSI attempts with saved scores, without promoting results."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mathbench.registry import INITIAL_TASKS, load_config
from mathbench.saved_result import best_record_path, read_best_record


def numeric(result):
    if result.get('validity') != 1 or result.get('strict') is not True:
        return None
    return Fraction(str(result.get('objective_value', result['objective'])))


def report(root=ROOT, prefix='rsi_astra'):
    rows = []
    for task in INITIAL_TASKS:
        directory = root / 'tasks' / task.lower()
        config = load_config(task)
        attempts, failures = [], 0
        for path in sorted((directory / 'runs').glob(prefix + '*/**/result.json')):
            if any('replay' in part or part.startswith('live_review_')
                   or part in ('sources', 'review', 'main_review')
                   for part in path.relative_to(directory / 'runs').parts):
                continue
            data = json.loads(path.read_text())
            if data.get('task_id') != task or data.get('config_id') != config['id']:
                continue
            number = numeric(data)
            if number is None:
                failures += 1
            elif (path.parent / 'solution.json').is_file():
                attempts.append((number, str(path.relative_to(root)), data))
        if not attempts and not failures:
            continue
        row = dict(task_id=task, config_id=config['id'], direction=config['direction'],
                   valid_attempts=len(attempts), failed_attempts=failures,
                   status='pending_sol_review', best=None, improved_saved=False, promoted_from_campaign=False)
        if attempts:
            choose = min if config['direction'] == 'minimize' else max
            number, path, data = choose(attempts, key=lambda a: a[0])
            saved = read_best_record(best_record_path(directory / 'data'))
            old = saved['result']
            previous = Fraction(str(old.get('objective_value', old['objective'])))
            row.update(best=data['objective'], best_value=str(number), saved=old['objective'],
                       saved_value=str(previous), result_path=path,
                       improved_saved=number < previous if config['direction'] == 'minimize' else number > previous,
                       replay_command=f'.venv/bin/python -m mathbench replay {task} {Path(path).parent / "solution.json"}')
            review_path = root / Path(path).parent / 'main_review/review.json'
            if review_path.is_file():
                review = json.loads(review_path.read_text())
                witness = (root / Path(path).parent / 'solution.json').read_bytes()
                if (review.get('status') == 'reviewed_by_sol'
                        and review.get('witness_sha256') == hashlib.sha256(witness).hexdigest()):
                    row['status'] = 'candidate_reviewed_by_sol'
                    row['review_path'] = str(review_path.relative_to(root))
            provenance = saved.get('provenance', {})
            source = provenance.get('source_result', '')
            row['promoted_from_campaign'] = (
                provenance.get('status') == 'reviewed_by_sol'
                and source.startswith(f'tasks/{task.lower()}/runs/{prefix}')
                and number == previous)
            if row['promoted_from_campaign']:
                row['status'] = 'saved_after_sol_review'
        rows.append(row)
    return dict(scope='Strictly checked local search attempts. Pending independent main review. No public record claim or aggregate score.',
                covered_tasks=len(rows), tasks_with_valid_candidates=sum(r['best'] is not None for r in rows),
                tasks_above_saved=sum(r['improved_saved'] for r in rows), tasks=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', default='rsi_astra')
    args = parser.parse_args()
    print(json.dumps(report(prefix=args.prefix), indent=2))

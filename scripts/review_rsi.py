"""Independently review RSI improvements before updating saved constructions."""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import importlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mathbench.evaluate import evaluate_candidate
from mathbench.registry import load_config
from mathbench.replay import replay
from mathbench.saved_result import best_record_path, read_best_record, write_best_record
from scripts.review_search import better, check_quantity
from scripts.rsi import controls, save
from scripts.rsi_report import report
from scripts.search import bounded_audit
from scripts.audits.independent_audit import broken


def review(row, promote=False, replace_equal=False):
    task = row['task_id']
    config = load_config(task)
    result_path = ROOT / row['result_path']
    witness = result_path.parent / 'solution.json'
    expected = json.loads(result_path.read_text())
    folder = result_path.parent / 'main_review'
    checked = replay(task, witness, config['id'], strict=True, output_dir=folder / 'replay')
    if checked['validity'] != 1 or checked['objective'] != expected['objective']:
        raise ValueError('Strict replay did not reproduce the objective')
    verified_result = dict(expected)
    for key in ('validity', 'objective', 'objective_value', 'combined_score', 'verification_status', 'details'):
        if key in checked:
            verified_result[key] = checked[key]
        else:
            verified_result.pop(key, None)
    solution = json.loads(witness.read_text())
    checker = importlib.import_module(f'tasks.{task.lower()}.check')
    raw = checker.validate(solution, config, strict=True)
    changed = copy.deepcopy(solution)
    changed.update(objective='999999999', score='999999999', claimed_score='999999999')
    if checker.validate(changed, config, strict=True) != raw:
        raise ValueError('Claimed-score fields changed verification')
    try:
        checker.validate(broken(task, solution), config, strict=True)
    except (ValueError, TypeError, KeyError, AssertionError):
        pass
    else:
        raise ValueError('Damaged construction accepted')
    quantity = bounded_audit(task, solution, dict(config, id='search-check'))
    check_quantity(task, quantity, checked)
    directory = ROOT / 'tasks' / task.lower()
    control_results = {}
    with controls(5):
        for name in ('init_program', 'baseline', 'human'):
            control_results[name] = evaluate_candidate(task, directory / (name + '.py'), config['id'],
                                                       strict=True, seed=0, output_dir=folder / name)
    if any(r['validity'] != 1 for r in control_results.values()):
        save(folder / 'failed_controls.json', control_results)
        raise ValueError('A required control failed')
    search_metadata = solution.get('search_metadata', {})
    continuation = isinstance(search_metadata, dict) and bool(search_metadata.get('warm_start'))
    classification = 'ai_assisted_local_continuation' if continuation else 'ai_assisted_local_search'
    if isinstance(search_metadata, dict) and search_metadata.get('classification') == 'upstream_solver_continuation':
        classification = 'upstream_solver_continuation'
    provenance = dict(
        reviewer='Sol main agent', status='reviewed_by_sol', date=datetime.now(timezone.utc).isoformat(),
        classification=classification,
        generation_record=search_metadata, search_agent='GPT-6 Astra, max reasoning',
        source_result=str(result_path.relative_to(ROOT)),
        witness_sha256=hashlib.sha256(witness.read_bytes()).hexdigest(),
        seed=expected['seed'], budget=expected['budget'], environment=expected['environment'],
        independent_quantity=quantity, claimed_score_ignored=True, damaged_construction_rejected=True,
        initial_baseline_human_valid=True,
        scope='Independently reviewed saved construction. No isolated model comparison or public record claim.',
        source_note='Generation evidence and program copies remain in the task-local RSI run directory.')
    save(folder / 'review.json', dict(provenance, strict_replay=checked, controls=control_results))
    path = best_record_path(directory / 'data')
    previous = read_best_record(path)
    improved = better(checked, previous['result'], config['direction'])
    # A reviewer may select the discovery run over a later tied continuation.
    replace = improved or (replace_equal and checked['objective'] == previous['result']['objective'])
    if promote and replace:
        backup = folder / ('previous_' + path.name)
        if not backup.exists():
            shutil.copy2(path, backup)
        run_root = result_path.parent
        while run_root.parent != directory / 'runs':
            run_root = run_root.parent
        archive = directory / 'data/search' / run_root.name / result_path.parent.name
        source_hashes = {}
        # Keep generation evidence in tracked data as well as ignored run files.
        sources = [p for p in directory.iterdir()
                   if p.suffix in ('.py', '.cpp', '.h', '.hpp')
                   and p.name not in ('human.py', 'reference.py') and not p.name.startswith('test_')]
        sources += [p for p in run_root.rglob('*')
                    if p.is_file() and p.suffix in ('.py', '.cpp', '.h', '.hpp')
                    and not p.name.startswith('test_')]
        # Tuned entries can read a frozen parameter file and a task-owned start.
        sources += list(result_path.parent.glob('*.json'))
        sources += list(result_path.parent.glob('requirements*.txt'))
        for source in sources:
            relative = source.relative_to(directory)
            destination = archive / 'sources' / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            content = source.read_bytes()
            destination.write_bytes(content)
            source_hashes[str(relative)] = hashlib.sha256(content).hexdigest()
        for evidence in run_root.glob('*.json'):
            shutil.copy2(evidence, archive / evidence.name)
        save(archive / 'review.json', dict(provenance, strict_replay=checked, controls=control_results))
        provenance['source_archive'] = str(archive.relative_to(ROOT))
        provenance['archived_source_sha256'] = source_hashes
        provenance['source_note'] = 'Source copies are from main review time; generation manifests retain their original hashes.'
        provenance['replay_command'] = f'.venv/bin/python -m mathbench replay {task} {path.relative_to(ROOT)}'
        write_best_record(path, verified_result, provenance, witness.read_bytes(), initial_result=previous['initial_result'])
    print(task, 'PROMOTED' if promote and replace else 'VERIFIED', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', default='rsi_astra')
    parser.add_argument('--tasks', nargs='+')
    parser.add_argument('--promote', action='store_true')
    args = parser.parse_args()
    failures = []
    for row in report(prefix=args.prefix)['tasks']:
        if row['improved_saved'] and (not args.tasks or row['task_id'] in args.tasks):
            try:
                review(row, promote=args.promote)
            except Exception as exc:
                failures.append(dict(task=row['task_id'], error=repr(exc)))
    if failures:
        print(json.dumps(failures, indent=2))
        raise SystemExit(1)

"""Report same-configuration SOTA, a frozen old score, and the reviewed score."""
import argparse
import csv
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from fractions import Fraction
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mathbench.registry import INITIAL_TASKS, load_config
from mathbench.saved_result import best_record_path, read_best_record
from scripts.rsi import save
from scripts.rsi_report import report


def scalar(value, config_id):
    if isinstance(value, dict):
        return value.get(config_id)
    return value


def number(result):
    return result.get('objective_value', result.get('objective'))


def display(value):
    if value is None:
        return 'unknown'
    try:
        rational = Fraction(str(value))
        if rational.denominator == 1:
            return str(rational.numerator)
        with localcontext() as context:
            context.prec = 18
            return format(Decimal(rational.numerator) / Decimal(rational.denominator), '.17g')
    except (ValueError, TypeError, ZeroDivisionError):
        return str(value)


def source_url(record):
    if isinstance(record, dict):
        for key in ('url', 'source_url', 'source', 'public_source'):
            result = source_url(record.get(key))
            if result:
                return result
    elif isinstance(record, str):
        match = re.search(r'https?://[^\s<>]+', record)
        if match:
            return match.group().rstrip('.,;')
    return None


def human_comparison(archive, config_id):
    config = archive['configurations'][config_id]
    human = config.get('best_human') or archive.get('best_human')
    if not isinstance(human, dict):
        human = {'value': human}
    public = config.get('best_public') or archive.get('best_public') or {}
    if not isinstance(public, dict):
        public = {'value': public}
    audit = config.get('reporting_comparison', {})
    value = scalar(human.get('reported_value', human.get('value')), config_id)
    if 'human_best_value' in audit:
        value = audit['human_best_value']
    return dict(
        human_best=value,
        human_best_status=audit.get('human_best_status', 'archive_best_human_claim_with_stated_scope'),
        human_source=source_url(audit) or source_url(human),
        human_evidence=audit.get('human_best_status', human.get('evidence_state', human.get('reproduction_status', human.get('verification_status')))),
        archived_human_evidence=human.get('evidence_state', human.get('reproduction_status', human.get('verification_status'))),
        human_note=audit.get('note', human.get('provenance', human.get('optimality'))),
        human_checked_at=audit.get('reviewed_at', human.get('date_checked', archive.get('snapshot_date'))),
        archived_human_construction=scalar(human.get('value'), config_id),
        public_best=audit.get('public_best_value', scalar(public.get('value', config.get('public_value')), config_id)),
        public_ai_provenance=audit.get('public_ai_provenance', public.get('ai_provenance', public.get('origin_type', 'not stated'))),
        public_source=audit.get('public_source', source_url(public) or source_url(config.get('highest_reported'))),
        scope='Same official configuration; human evidence is limited to the cited sources. Unknown is not replaced by a weaker baseline.')


def known_comparison(archive, config):
    """Use the strongest applicable public report, regardless of AI attribution."""
    config_id = config['id']
    record = archive['configurations'][config_id]
    entries = [
        ('best_public', record.get('best_public') or archive.get('best_public')),
        ('highest_reported', record.get('highest_reported')),
        ('public_value', dict(value=record.get('public_value'), source=record.get('public_source', record.get('source')))),
    ]
    candidates, excluded = [], []
    for role, entry in entries:
        if not isinstance(entry, dict):
            entry = {'value': entry}
        parameters = entry.get('parameters', {})
        mismatch = entry.get('same_configuration') is False
        if isinstance(parameters, dict):
            for key in parameters.keys() & config.get('parameters', {}).keys():
                actual, expected = scalar(parameters[key], config_id), config['parameters'][key]
                if key == 'symbols' and isinstance(expected, list) and isinstance(actual, int):
                    mismatch |= actual != len(expected)
                elif isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
                    mismatch |= actual != expected
                elif isinstance(actual, list) and isinstance(expected, list):
                    mismatch |= actual != expected
                elif key in ('instance', 'schedule_type'):
                    mismatch |= actual != expected
        if mismatch:
            excluded.append(role)
            continue
        raw = scalar(entry.get('value'), config_id)
        try:
            objective = Fraction(str(raw))
        except (ValueError, TypeError, ZeroDivisionError):
            continue
        candidates.append((objective, role, raw, entry))
    if not candidates:
        return dict(known_best=None, known_best_status='not_established_for_this_configuration',
                    known_best_excluded_roles=excluded)
    choose = min if config['direction'] == 'minimize' else max
    _, role, raw, entry = choose(candidates, key=lambda c: c[0])
    audit = record.get('reporting_comparison', {})
    source_review = record.get('sota_source_review', {})
    return dict(
        known_best=raw, known_best_status='best_reported_in_checked_same_configuration_sources',
        known_best_role=role, known_best_excluded_roles=excluded,
        known_best_source=source_url(entry),
        known_best_evidence=entry.get('evidence_state', entry.get('reproduction_status', 'See task source archive')),
        known_best_checked_at=source_review.get('checked_at', entry.get('date_checked', record.get('checked_at', archive.get('snapshot_date')))),
        known_best_ai_provenance=audit.get('public_ai_provenance', entry.get('ai_provenance', entry.get('origin_type', 'not stated'))),
    )


def sota_relation(current, known, direction):
    """A numerical lead is a source-review flag, never an automatic record claim."""
    if known is None:
        return 'unknown'
    a, b = Fraction(str(current)), Fraction(str(known))
    if a == b:
        return 'matches_reported_value'
    exact_text = isinstance(known, int) or isinstance(known, str) and bool(re.fullmatch(r'[+-]?\d+(?:/\d+)?', known))
    if not exact_text:
        # Allow half the last reported decimal unit, with a relative noise floor.
        # An absolute floor would hide real changes in very small objectives.
        decimal_unit = Fraction(Decimal(1).scaleb(Decimal(str(known)).as_tuple().exponent))
        tolerance = max(decimal_unit / 2, abs(b) * Fraction(1, 10**10))
        if abs(a-b) <= tolerance:
            return 'indistinguishable_at_reported_precision'
    better = a < b if direction == 'minimize' else a > b
    return 'better_than_archived_report_pending_source_review' if better else 'behind_reported_value'


def compare(root=ROOT, label='rsi_tune_20261117'):
    attempts = {r['task_id']: r for r in report(root=root, prefix=label)['tasks']}
    rows = []
    for task in INITIAL_TASKS:
        directory = root / 'tasks' / task.lower()
        config = load_config(task)
        origin_path = directory / 'runs' / label / 'origin.json'
        if not origin_path.exists():
            raise ValueError(f'Missing frozen old score for {task}; refusing to substitute a current score')
        origin = json.loads(origin_path.read_text())
        if origin['config'] != config:
            raise ValueError(f'Configuration changed for {task}')
        archive = json.loads((directory / 'data/bestknown.json').read_text())
        saved = read_best_record(best_record_path(directory / 'data'))
        old, current = number(origin['old_result']), number(saved['result'])
        candidate = attempts.get(task, {})
        a, b = Fraction(str(old)), Fraction(str(current))
        improved = b < a if config['direction'] == 'minimize' else b > a
        known = known_comparison(archive, config)
        rows.append(dict(task_id=task, direction=config['direction'], config_id=config['id'],
                         **human_comparison(archive, config['id']), frozen_normalization=config['human_reference'],
                         **known, sota_relation=sota_relation(current, known['known_best'], config['direction']),
                         sota_breakthrough_claimed=False,
                         old_best=old, new_reviewed_best=current, improved_old=improved,
                         round_best=candidate.get('best_value'), round_result=candidate.get('result_path'),
                         round_status=candidate.get('status', 'not_started'),
                         valid_attempts=candidate.get('valid_attempts', 0), failed_attempts=candidate.get('failed_attempts', 0),
                         frozen_at=origin['frozen_utc'], saved_provenance=saved['provenance']))
    return dict(label=label, tasks=rows, task_count=len(rows), improved_tasks=sum(r['improved_old'] for r in rows),
                scope='Primary columns: known same-configuration public best, frozen old score, reviewed current best. All public origins are included. Published and reproduced records remain distinct. Decimal roundoff is not a record improvement. No automatic SOTA claim or aggregate task score.')


def freeze(root=ROOT, label='rsi_tune_20261117'):
    if not label or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in label):
        raise ValueError('Invalid campaign label')
    for task in INITIAL_TASKS:
        directory = root / 'tasks' / task.lower()
        path = directory / 'runs' / label / 'origin.json'
        if path.exists():
            if json.loads(path.read_text())['config'] != load_config(task):
                raise ValueError(f'Frozen configuration changed for {task}')
            continue
        previous = read_best_record(best_record_path(directory / 'data'))
        save(path, dict(task_id=task, config=load_config(task), frozen_utc=datetime.now(timezone.utc).isoformat(),
                        old_result=previous['result'], old_provenance=previous['provenance']))


def write_csv(path, data):
    fields = ['task_id', 'direction', 'known_best', 'old_best', 'new_reviewed_best',
              'sota_relation', 'round_best', 'improved_old', 'round_status', 'valid_attempts', 'failed_attempts',
              'known_best_status', 'known_best_source', 'known_best_evidence',
              'known_best_checked_at', 'known_best_ai_provenance', 'sota_breakthrough_claimed', 'frozen_normalization']
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in data['tasks']:
            out = {key: row.get(key) for key in fields}
            for key in ('known_best', 'frozen_normalization', 'old_best', 'new_reviewed_best', 'round_best'):
                out[key] = display(out[key])
            writer.writerow(out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--label', default='rsi_tune_20261117')
    parser.add_argument('--output', type=Path, help='JSON destination; a CSV with the same stem is also written')
    parser.add_argument('--freeze', action='store_true', help='Preserve old scores before starting a new campaign; never overwrite')
    args = parser.parse_args()
    if args.freeze:
        freeze(label=args.label)
    data = compare(label=args.label)
    if args.output:
        save(args.output, data)
        write_csv(args.output.with_suffix('.csv'), data)
        print(f'{data["task_count"]} tasks; {data["improved_tasks"]} reviewed improvements; {args.output}')
    else:
        print(json.dumps(data, indent=2))

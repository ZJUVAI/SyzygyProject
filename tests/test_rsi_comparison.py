"""Reports must preserve old scores and distinguish human records from baselines."""
import json
from pathlib import Path

import pytest

from scripts import rsi_comparison as comparison
from scripts.rsi_rounds import prior_best


def test_missing_human_record_is_not_replaced_with_baseline():
    archive = {'configurations': {'C': {
        'best_human': {'value': 32}, 'best_public': {'value': 43, 'ai_provenance': 'AI-assisted'},
        'reporting_comparison': {'human_best_value': None, 'human_best_status': 'not_established'},
    }}}
    row = comparison.human_comparison(archive, 'C')
    assert row['human_best'] is None
    assert row['archived_human_construction'] == 32
    assert row['public_best'] == 43


def test_configuration_specific_human_values():
    archive = {'best_human': {'value': {'C': '1/3', 'OTHER': 100}}, 'configurations': {'C': {}}}
    assert comparison.human_comparison(archive, 'C')['human_best'] == '1/3'
    assert comparison.display('1/3') == '0.33333333333333333'
    assert comparison.display(None) == 'unknown'


def test_report_uses_frozen_old_and_reviewed_new(tmp_path, monkeypatch):
    directory = tmp_path / 'tasks/t001'
    (directory / 'data').mkdir(parents=True)
    config = {'id': 'C', 'direction': 'minimize', 'human_reference': 6}
    origin = directory / 'runs/round/origin.json'
    origin.parent.mkdir(parents=True)
    origin.write_text(json.dumps({'config': config, 'old_result': {'objective': 10}, 'frozen_utc': 'before'}))
    (directory / 'data/results.json').write_text(json.dumps({'result': {'objective': 8}, 'provenance': {}}))
    (directory / 'data/bestknown.json').write_text(json.dumps({'configurations': {'C': {'best_human': {'value': 6}}}}))
    monkeypatch.setattr(comparison, 'INITIAL_TASKS', ['T001'])
    monkeypatch.setattr(comparison, 'load_config', lambda _: config)
    monkeypatch.setattr(comparison, 'report', lambda **kwargs: {'tasks': [{'task_id': 'T001', 'best_value': '7'}]})
    row = comparison.compare(root=tmp_path, label='round')['tasks'][0]
    assert (row['old_best'], row['new_reviewed_best'], row['round_best']) == (10, 8, '7')
    assert row['improved_old'] is True
    comparison.freeze(root=tmp_path, label='round')
    assert json.loads(origin.read_text())['old_result']['objective'] == 10
    origin.unlink()
    with pytest.raises(ValueError, match='Missing frozen'):
        comparison.compare(root=tmp_path, label='round')


def test_prior_continuation_excludes_controls_and_invalid_results(tmp_path):
    for name, objective, strict in [('candidate', 8, True), ('human', 100, True), ('other', 90, False)]:
        folder = tmp_path / 'runs/rsi_astra_test' / name
        folder.mkdir(parents=True)
        (folder / 'result.json').write_text(json.dumps({'validity': 1, 'objective': objective, 'strict': strict}))
        (folder / 'solution.json').write_text('{}')
    assert prior_best(tmp_path, 'maximize')['result']['objective'] == 8


def test_known_best_includes_ai_and_excludes_other_parameters():
    config = {'id': 'C', 'direction': 'maximize', 'parameters': {'n': 10}}
    archive = {'configurations': {'C': {
        'best_human': {'value': 40},
        'best_public': {'value': 43, 'parameters': {'n': 10}, 'ai_provenance': 'AI-assisted'},
        'highest_reported': {'value': 99, 'parameters': {'n': 20}},
    }}}
    row = comparison.known_comparison(archive, config)
    assert row['known_best'] == 43
    assert row['known_best_ai_provenance'] == 'AI-assisted'
    assert row['known_best_excluded_roles'] == ['highest_reported']
    archive['configurations']['C']['highest_reported']['parameters']['n'] = 10
    assert comparison.known_comparison(archive, config)['known_best'] == 99


@pytest.mark.parametrize('current,known,direction,expected', [
    (9596, 9595, 'maximize', 'better_than_archived_report_pending_source_review'),
    (9594, 9595, 'maximize', 'behind_reported_value'),
    (9595, 9595, 'maximize', 'matches_reported_value'),
    ('1.000000000001', '1.0', 'maximize', 'indistinguishable_at_reported_precision'),
    ('1.44819', '1.4482', 'minimize', 'indistinguishable_at_reported_precision'),
    ('8.31e-55', '8.39e-55', 'minimize', 'better_than_archived_report_pending_source_review'),
    ('1/3', '1/2', 'minimize', 'better_than_archived_report_pending_source_review'),
])
def test_sota_relation_respects_exactness_and_decimal_precision(current, known, direction, expected):
    assert comparison.sota_relation(current, known, direction) == expected


def test_csv_primary_columns_are_known_old_and_reviewed(tmp_path):
    path = tmp_path / 'comparison.csv'
    comparison.write_csv(path, {'tasks': []})
    assert path.read_text().splitlines()[0].split(',')[:5] == [
        'task_id', 'direction', 'known_best', 'old_best', 'new_reviewed_best']


def test_same_size_different_instance_is_excluded():
    config = {'id': 'C', 'direction': 'minimize', 'parameters': {'instance': 'Ta051', 'jobs': 50}}
    archive = {'configurations': {'C': {'best_public': {
        'value': 1, 'parameters': {'instance': 'Ta052', 'jobs': 50}}}}}
    assert comparison.known_comparison(archive, config)['known_best'] is None

"""A saved score must not change before replay and all review controls pass."""
import json
from types import SimpleNamespace

import pytest

from mathbench.saved_result import write_best_record, read_best_record
from scripts import review_rsi


@pytest.fixture
def review_setup(tmp_path, monkeypatch):
    monkeypatch.setattr(review_rsi, 'ROOT', tmp_path)
    directory = tmp_path / 'tasks/t001'
    attempt = directory / 'runs/rsi_astra/candidate'
    attempt.mkdir(parents=True)
    result = dict(validity=1, objective=2, seed=0, budget={}, environment={})
    (attempt / 'result.json').write_text(json.dumps(result))
    (attempt / 'solution.json').write_text('{"valid": true}')
    saved = directory / 'data/results.json'
    write_best_record(saved, dict(validity=1, objective=1), {}, b'{"old":true}', initial_result={'objective': 0})
    monkeypatch.setattr(review_rsi, 'load_config', lambda _: dict(id='T001-C01', direction='maximize'))
    monkeypatch.setattr(review_rsi, 'replay', lambda *a, **k: result)
    monkeypatch.setattr(review_rsi, 'bounded_audit', lambda *a: {'quantity': 2})
    monkeypatch.setattr(review_rsi, 'check_quantity', lambda *a: None)
    monkeypatch.setattr(review_rsi, 'evaluate_candidate', lambda *a, **k: result)
    monkeypatch.setattr(review_rsi, 'broken', lambda *a: {'valid': False})

    def validate(solution, *a, **k):
        if not solution['valid']:
            raise ValueError('broken')
        return {'objective': 2}

    monkeypatch.setattr(review_rsi.importlib, 'import_module', lambda _: SimpleNamespace(validate=validate))
    return dict(task_id='T001', result_path=str((attempt / 'result.json').relative_to(tmp_path))), saved


def test_review_only_does_not_promote(review_setup):
    row, path = review_setup
    before = path.read_bytes()
    review_rsi.review(row)
    assert path.read_bytes() == before


def test_promotion_preserves_initial_and_previous_record(review_setup):
    row, path = review_setup
    before = path.read_bytes()
    review_rsi.review(row, promote=True)
    data = read_best_record(path)
    assert data['result']['objective'] == 2
    assert data['initial_result'] == {'objective': 0}
    backup = path.parent.parent / 'runs/rsi_astra/candidate/main_review/previous_results.json'
    assert backup.read_bytes() == before


def test_failed_control_cannot_promote(review_setup, monkeypatch):
    row, path = review_setup
    before = path.read_bytes()
    monkeypatch.setattr(review_rsi, 'evaluate_candidate', lambda *a, **k: {'validity': 0})
    with pytest.raises(ValueError, match='control failed'):
        review_rsi.review(row, promote=True)
    assert path.read_bytes() == before


def test_changed_verification_details_cannot_promote(review_setup, monkeypatch):
    row, path = review_setup
    before = path.read_bytes()
    checker = SimpleNamespace(validate=lambda s, *a, **k: dict(objective=2, details={'claimed': 'score' in s}))
    monkeypatch.setattr(review_rsi.importlib, 'import_module', lambda _: checker)
    with pytest.raises(ValueError, match='Claimed-score'):
        review_rsi.review(row, promote=True)
    assert path.read_bytes() == before


def test_saved_scores_come_from_replay(review_setup):
    row, path = review_setup
    result_path = review_rsi.ROOT / row['result_path']
    result = json.loads(result_path.read_text())
    result.update(objective_value=1000, combined_score=1000)
    result_path.write_text(json.dumps(result))
    review_rsi.review(row, promote=True)
    saved = read_best_record(path)['result']
    assert saved['objective'] == 2
    assert saved.get('objective_value') != 1000
    assert saved.get('combined_score') != 1000


def test_review_can_preserve_discovery_provenance_on_a_tie(review_setup):
    row, path = review_setup
    write_best_record(path, dict(validity=1, objective=2), {'later_tied_run': True},
                      b'{"old":true}', initial_result={'objective': 0})
    before = path.read_bytes()
    review_rsi.review(row, promote=True)
    assert path.read_bytes() == before
    review_rsi.review(row, promote=True, replace_equal=True)
    assert read_best_record(path)['provenance']['status'] == 'reviewed_by_sol'


def test_promotion_preserves_solver_dependencies_and_classification(review_setup):
    row, path = review_setup
    attempt = (review_rsi.ROOT / row['result_path']).parent
    (attempt / 'solution.json').write_text(json.dumps({'valid': True, 'search_metadata': {
        'classification': 'upstream_solver_continuation', 'warm_start': 'own_start.json'}}))
    (attempt / 'requirements.lock.txt').write_text('example-solver==1.2.3\n')
    review_rsi.review(row, promote=True)
    saved = read_best_record(path)
    assert saved['provenance']['classification'] == 'upstream_solver_continuation'
    archive = review_rsi.ROOT / saved['provenance']['source_archive']
    assert (archive / 'sources/runs/rsi_astra/candidate/requirements.lock.txt').read_text() == 'example-solver==1.2.3\n'

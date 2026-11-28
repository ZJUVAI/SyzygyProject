"""Check search selection, continuation boundaries, and resume behavior."""
import json
from pathlib import Path

import pytest

from scripts import rsi


def entry(name, objective, valid=1, program='evolution.py'):
    return dict(name=name, program=program, result=dict(validity=valid, objective=objective))


def test_selection_preserves_exact_order_and_rejects_invalid():
    rows = [entry('invalid', None, 0), entry('a', '100000000000000000001/100000000000000000000'),
            entry('b', '1')]
    assert rsi.select_best(rows, 'minimize')['name'] == 'b'
    assert rsi.select_best(rows, 'maximize')['name'] == 'a'
    assert rsi.select_best(rows[:1], 'maximize') is None


def test_depth_does_not_drop_stagnant_or_failed_tasks():
    states = {
        'T001': dict(direction='minimize', attempts=[entry('start', 5, program='init_program.py'), entry('new', 3)]),
        'T002': dict(direction='maximize', attempts=[entry('failed', None, 0)]),
        'T003': dict(direction='maximize', attempts=[entry('start', 1, program='init_program.py')]),
    }
    assert rsi.depth_order(states, 0) == ['T001', 'T002', 'T003']
    assert rsi.depth_order(states, 1) == ['T001', 'T003', 'T002']


def test_external_warm_start_is_cleared_and_environment_restored(monkeypatch):
    monkeypatch.setenv('MATHBENCH_WARM_START', '/external/reference.json')
    monkeypatch.delenv('MATHBENCH_SEARCH_SECONDS', raising=False)
    with pytest.raises(RuntimeError):
        with rsi.controls(2):
            assert 'MATHBENCH_WARM_START' not in rsi.os.environ
            assert rsi.os.environ['MATHBENCH_SEARCH_SECONDS'] == '2'
            raise RuntimeError('test cleanup')
    assert rsi.os.environ['MATHBENCH_WARM_START'] == '/external/reference.json'
    assert 'MATHBENCH_SEARCH_SECONDS' not in rsi.os.environ


def test_campaign_resume_and_only_campaign_continuation(tmp_path, monkeypatch):
    monkeypatch.setattr(rsi, 'ROOT', tmp_path)
    source = tmp_path / 'tasks/t001'
    source.mkdir(parents=True)
    for name in ('init_program.py', 'baseline.py', 'evolution.py'):
        (source / name).write_text('def run_code(): return {}\n')
    monkeypatch.setattr(rsi, 'load_config', lambda task: dict(id='T001-C01', direction='maximize'))
    calls = []

    def evaluate(task, program, config, **kwargs):
        calls.append(rsi.os.environ.get('MATHBENCH_WARM_START'))
        output = kwargs['output_dir']
        (output / 'solution.json').write_text('{}')
        return dict(validity=1, objective=len(calls))

    monkeypatch.setattr(rsi, 'evaluate_candidate', evaluate)
    monkeypatch.setattr(rsi, 'replay', lambda *args, **kwargs: dict(validity=1, objective=len(calls)))
    args = ['--tasks', 'T001', '--label', 'test', '--rounds', '1']
    rsi.main(args)
    assert len(calls) == 6
    assert all(w is None for w in calls[:4])
    assert Path(calls[4]).is_relative_to(source / 'runs/rsi_test')
    assert calls[5] is None
    rsi.main(args)
    assert len(calls) == 6
    state = json.loads((source / 'runs/rsi_test/campaign.json').read_text())
    assert state['status'] == 'pending_sol_review'
    with pytest.raises(SystemExit):
        rsi.main(args + ['--depth-seconds', '9'])


def test_report_does_not_count_live_review_as_search(tmp_path, monkeypatch):
    import json
    from scripts import rsi_report
    monkeypatch.setattr(rsi_report, 'INITIAL_TASKS', ['T001'])
    monkeypatch.setattr(rsi_report, 'load_config', lambda _: {'id': 'C', 'direction': 'minimize'})
    task = tmp_path / 'tasks/t001'
    (task / 'data').mkdir(parents=True)
    (task / 'data/results.json').write_text(json.dumps({'result': {'objective': 10}}))
    result = {'task_id': 'T001', 'config_id': 'C', 'validity': 1, 'strict': True, 'objective': 9}
    for name in ['candidate', 'candidate/live_review_9', 'candidate/main_review/replay']:
        path = task / 'runs/rsi_team' / name
        path.mkdir(parents=True, exist_ok=True)
        (path / 'result.json').write_text(json.dumps(result))
        (path / 'solution.json').write_text('{}')
    row = rsi_report.report(root=tmp_path, prefix='rsi_team')['tasks'][0]
    assert row['valid_attempts'] == 1
    assert row['improved_saved'] is True

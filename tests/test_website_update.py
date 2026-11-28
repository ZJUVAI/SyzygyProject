"""Keep construction identities intact when task numbers change."""
import json
from pathlib import Path
import pytest
from mathbench import registry
from scripts import update_website_results as updater


def test_migration_reads_all_old_records_before_renaming(tmp_path, monkeypatch):
    root = tmp_path / 'repo'
    (root / 'tasks').mkdir(parents=True)
    rows = [{'previous_task_id': 'T001', 'task_id': 'T002', 'category': 'geometric_packing_covering'},
            {'previous_task_id': 'T002', 'task_id': 'T003', 'category': 'geometric_packing_covering'}]
    (root / 'tasks/task_id_migration.json').write_text(json.dumps({'date': 'test', 'tasks': rows}))
    monkeypatch.setattr(updater, 'ROOT', root)
    monkeypatch.setattr(registry, 'INITIAL_TASKS', ('T002', 'T003'))
    configs = {'T002': {'id': 'T002-C01', 'parameters': {'n': 10}},
               'T003': {'id': 'T003-C01', 'parameters': {'n': 20}}}
    monkeypatch.setattr(registry, 'load_config', configs.__getitem__)
    checkout = tmp_path / 'site'
    (checkout / 'dist/data/configurations').mkdir(parents=True)
    tasks = []
    for tid, n in [('T001', 10), ('T002', 20)]:
        asset = f'data/configurations/{tid}-C01.json'
        (checkout / 'dist' / asset).write_text(json.dumps({'identity': n, 'runs': [{'witness': f'{n}.json'}]}))
        tasks.append({'id': tid, 'configurations': [{'id': f'{tid}-C01', 'parameters': {'n': n}, 'asset': asset}]})
    index, catalog = updater.migrate_task_ids(checkout, {'tasks': tasks}, {'tasks': {'T001': {'name': 'first'}, 'T002': {'name': 'second'}}})
    for tid, expected in [('T002', 10), ('T003', 20)]:
        data = json.loads((checkout / f'dist/data/configurations/{tid}-C01.json').read_text())
        assert data['identity'] == expected
        assert data['runs'][0]['witness'] == f'{expected}.json'
    before = (checkout / 'dist/data/index.json').read_bytes()
    updater.migrate_task_ids(checkout, index, catalog)
    assert (checkout / 'dist/data/index.json').read_bytes() == before


def test_current_vehicle_routing_uses_the_vehicle_route_projection():
    from scripts.website_figures import project
    result = project('T097', {'routes': [[2, 3]]}, {})
    assert result['kind'] == 'layout'
    assert len(result['paths'][0]) == 4
    assert result['paths'][0][0] == result['paths'][0][-1]
    assert 'Vehicle routes' in result['label']['en']

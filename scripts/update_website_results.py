"""Copy accepted best witnesses into an existing Atlas source checkout."""
import argparse
import csv
import hashlib
import importlib
import json
from datetime import datetime, timezone
from fractions import Fraction
from itertools import combinations
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mathbench.replay import read_witness_bytes, witness_path as resolve_witness_path
from mathbench.saved_result import best_record_path, read_best_record


def read(path):
    return json.loads(path.read_text())


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()


def number(value):
    return float(Fraction(str(value)))


def visual(task, w, params, template):
    """Produce drawing projections only. Saved checker results supply scores."""
    v = dict(template)
    if task == 'T001':
        v['circles'] = [[*map(number, p), number(w['radius'])] for p in w['centers']]
    elif task == 'T002':
        v['circles'] = [[number(c[k]) for k in ('x', 'y', 'r')] for c in w['circles']]
    elif task == 'T003':
        from tasks.t003.check import corners
        def qfloat(q):
            return float(q.a) + float(q.b) * 2**.5
        polygons = [[[qfloat(x), qfloat(y)] for x, y in corners(s)] for s in w['squares']]
        xs = [p[0] for s in polygons for p in s]
        ys = [p[1] for s in polygons for p in s]
        side = max(max(xs)-min(xs), max(ys)-min(ys))
        v.update(polygons=polygons, bounds=[min(xs), min(ys), side, side])
    elif task in ('T011', 'T017'):
        pts = [[number(x) for x in p] for p in w['points']]
        v['points'] = pts
        if task == 'T011':
            v['pair'] = list(min(combinations(range(len(pts)), 2), key=lambda ij: sum((a-b)**2 for a,b in zip(pts[ij[0]],pts[ij[1]]))))
        else:
            def area(ijk):
                a,b,c = (pts[i] for i in ijk)
                return abs((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]))
            v['triangle'] = list(min(combinations(range(len(pts)), 3), key=area))
    elif task == 'T030':
        v.update(vertices=w['vertices'], edges=w['edges'])
    elif task == 'T058':
        a = sorted(w['marks'])
        v.update(marks=a, matrix=[[abs(x-y) for y in a] for x in a])
    elif task == 'T053':
        v.update(v=params['v'], t=params['t'], blocks=w['blocks'], matrix=[[int(i in b) for i in range(params['v'])] for b in w['blocks']])
    elif task in ('T046', 'T047'):
        if task == 'T046':
            rows = w['generator_matrix']
            ints = [sum(x << i for i,x in enumerate(r)) for r in rows]
            words = [0]
            for r in ints:
                words += [x ^ r for x in words]
        else:
            words = w['codewords']
            rows = [[(x >> i) & 1 for i in range(params['n'])] for x in words]
        distribution = [0] * (params['n']+1)
        for x in words:
            distribution[x.bit_count()] += 1
        v.update(matrix=rows, distribution=distribution)
    elif task == 'T040':
        rows = w['words']
        v.update(matrix=rows, distribution=[[sum(r[i] == s for r in rows) for s in range(params['q'])] for i in range(len(rows[0]))])
    elif task == 'T069':
        a = sorted(w['set'])
        v['sets'] = [a, sorted({x+y for x in a for y in a}), sorted({x-y for x in a for y in a})]
    elif task == 'T073':
        a = w['sequence']
        v.update(sequence=a, correlation=[sum(a[i]*a[i+k] for i in range(len(a)-k)) for k in range(1,len(a))])
    elif task in ('T076', 'T078', 'T077'):
        a = [number(x) for x in w['coefficients']]
        n = len(a)
        a = [x*2*n/sum(a) for x in a]
        conv = [sum(a[i]*a[k-i] for i in range(max(0,k-n+1),min(n-1,k)+1))/(2*n) for k in range(2*n-1)]
        v.update(profile=a, curve=[0,*conv,0])
    elif task == 'T080':
        from tasks.t080.check import lag_integral
        a = [Fraction(x) for x in w['heights']]
        v.update(profile=[float(x) for x in a], curve=[0,*[float(lag_integral(a,k)) for k in range(1-len(a),len(a))],0])
    elif task == 'T085':
        v['matrix'] = w['matrix']
    elif task == 'T087':
        a = sorted(w['tuple'])
        v.update(exact=list(map(str,a)), positions=[(x-a[0])/(a[-1]-a[0]) for x in a], gap_bits=[(y-x).bit_length() for x,y in zip(a,a[1:])], residues={p:[sum(x%int(p)==r for x in a) for r in range(int(p))] for p in v['residues']})
    elif task == 'T088':
        a = w['chain']
        deps = [[]]
        for i,x in enumerate(a[1:],1):
            seen = {y:j for j,y in enumerate(a[:i])}
            deps.append(next([j,seen[x-y]] for j,y in enumerate(a[:i]) if x-y in seen))
        v.update(exact=list(map(str,a)), bits=[x.bit_length() for x in a], dependencies=deps)
    else:
        raise ValueError(task)
    return v


def active_assets(value):
    if isinstance(value, str) and value.startswith('data/assets/'):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from active_assets(item)
    elif isinstance(value, list):
        for item in value:
            yield from active_assets(item)


def migrate_task_ids(checkout, index, catalog):
    """Apply the recorded task renumbering before reusing construction assets."""
    from mathbench.registry import INITIAL_TASKS, load_config
    if set(catalog['tasks']) == set(INITIAL_TASKS):
        return index, catalog
    migration = read(ROOT/'tasks/task_id_migration.json')
    mapping = {r['previous_task_id']: r['task_id'] for r in migration['tasks']}
    if set(mapping) != set(catalog['tasks']):
        raise ValueError('Website catalog does not match the recorded task migration')
    labels = {
        'geometric_packing_covering': ('Packing and covering', '几何装填与覆盖'),
        'geometric_tilings': ('Geometric tilings', '几何铺砌'),
        'spherical_lattice_geometry': ('Spherical and lattice geometry', '球面与格点几何'),
        'discrepancy_theory': ('Discrepancy theory', '偏差理论'),
        'discrete_geometry': ('Discrete geometry', '离散几何'),
        'computational_geometry': ('Computational geometry', '计算几何'),
        'extremal_graph_theory': ('Extremal graph theory', '极值图论'),
        'graph_optimization': ('Graph optimization', '图优化'),
        'coding_theory': ('Coding theory', '编码理论'),
        'combinatorial_designs': ('Combinatorial designs', '组合设计'),
        'additive_combinatorics': ('Additive combinatorics', '加法组合'),
        'binary_sequences': ('Binary sequences', '二元序列'),
        'harmonic_analysis': ('Harmonic analysis', '调和分析'),
        'algebra_number_theory': ('Algebra and number theory', '代数与数论'),
        'combinatorial_optimization': ('Combinatorial optimization', '组合优化'),
    }
    previous = {t['id']: t for t in index['tasks']}
    groups, tasks, configs = {}, [], {}
    # Read every old configuration before writing any renamed path: IDs overlap.
    for row in migration['tasks']:
        old_id, tid = row['previous_task_id'], row['task_id']
        task = previous[old_id]
        old_config, = task['configurations']
        config = load_config(tid)
        delta = {key for key in old_config['parameters'].keys() | config['parameters'].keys()
                 if old_config['parameters'].get(key) != config['parameters'].get(key)}
        if delta - {'input_sha256', 'matrix_file'}:
            raise ValueError(f'{tid}: mathematical parameters changed during website migration')
        data = read(checkout/'dist'/old_config['asset'])
        asset = f'data/configurations/{config["id"]}.json'
        data.update(id=config['id'], task_id=tid, parameters=config['parameters'])
        configs[asset] = data
        task.update(id=tid, configurations=[dict(old_config, id=config['id'], task_id=tid,
                                                parameters=config['parameters'], asset=asset)],
                    archived_configurations=[])
        tasks.append(task)
        group = groups.setdefault(row['category'], {'name': dict(zip(('en', 'zh'), labels[row['category']])), 'tasks': []})
        group['tasks'].append(tid)
    catalog['tasks'] = {mapping[tid]: value for tid, value in catalog['tasks'].items()}
    catalog['groups'] = list(groups.values())
    catalog['task_id_scheme'] = migration['date']
    index.update(tasks=tasks, archived_tasks=[])
    for path, data in configs.items():
        (checkout/'dist'/path).write_bytes(encoded(data))
    (checkout/'catalog.json').write_bytes(encoded(catalog))
    (checkout/'dist/data/index.json').write_bytes(encoded(index))
    return index, catalog


def update(checkout, initial_witnesses=None):
    dist = checkout/'dist'
    index = read(dist/'data/index.json')
    own_records = []
    def asset_bytes(raw, suffix='json'):
        name = f'data/assets/{hashlib.sha256(raw).hexdigest()}.{suffix}'
        (dist/name).write_bytes(raw)
        return name
    def asset(value):
        return asset_bytes(encoded(value))
    from mathbench.registry import INITIAL_TASKS, load_task
    from scripts.result_table import display
    from scripts.website_figures import project, grid

    def approximation(value):
        return float(display(value, digits=16))

    def score(run, program, **assets):
        return {
            'program': program, 'objective': str(run['objective']),
            'objective_approx': approximation(run.get('objective_value', run['objective'])),
            'combined_score': run.get('combined_score'),
            'verification_status': run.get('verification_status'),
            **assets,
        }

    def bilingual(labels):
        return set(labels) == {'en', 'zh'} and all(
            isinstance(label, str) and label.strip() for label in labels.values()
        )

    catalog = read(checkout/'catalog.json')
    index, catalog = migrate_task_ids(checkout, index, catalog)
    labels = catalog['tasks']
    categories = {}
    for group in catalog['groups']:
        if not bilingual(group['name']) or not group['tasks']:
            raise ValueError(f"Incomplete catalog group: {group}")
        for tid in group['tasks']:
            if tid in categories:
                raise ValueError(f"Duplicate catalog task: {tid}")
            categories[tid] = group['name']
    if set(categories) != set(INITIAL_TASKS) or set(labels) != set(INITIAL_TASKS):
        raise ValueError("Catalog must cover all official tasks")

    previous = {task['id']: task for task in (*index['tasks'], *index.get('archived_tasks', []))}
    tasks = []
    for number, (tid, category) in enumerate(categories.items(), start=1):
        fields = ('name', 'description', 'metric')
        if 'detail' in labels[tid]:
            fields += ('detail',)
        for field in fields:
            if not bilingual(labels[tid].get(field, {})):
                raise ValueError(f"{tid}: missing bilingual {field}")
        if 'benchmark_note' in labels[tid] and not bilingual(labels[tid]['benchmark_note']):
            raise ValueError(f"{tid}: missing bilingual benchmark note")
        folder = ROOT/'tasks'/tid.lower()
        metadata = load_task(tid)
        official, = metadata['configurations']
        sota = read(folder/'data/bestknown.json')['configurations']
        old = previous.get(tid, {})
        existing = {c['id']: c for c in old.get('configurations', [])}
        task = dict(id=tid, number=number, **labels[tid], category=category, configurations=[],
                    archived_configurations=[])
        tasks.append(task)
        task_template = next((read(dist/c['asset']).get('drawing_template')
                              for c in existing.values()
                              if read(dist/c['asset']).get('drawing_template')), None)
        for config in metadata['configurations']:
            cid = config['id']
            params = config['parameters']
            path = f'data/configurations/{cid}.json'
            data = read(dist/path) if (dist/path).exists() else {'runs': [], 'records': {}}
            runs = data['runs']
            record = sota[cid]
            previous_public = data.get('sota', {}).get('run') or {}
            best = best_record_path(folder/'data')
            saved = read_best_record(best)
            result = saved['result']
            provenance = saved['provenance']
            if (provenance.get('status') not in ('reviewed_by_sol', 'accepted_by_sol')
                    or result['validity'] != 1 or result['config_id'] != cid):
                raise ValueError(f'Unreviewed saved result: {cid}')

            template = data.get('drawing_template') or task_template

            def construction(run, program, witness_path):
                if witness_path is None or not resolve_witness_path(witness_path).is_file():
                    raise ValueError(f'{cid}: missing {program} witness')
                source_assets = {
                    'T083': folder / 'data/source/sequence_130000.txt.gz',
                    'T096': folder / 'data/human/monalisa_5757191.tour.gz',
                }
                if program == 'sota' and witness_path == source_assets.get(tid):
                    reference = importlib.import_module(f'tasks.{tid.lower()}.reference')
                    solution = reference.run_code()
                    raw = encoded(solution)
                else:
                    raw = read_witness_bytes(witness_path)
                    solution = json.loads(raw)
                witness = asset_bytes(raw, 'jsonraw')
                if tid == 'T040' and len(solution['words'][0]) != 3:
                    projection = grid(solution['words'], 'Independent-set words', '独立集的元组', categorical=True)
                elif template:
                    projection = visual(tid, solution, params, read(dist/template))
                else:
                    projection = project(tid, solution, params)
                return score(run, program, witness=witness, visual=asset(projection))

            own = construction(result, 'own', best)
            own.update(result=asset(result), evidence=asset(provenance))
            initial = saved['initial_result']
            if initial_witnesses and (initial_witnesses/cid).is_dir():
                initial_folder = initial_witnesses/cid
                checked = read(initial_folder/'result.json')
                if checked['validity'] != 1 or checked['objective'] != initial['objective']:
                    raise ValueError(f'{cid}: initial witness does not match the release score')
                initial_path = initial_folder/'solution.json'
            else:
                initial_path = dist/runs[0]['witness'] if runs and runs[0].get('witness') else None
            runs[:] = [construction(initial, 'init_program', initial_path)]
            public = record['verification']['run']
            assert public['validity'] == 1, cid
            if previous_public.get('objective') == str(public['objective']) and previous_public.get('witness'):
                witness_path = dist/previous_public['witness']
            else:
                reproduced = record.get('best_reproduced')
                reproduced_witness = reproduced.get('witness') if isinstance(reproduced, dict) else None
                witness_name = record['verification'].get('witness') or record.get('witness') or reproduced_witness
                witness_path = folder/witness_name if isinstance(witness_name, str) else None
            public_run = construction(public, 'sota', witness_path)
            source = record.get('public_source') or record.get('best_public') or {}
            if isinstance(source, str):
                source = {'source': source}
            public_source = dict(source) if isinstance(source, dict) else {}
            reproduced = record.get('best_reproduced')
            if not public_source.get('url') and isinstance(reproduced, dict) and reproduced.get('url'):
                public_source['url'] = reproduced['url']
            reported = record.get('highest_reported') or {}
            if reported:
                source = reported.get('source') or public_source
                if isinstance(source, str):
                    source = {'source': source, 'url': reported.get('url') or public_source.get('url')}
                reported = {'value': str(reported['value']), 'value_approx': approximation(reported['value']),
                            'source': source}
            replay = {'record': {'public_source': public_source,
                                  'public_value': str(record['public_value']) if record.get('public_value') is not None else None,
                                  'highest_reported': reported or None},
                      'run': public_run}
            if record.get('public_value') is not None:
                replay['public_value_approx'] = approximation(record['public_value'])
            view = dict(id=cid, task_id=tid, parameters=params, direction=config['direction'],
                        runs=runs, sota=replay, own=own)
            data.update(view)
            task['configurations'].append({**view, 'asset': path,
                'gallery_visual': public_run['visual']})
            (dist/path).write_bytes(encoded(data))
            own_records.append({'task_id':tid,'config_id':cid,**own})
    index.update(tasks=tasks, archived_tasks=[], version='1.0.0',
                 date=datetime.now(timezone.utc).date().isoformat(), own_result_count=len(own_records),
                 counts=dict(tasks=len(tasks), configurations=len(own_records), runs=sum(len(c['runs']) for t in tasks for c in t['configurations']),
                             categories=len({task['category']['en'] for task in tasks})))
    from scripts.rsi_comparison import known_comparison, sota_relation
    from mathbench.registry import load_config
    recent = []
    for entry in catalog.get('recent_searches', []):
        tid = entry['task_id']
        config = load_config(tid)
        baseline = read(ROOT / entry['baseline'])
        if baseline['task_id'] != tid or baseline['config_id'] != config['id']:
            raise ValueError(f'{tid}: recent-search baseline uses another configuration')
        own = next(row for row in own_records if row['task_id'] == tid)
        old_value, new_value = Fraction(str(baseline['old_objective'])), Fraction(own['objective'])
        gain = old_value - new_value if config['direction'] == 'minimize' else new_value - old_value
        if gain <= 0:
            raise ValueError(f'{tid}: recent-search row must show a reviewed improvement')
        known = known_comparison(read(ROOT/'tasks'/tid.lower()/'data/bestknown.json'), config)
        recent.append(dict(task_id=tid, config_id=config['id'], phase=entry['phase'],
                           direction=config['direction'], old_objective=str(baseline['old_objective']),
                           new_objective=own['objective'], known_best=known['known_best'],
                           old_approx=approximation(baseline['old_objective']), new_approx=own['objective_approx'],
                           known_approx=approximation(known['known_best']) if known['known_best'] is not None else None,
                           gain_approx=float(gain),
                           known_source=known.get('known_best_source'), gain=str(gain),
                           gain_percent=float(gain / abs(old_value) * 100) if old_value else None,
                           method=entry['method'], baseline=asset(baseline), evidence=own['evidence'],
                           sota_relation=sota_relation(own['objective'], known['known_best'], config['direction'])))
    index['recent_searches'] = recent
    (dist/'data/index.json').write_bytes(encoded(index))
    (dist/'data/own_results.json').write_bytes(encoded({'updated':index['date'],'count':len(own_records),'results':own_records}))
    # Export the current verified search results.
    csv_path = dist/'data/results.csv'
    fields = ['task_id', 'configuration', 'program', 'direction', 'objective', 'score', 'verification']
    rows = []
    for r in own_records:
        data = next(c for t in index['tasks'] for c in t['configurations'] if c['id']==r['config_id'])
        rows.append(dict(task_id=r['task_id'],configuration=r['config_id'],program='own',direction=data['direction'],objective=r['objective'],score=r['combined_score'],verification=r['verification_status']))
    with csv_path.open('w', newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields,lineterminator=chr(10));writer.writeheader();writer.writerows(rows)
    configurations = {c['asset'] for task in tasks for c in task['configurations']}
    assets = set(active_assets(index))
    for path in configurations:
        assets.update(active_assets(read(dist/path)))
    for folder, active in (('assets', assets), ('configurations', configurations)):
        for path in (dist/'data'/folder).iterdir():
            if path.is_file() and path.relative_to(dist).as_posix() not in active:
                path.unlink()
    manifest = {str(p.relative_to(dist/'data')):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((dist/'data').rglob('*')) if p.is_file() and p.name!='manifest.json'}
    (dist/'data/manifest.json').write_bytes(encoded(manifest))
    print(f'Updated {len(own_records)} verified best results and construction figures.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout',type=Path,default=ROOT/'website')
    parser.add_argument('--initial-witnesses', type=Path,
                        help='Directory with checked initial results and solutions for new or updated configs')
    args = parser.parse_args()
    update(args.checkout, args.initial_witnesses)

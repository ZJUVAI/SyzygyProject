# SyzygyProject v1.0

A benchmark for mathematical constructions with 100 tasks and one official configuration per task.

Task IDs run from `T001` to `T100`, grouped by research direction and then
by similar mathematical objects and constraints. See the [task catalog](tasks/CATALOG.md)
for the order and previous IDs. The [ID mapping](tasks/task_id_migration.json)
records the change from revision `c9f9355` on 2026-11-17.
Use the matching Git revision to replay earlier run archives. Historical source
paths and hashes in saved provenance still describe the original search programs.

- `tasks/` contains one package per task.
- `mathbench/` contains the runner and evaluation tools.
- `scripts/` contains search, audit, reporting, and website update commands.

## Setup

Use Python 3.11 or later on Linux or macOS.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-lock.txt
```

## Run and verify

```sh
python -m mathbench list
python scripts/search.py run T073
python scripts/search.py resume
python scripts/search.py audit
python scripts/result_table.py --highlight-best
python -m pytest tests tasks -q
```

Each task's `task.json` holds its one official configuration. Its top level contains the runner entry points, checker, and tests. `data/` holds inputs, comparison constructions, source records, and implementation notes. `data/bestknown.json` records published results and source evidence. `data/results.json` stores the initial score and the best replayable result, with its construction and provenance. Large result files use `data/results.json.gz`. Seeded search evidence is in `data/search/`.

The runner saves temporary results in each task's `runs/` directory. To replay a saved construction, pass its task and witness path.

```sh
python -m mathbench replay T002 tasks/t002/data/results.json
```

Some search programs require a C++17 compiler (`g++`). Replay of a saved JSON construction uses Python. Linux applies a 4 GiB address-space limit to workers. On macOS, the runner records that this limit is disabled.

## Cooperative search on one task

Assign three agents to one official task at a time. Freeze the old program's
score and the reproduced human baseline before search. Give each agent a
different search method and a separate directory and CPU. Share only authorized
self-search constructions; comparison witnesses remain outside agent input.

After each agreed search interval, exchange the best strictly checked
construction, method, parameters, cost, and failed ideas. Record the exchange
in the task's `runs/` directory. Each agent then records which shared finding
it will use and continues with a distinct method. Retain source versions and
starting constructions for every round.

The task endpoint is a main-reviewed result that strictly exceeds the frozen
old program or the reproduced human baseline, in the configured objective
direction. Do not move these thresholds during a task. The same-configuration
public best remains a separate comparison and a further target. Completing
this endpoint does not prove optimality or establish a public record.

## Breadth and depth search

Run the same search schedule on all 100 tasks:

```sh
.venv/bin/python scripts/rsi.py --label trial_01 --breadth-seconds 5 --depth-seconds 30 --rounds 2 --seeds 0 1
```

Use `--tasks T001 T002` to select tasks. Repeat the same command to resume
completed attempts. Use a new label when changing search settings.
Use `--cpu 2` to select an available CPU. Assign a different CPU to each
concurrent campaign; each evaluation still uses one thread.
The first pass runs each initial program, baseline, and seeded evolution program.
Depth rounds visit tasks with gains first, then visit all remaining tasks.
They alternate continuation from this campaign's best valid construction with
fresh starts. A program may ignore the optional warm start.

The schedule does not load saved comparison constructions. The local runner
does not block candidate filesystem access. These runs are AI-assisted local
searches, with task-specific programs. They do not establish model isolation,
cross-task generalization, or public records. Program changes still require an
agent or developer; the schedule itself selects constructions and search budgets.

Each task stores attempts, source copies, hashes, seeds, budgets, results, and
replay evidence in `runs/rsi_<label>/`. Imports use the current checkout; restore
the recorded source versions before regenerating a construction. Saved witnesses
can be replayed directly. Search cutoffs depend on machine speed. Each attempt
has separate hard limits of 300 seconds for generation and 60 seconds for
verification. A full campaign can take several hours. Failed attempts remain
failed. A strictly valid candidate remains pending main review; the schedule
does not change `data/results.json` or task acceptance.
For a short trial, use `--generation-seconds 45`. This records an explicit
lower hard limit, including for programs that ignore the exploration cutoff.
Use `--verification-seconds` to set a lower verification limit when needed.

Use `scripts/rsi_report.py --prefix rsi_trial_01` to compare results with saved
scores. The report compares exact rational values where available. It does not
combine task scores. `scripts/review_rsi.py --prefix rsi_trial_01` independently
checks improvements, ignored score fields, damaged constructions, and the
initial, baseline, and human programs. After main review, `--promote` preserves
the previous record and saves an improved construction in `data/results.json`.

For another set of rounds, freeze the old records before running searches:

```sh
.venv/bin/python scripts/rsi_comparison.py --label rsi_next --freeze --output tasks/t001/runs/rsi_next/comparison.json
.venv/bin/python scripts/rsi_rounds.py --label rsi_next --cpu 4 --seconds 2 4 8
.venv/bin/python scripts/rsi_comparison.py --label rsi_next --output tasks/t001/runs/rsi_next/comparison.json
```

The repeat command runs every task once per listed budget. It alternates fresh
starts with continuation from prior RSI witnesses where the program supports
that input. `--shards 4 --shard 0` selects one of four disjoint task groups;
use shard IDs 0 through 3 on different CPUs to cover all tasks concurrently.
Each attempt retains the 60-second verification limit. The default generation
limit is explicitly reduced to 30 seconds for this screening command. Programs
that ignore soft time budgets can still time out; those attempts stay failed.

The comparison command writes JSON and CSV. Its main columns are the known
public best for the same configuration, the score frozen before the rounds,
and the current reviewed best. Public results include human, AI-assisted, and
undisclosed origins. Each record retains its source, scope, and verification
state. A numerical lead over an archived value triggers source review; it
does not establish a new public record. Decimal comparisons allow half the
last reported decimal unit and a relative tolerance of 1e-10. Exact integer
and fraction records use exact comparisons. The human-method normalization
stays frozen. A candidate awaiting review cannot replace the reviewed best.
Freezing again with the same label does not overwrite the old scores.

Task-specific parameter sweeps are saved under each task's `runs/` directory.
Record the parameter set, seeds, starting witness, budget, and source package
for every attempt. Compare parameter sets with the same starts and seeds in
each round, remove weak settings, then increase the budget. Evaluate the value
of a search component by rerunning the same setting with that component off.
Such exploratory comparisons do not establish generalization across tasks.

See the [task interface](tasks/CONTRACT.md) and [repository guidelines](AGENTS.md).

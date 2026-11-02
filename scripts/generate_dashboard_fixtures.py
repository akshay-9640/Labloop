"""Generate the declared offline development exports; never call a model."""

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from labloop.dashboard import write_dashboard
from labloop.engine import RunConfig, advance, new_state
from labloop.storage import RunStore


def main():
    run_root = ROOT / 'runs/c06-dashboard-fixtures-v1'
    destination = ROOT / 'docs/dashboard-fixtures'
    receipt = ROOT / 'docs/verification/c06-dashboard-fixtures.json'
    specs = [
        ('snar-empty', 43000, 'clean', 12, 0, 6000.0),
        ('snar-recovery', 43001, 'recovery', 12, 12, 6000.0),
        ('snar-unattainable', 43002, 'unattainable', 8, 8, 13000.0),
    ]
    if receipt.exists() or any((run_root / spec[0]).exists() or
                               (destination / (spec[0] + '.json')).exists() for spec in specs):
        raise ValueError('Preserve existing fixtures/runs; generate a new version explicitly.')
    results = []
    for name, seed, scenario, budget, steps, target in specs:
        config = RunConfig(benchmark='snar', planner='compass-search', seed=seed,
                           scenario=scenario, experiment_budget=budget, target=target,
                           stop_on_target=False)
        with RunStore(run_root / name) as store:
            store.initialize(new_state(config))
            if steps:
                advance(store, steps)
        output = destination / (name + '.json')
        payload = write_dashboard(run_root / name, output)
        results.append({'file': str(output.relative_to(ROOT)),
                        'sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
                        'seed': seed, 'attempts': payload['campaign']['attempts'],
                        'status': payload['campaign']['status'],
                        'measurements': payload['summary']['measurements'],
                        'failures': payload['summary']['failures'],
                        'model_request_attempts': payload['model_usage']['request_attempts']})
    source_paths = [Path(__file__).relative_to(ROOT), Path('labloop/dashboard.py'),
                    Path('labloop/storage.py'), Path('labloop/engine.py'),
                    Path('labloop/science/snar.py'), Path('labloop/science/optimizer.py')]
    result = {'kind': 'offline_dashboard_development_fixtures', 'date': '2026-10-27',
              'command': 'python3 scripts/generate_dashboard_fixtures.py',
              'noise_level_percent': 0, 'paid_calls': 0,
              'seeds_are_examined_development_cases': True, 'fixtures': results,
              'source_sha256': {str(path): hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
                                for path in source_paths}}
    receipt.parent.mkdir(parents=True, exist_ok=True)
    with receipt.open('x', encoding='utf-8') as handle:
        json.dump(result, handle, indent=2, allow_nan=False)
        handle.write('\n')
    print(json.dumps(result['fixtures'], indent=2))


if __name__ == '__main__':
    main()

"""Reproduce a saved PDF patch offline; never reads keys or calls providers."""
import argparse
from datetime import datetime, timezone
import difflib
import json
from pathlib import Path
import shutil

from pdf_space_pilot import ROOT, TARGET, EVALUATOR, PatchProposal, apply, digest, measure, save


def recheck(vendor, samples, proposal_path, output):
    if output.exists():
        raise ValueError('Use a new output directory; previous evidence is preserved.')
    data = json.loads(proposal_path.read_text())
    proposal = PatchProposal(**data.get('proposal', data))
    source = (vendor / TARGET).read_text()
    patched = apply(source, proposal)
    output.mkdir(parents=True)
    for name in ('minimal_bug.pdf', 'minimal_ok.pdf', 'xetex_lato.pdf'):
        shutil.copy2(samples / name, output / name)
    save(output / 'plan.json', {'kind': 'offline_saved_proposal_recheck',
        'created_at_utc': datetime.now(timezone.utc).isoformat(), 'new_paid_calls': 0,
        'proposal_sha256': digest(proposal_path.read_bytes()), 'proposal': data.get('proposal', data),
        'target_before_sha256': digest(source), 'target_after_sha256': digest(patched),
        'filter_sha256': digest((ROOT / 'scripts/pdf_space_pilot.py').read_bytes()),
        'evaluator_sha256': digest(EVALUATOR.read_bytes()),
        'recheck_driver_sha256': digest(Path(__file__).read_bytes()),
        'sample_sha256': {p.name: digest(p.read_bytes()) for p in output.glob('*.pdf')},
        'validation_policy': 'Unchanged original 26-check suite; run once after 3 search checks.'})
    candidate = output / 'candidate'
    shutil.copytree(vendor / 'pypdf', candidate / 'pypdf', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    (candidate / TARGET).write_text(patched)
    (output / 'candidate.patch').write_text(''.join(difflib.unified_diff(
        source.splitlines(True), patched.splitlines(True), fromfile='a/'+str(TARGET), tofile='b/'+str(TARGET))))
    search = measure(output, candidate, 'search')
    save(output / 'search.json', search)
    validation = measure(output, candidate, 'validation') if search.get('failed') == 0 else None
    if validation is not None:
        save(output / 'validation.json', validation)
    result = {'status': 'verified_local_repair' if search.get('failed') == 0 and validation and validation.get('failed') == 0 else 'not_verified',
        'search_passed': search.get('passed'), 'search_checks': search.get('checks'),
        'validation_passed': validation.get('passed') if validation else None,
        'validation_checks': validation.get('checks') if validation else None,
        'new_paid_calls': 0, 'target_after_sha256': digest(patched)}
    save(output / 'outcome.json', result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--vendor', required=True, type=Path)
    parser.add_argument('--samples', required=True, type=Path)
    parser.add_argument('--proposal', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = recheck(args.vendor.resolve(), args.samples.resolve(), args.proposal.resolve(), args.output.resolve())
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['status'] == 'verified_local_repair' else 1)

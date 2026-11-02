"""Publication boundary checks: private/media exclusion, symlinks and tampering."""
import importlib.util
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

SCRIPT=Path(__file__).resolve().parents[1]/'scripts/prepare_submission.py'
SPEC=importlib.util.spec_from_file_location('curated_submission',SCRIPT)
submission=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(submission)


class SubmissionBoundaryTests(unittest.TestCase):
    def fixture(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name)/'source';root.mkdir()
        for name in ['LICENSE','THIRD_PARTY_NOTICES.md','pyproject.toml','labloop/engine.py',
                     'scripts/public_repair_references.json','scripts/check_dashboard_browser.mjs',
                     'tests/example.py','web/index.html']:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('{}' if p.suffix=='.json' else 'public fixture\n')
        stack=ExitStack();self.addCleanup(stack.close)
        for attr in ['DOCS','DATA','EVIDENCE']:stack.enter_context(patch.object(submission,attr,()))
        stack.enter_context(patch.object(submission,'public_summaries',return_value={'README.md':'public README\n'}))
        return root,root.parent/'public'

    def test_private_storage_recordings_and_transcripts_are_never_selected(self):
        root,out=self.fixture()
        for name in ['.local/keys/meta.key','.local/usage.sqlite3','runs/voice.m4a',
                     'runs/transcript-original.json','voice.mp4','transcript.txt','portfolio.txt']:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('private fixture only')
        manifest=submission.prepare(out,root)
        self.assertIn('labloop/engine.py',manifest['files'])
        self.assertFalse(any('transcript' in n or n.endswith(('.m4a','.mp4','.sqlite3','.key')) for n in manifest['files']))
        self.assertEqual(submission.check(out),len(manifest['files']))

    def test_symlinked_source_is_rejected_before_output_creation(self):
        root,out=self.fixture();p=root/'labloop/engine.py';p.unlink()
        outside=root.parent/'outside.py';outside.write_text('must not enter publication')
        p.symlink_to(outside)
        with self.assertRaisesRegex(ValueError,'symlinked'):submission.prepare(out,root)
        self.assertFalse(out.exists())

    def test_credential_material_in_selected_source_fails_before_output_creation(self):
        root,out=self.fixture()
        marker='-----BEGIN '+'PRIVATE KEY-----'
        (root/'labloop/engine.py').write_text(marker)
        with self.assertRaisesRegex(ValueError,'Private-key material'):submission.prepare(out,root)
        self.assertFalse(out.exists())

    def test_manifest_detects_tampering_extra_media_and_refuses_overwrite(self):
        root,out=self.fixture();submission.prepare(out,root)
        with self.assertRaises(ValueError):submission.prepare(out,root)
        original=(out/'README.md').read_text();(out/'README.md').write_text('modified source')
        with self.assertRaisesRegex(ValueError,'Manifest mismatch'):submission.check(out)
        (out/'README.md').write_text(original)
        (out/'recording.m4a').write_bytes(b'not real audio')
        with self.assertRaisesRegex(ValueError,'extra files'):submission.check(out)


if __name__=='__main__':unittest.main()

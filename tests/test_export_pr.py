"""Tests for the new `export-pr` and `init-action` recorder.py subcommands."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import sqlite3

ROOT = Path(__file__).resolve().parent.parent
RECORDER_PY = str(ROOT / 'recorder.py')


class ExportPrTests(unittest.TestCase):
    """export-pr tests against fixture repos + fixture db."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', 'config', 'user.name', 't'], check=True, cwd=self.repo)
        subprocess.run(['git', 'config', 'user.email', 't@t'], check=True, cwd=self.repo)
        # Create two initial commits so that HEAD~1 is valid for export-pr tests
        (self.repo / 'retry.py').write_text('attempts = 1\n')
        subprocess.run(['git', '-C', str(self.repo), 'add', '.'], check=True, cwd=self.repo)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-qm', 'initial'], check=True, cwd=self.repo)
        (self.repo / 'retry.py').write_text('attempts = 2\n')
        subprocess.run(['git', '-C', str(self.repo), 'add', '.'], check=True, cwd=self.repo)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-qm', 'second'], check=True, cwd=self.repo)
        self.db_path = Path(self.tmp.name) / 'state' / 'history.sqlite3'
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        sys.path.insert(0, str(ROOT))
        import recorder as r
        self.r = r
        self.db = self.r.connect(str(self.db_path))
        self.r.initialize(self.db, self.repo)
        self.db.close()
        self.db = self.r.connect(str(self.db_path))

    def _commit(self, message, files=None):
        if files:
            for f, content in files.items():
                (self.repo / f).write_text(content + '\n')
            subprocess.run(['git', '-C', str(self.repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-qm', message], check=True)

    def _edit(self, prompt, content, name='Edit'):
        self.r.record(self.db, dict(cwd=str(self.repo), session_id='session1',
                      prompt_id='p1', hook_event_name='UserPromptSubmit',
                      prompt=prompt))
        self.r.record(self.db, dict(cwd=str(self.repo), session_id='session1',
                      prompt_id='p1', hook_event_name='PreToolUse',
                      tool_use_id='t1', tool_name=name,
                      tool_input={'file_path': str(self.repo / 'retry.py')}))
        (self.repo / 'retry.py').write_text(content + '\n')
        self.r.record(self.db, dict(cwd=str(self.repo), session_id='session1',
                      prompt_id='p1', hook_event_name='PostToolUse',
                      tool_use_id='t1', tool_name=name))

    def test_export_pr_no_prompts_default(self):
        """export-pr with no --include-prompts: prompt text and notes absent; 'no recorded prompt' for empty."""
        self._edit('test prompt', 'attempts = 3')
        self._edit('second prompt', 'attempts = 4')
        out = Path(self.tmp.name) / 'out.md'
        result = subprocess.run(
            [sys.executable, RECORDER_PY, '--db', str(self.db_path), 'export-pr', 'HEAD~1', '--repo', str(self.repo), '--out', str(out)],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        text = out.read_text()
        self.assertIn('PR Provenance: ', text)
        # Header says redacted
        self.assertIn('Prompt text and notes are redacted', text)
        # No prompt text should appear
        self.assertNotIn('prompt:', text.lower())
        # Files with no recorded evidence should show "NO RECORDED PROMPT"
        self.assertIn('NO RECORDED PROMPT', text)
        # Printed path on stdout
        self.assertIn(str(out.resolve()), result.stdout)

    def test_export_pr_include_prompts(self):
        """export-pr with --include-prompts: prompt text and notes present and truncated."""
        self._edit('my three-stage change', 'attempts = 3')
        self._edit('another change', 'attempts = 5')
        # Record the changes as a commit so that export-pr can match
        # recorded after-snapshots to committed git blobs exactly.
        self._commit('record three-stage change', files={'retry.py': 'attempts = 3'})
        # Add a note to the recorded change so it appears in the output
        self.db.execute('INSERT INTO notes(kind,target,body,at) VALUES(?,?,?,?)',
                        ('change', '1', 'my three-stage change note', int(time.time())))
        out = Path(self.tmp.name) / 'out.md'
        result = subprocess.run(
            [sys.executable, RECORDER_PY, '--db', str(self.db_path), 'export-pr', 'HEAD~1', '--repo', str(self.repo), '--out', str(out), '--include-prompts'],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        text = out.read_text()
        self.assertIn('PR Provenance: ', text)
        # Header says prompts included
        self.assertIn('Prompt text and notes are included', text)
        # Prompt text should appear
        self.assertIn('my three-stage change', text)
        # Notes should appear
        self.assertIn('note:', text.lower())
        # Printed path on stdout
        self.assertIn(str(out.resolve()), result.stdout)

    def test_export_pr_no_recorded_evidence_label(self):
        """A changed file with no recorded evidence gets the 'no recorded prompt' label."""
        self._edit('test', 'attempts = 3')
        # other.py was written outside any recorded session
        (self.repo / 'other.py').write_text('y = 2\n')
        self._commit('add other.py', files={'other.py': 'y = 2'})
        out = Path(self.tmp.name) / 'out.md'
        result = subprocess.run(
            [sys.executable, RECORDER_PY, '--db', str(self.db_path), 'export-pr', 'HEAD~1', '--repo', str(self.repo), '--out', str(out)],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        text = out.read_text()
        self.assertIn('NO RECORDED PROMPT for this file', text)

    def test_export_pr_with_out_flag(self):
        """--out flag writes to the specified path (including parent dirs)."""
        self._edit('test', 'attempts = 3')
        out = Path(self.tmp.name) / 'sub' / 'dir' / 'out.md'
        result = subprocess.run(
            [sys.executable, RECORDER_PY, '--db', str(self.db_path), 'export-pr', 'HEAD~1', '--repo', str(self.repo), '--out', str(out)],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(out.exists())
        self.assertIn(str(out.resolve()), result.stdout)

    def test_export_pr_base_head_refs(self):
        """export-pr with explicit base and head refs."""
        self._edit('test', 'attempts = 3')
        subprocess.run(['git', '-C', str(self.repo), 'checkout', '-b', 'feature'], check=True)
        (self.repo / 'extra.py').write_text('z = 1\n')
        self._commit('add extra.py', files={'extra.py': 'z = 1'})
        subprocess.run(['git', '-C', str(self.repo), 'checkout', 'master'], check=True)
        out = Path(self.tmp.name) / 'out.md'
        result = subprocess.run(
            [sys.executable, RECORDER_PY, '--db', str(self.db_path), 'export-pr', 'master', 'feature', '--repo', str(self.repo), '--out', str(out)],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        text = out.read_text()
        self.assertIn('PR Provenance: master..feature', text)


class InitActionTests(unittest.TestCase):
    """init-action tests."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', 'config', 'user.name', 't'], check=True, cwd=self.repo)
        subprocess.run(['git', 'config', 'user.email', 't@t'], check=True, cwd=self.repo)

    def _commit(self, message, files=None):
        if files:
            for f, content in files.items():
                (self.repo / f).write_text(content + '\n')
            subprocess.run(['git', '-C', str(self.repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'commit', '-qm', message], check=True)

    def test_init_action_writes_workflow(self):
        """init-action writes the workflow file."""
        out = self.repo / '.github' / 'workflows' / 'sylp-provenance.yml'
        result = subprocess.run(
            [sys.executable, RECORDER_PY, 'init-action', '--repo', str(self.repo)],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        self.assertTrue(out.exists())
        text = out.read_text()
        self.assertIn('name: sylp Provenance', text)
        self.assertIn('on:', text)
        self.assertIn('pull_request:', text)
        self.assertIn('types: [opened, synchronize]', text)
        self.assertIn('actions/checkout@v4', text)
        self.assertIn('sylp-provenance.md', text)

    def test_init_action_fork_guard(self):
        """init-action workflow has fork guard condition."""
        result = subprocess.run(
            [sys.executable, RECORDER_PY, 'init-action', '--repo', str(self.repo)],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        text = (self.repo / '.github' / 'workflows' / 'sylp-provenance.yml').read_text()
        self.assertIn('github.event.pull_request.head.repo.full_name', text)
        self.assertIn('github.repository', text)

    def test_init_action_github_script_comment(self):
        """init-action workflow uses github-script for comment."""
        result = subprocess.run(
            [sys.executable, RECORDER_PY, 'init-action', '--repo', str(self.repo)],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        text = (self.repo / '.github' / 'workflows' / 'sylp-provenance.yml').read_text()
        self.assertIn('actions/github-script@v7', text)

    def test_init_action_job_summary_step(self):
        """init-action workflow has job summary step for forks."""
        result = subprocess.run(
            [sys.executable, RECORDER_PY, 'init-action', '--repo', str(self.repo)],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        text = (self.repo / '.github' / 'workflows' / 'sylp-provenance.yml').read_text()
        self.assertIn('$GITHUB_STEP_SUMMARY', text)

    def test_init_action_missing_file_handling(self):
        """init-action handles missing sylp-provenance.md gracefully."""
        result = subprocess.run(
            [sys.executable, RECORDER_PY, 'init-action', '--repo', str(self.repo)],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        text = (self.repo / '.github' / 'workflows' / 'sylp-provenance.yml').read_text()
        self.assertIn('No sylp-provenance.md was committed', text)

    def test_init_action_refuses_without_force(self):
        """init-action refuses to overwrite existing workflow without --force."""
        # Run once to create the file
        subprocess.run(
            [sys.executable, RECORDER_PY, 'init-action', '--repo', str(self.repo)],
            capture_output=True, text=True, check=True)
        # Second run without --force should fail
        result = subprocess.run(
            [sys.executable, RECORDER_PY, 'init-action', '--repo', str(self.repo)],
            capture_output=True, text=True, check=False)
        self.assertNotEqual(result.returncode, 0)

    def test_init_action_overwrites_with_force(self):
        """init-action overwrites existing workflow with --force."""
        # First run creates the file
        subprocess.run(
            [sys.executable, RECORDER_PY, 'init-action', '--repo', str(self.repo)],
            capture_output=True, text=True, check=True)
        # Second run with --force should succeed
        result = subprocess.run(
            [sys.executable, RECORDER_PY, 'init-action', '--repo', str(self.repo), '--force'],
            capture_output=True, text=True, check=True)
        self.assertEqual(result.returncode, 0)
        self.assertTrue((self.repo / '.github' / 'workflows' / 'sylp-provenance.yml').exists())


class PluginChangeTests(unittest.TestCase):
    """Ensure the plugin byte-identical copy test still passes."""

    def test_plugin_copies_identical(self):
        from test_plugins import TestPluginDirs
        t = TestPluginDirs()
        t.test_shared_code_copies_are_identical()


if __name__ == '__main__':
    unittest.main()

"""Tests for the new `export-pr` and `init-action` recorder.py subcommands."""
import json
import os
import re
import shutil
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


# ──────────────────────────────────────────────────────────────────────
# YAML / template guards
# ──────────────────────────────────────────────────────────────────────

def _extract_script_block(yaml_text):  # helper for several tests below
    """Extract the script: | literal-block from the generated workflow YAML."""
    import re
    lines = yaml_text.splitlines()
    in_block = False
    block_lines = []
    block_indent = None
    for line in lines:
        if not in_block:
            m = re.match(r"^(\s*)script: \|\s*$", line)
            if m:
                in_block = True
                block_indent = len(m.group(1))
                continue
        if in_block:
            stripped = line.rstrip()
            if stripped == "":
                break
            line_indent = len(line) - len(line.lstrip())
            if line_indent <= block_indent:
                break
            block_lines.append(line)
    return "\n".join(block_lines)


def _run_node_harness(script_text, read_returns, paginate_returns, has_existing):
    """Run the extracted github-script body under Node with a mock harness.

    Returns (create_count, update_count, create_starts_with_marker, update_starts_with_marker).
    - read_returns: either a string (content sylp-provenance.md should return) or None/null (should throw)
    - paginate_returns: list of comment objects (each {body: str})
    - has_existing: boolean - whether a matching existing comment is found
    """
    import subprocess, json, os, tempfile
    # Write a temporary Node.js harness script
    harness_path = os.path.join(tempfile.mkdtemp(), "harness.js")
    with open(harness_path, "w") as f:
        f.write(r"""
(async () => {
  const fs = require('fs');
  // Record calls
  const createCommentCalls = [];
  const updateCommentCalls = [];

  // Mock fs.readFileSync based on environment
  const readMode = process.env.READ_MODE;
  if (readMode === "throw") {
    // Leave fs.readFileSync as-is; the test script will throw on sylp-provenance.md
  } else if (readMode === "return-string") {
    const orig = fs.readFileSync;
    fs.readFileSync = function(path, enc) {
      if (path === 'sylp-provenance.md') {
        const arg = process.env.READ_STRING;
        return arg !== undefined ? arg : orig(path, enc);
      }
      return orig(path, enc);
    };
  }

  const github = {};
  // Mock github.paginate
  const paginateReturns = JSON.parse(process.env.PAGINATE_RETURNS || "[]");
  github.paginate = async function(method, params) {
    return paginateReturns;
  };
  github.paginate = async function(method, params) {
    return paginateReturns;
  };

  // Mock github.rest.issues.createComment / updateComment
  github.rest = github.rest || {};
  github.rest.issues = github.rest.issues || {};
  const createCommentOrig = github.rest.issues.createComment;
  const updateCommentOrig = github.rest.issues.updateComment;
  const invalidCalls = [];
  github.rest.issues.createComment = async function(comment) {
    createCommentCalls.push(comment);
    const required = ['owner', 'repo', 'issue_number', 'body'];
    const missing = required.filter(key => comment[key] === undefined || comment[key] === null);
    if (missing.length > 0) {
      invalidCalls.push({ type: 'create', missing });
    }
    return { id: Date.now() + Math.floor(Math.random()*1000) };
  };
  github.rest.issues.updateComment = async function(comment) {
    updateCommentCalls.push(comment);
    const required = ['owner', 'repo', 'comment_id', 'body'];
    const missing = required.filter(key => comment[key] === undefined || comment[key] === null);
    if (missing.length > 0) {
      invalidCalls.push({ type: 'update', missing });
    }
    return { id: comment.comment_id };
  };
  console.log("CREATE_COUNT:" + createCommentCalls.length);
  console.log("UPDATE_COUNT:" + updateCommentCalls.length);
  console.log("INVALID_COUNT:" + invalidCalls.length);
  if (invalidCalls.length > 0) {
    console.log("INVALID_DETAIL:" + JSON.stringify(invalidCalls));
  }

  // Context
  const ctx = {
    issue: { number: Number(process.env.ISSUE_NUMBER || "123") },
    repo: { owner: process.env.REPO_OWNER || "owner", repo: process.env.REPO_NAME || "repo" }
  };

  // --- Extract script block content and run it ---
  // The generated workflow's script body starts after "script: |"
  // We'll eval it inside an async IIFE. The script uses `const fs = require('fs')`
  // which already pulled in the mock fs above.
  const scriptBody = `\\n${process.env.SCRIPT_BLOCK}\\n`;
  // Remove leading/trailing whitespace noise but keep internal structure
  const cleaned = scriptBody.replace(/^\\n|\\n$/g, "").trim();
  // Wrap in async IIFE and eval
  try {
    await (async () => {
      // The script block itself defines const fs, let fileContent, etc.
      // It already has "const fs = require('fs')" at top, which got the mock above.
      // We just need to execute the relevant portion. Use eval within async context.
      // To avoid variable collisions, we run it as a function that captures its own scope.
      const body = cleaned;
      // Provide context object matching GitHub Actions github-script global
      // (the generated script uses context.repo.owner, context.issue.number, etc.)
      const context = {
        issue: { number: Number(process.env.ISSUE_NUMBER || "123") },
        repo: { owner: process.env.REPO_OWNER || "owner", repo: process.env.REPO_NAME || "repo" }
      };
      // Split by statements and run selectively, but simpler: just run the whole thing
      // as an IIFE expression since the script already is one conceptually.
      // Use new AsyncFunction to support top-level await, matching github-script behavior.
      const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
      const fn = new AsyncFunction(
        "require",
        "exports",
        "module",
        "context",
        "github",
        body
      );
      await fn(require, exports, module, context, github);
    })();
  } catch(e) {
    console.error("Script error:", e.message);
    console.error("Script stack:", e.stack);
  }

  // Determine if an existing comment matches the marker (simulated by paginate_returns having an entry)
  const existingComment = paginateReturns.find(c => /<!-- sylp-provenance -->/.test(c.body));

  // The script body internally decides create vs update based on fileContent + existingComment.
  // Since we've mocked the calls, we just report what was recorded.
  const createStartsWithMarker = createCommentCalls.length > 0
    && createCommentCalls[0].body.startsWith("<!-- sylp-provenance -->");
  const updateStartsWithMarker = updateCommentCalls.length > 0
    && updateCommentCalls[0].body.startsWith("<!-- sylp-provenance -->");

  console.log("CREATE_COUNT:" + createCommentCalls.length);
  console.log("UPDATE_COUNT:" + updateCommentCalls.length);
  console.log("CREATE_STARTS_MARKER:" + createStartsWithMarker);
  console.log("UPDATE_STARTS_MARKER:" + updateStartsWithMarker);
  if (updateCommentCalls.length > 0) {
    const c = updateCommentCalls[0];
    console.log("UPDATE_OWNER:" + c.owner);
    console.log("UPDATE_REPO:" + c.repo);
    console.log("UPDATE_COMMENT_ID:" + c.comment_id);
  }

  // Exit code: success if exactly one comment action was taken
  const total = createCommentCalls.length + updateCommentCalls.length;
  if (total === 1) {
    process.exit(0);
  } else {
    process.exit(1);
  }
})();
""")
    # Set environment variables for the harness
    env = os.environ.copy()
    env["READ_MODE"] = "return-string" if read_returns is not None else "throw"
    if read_returns is not None:
        env["READ_STRING"] = json.dumps(read_returns)  # string content for fs.readFileSync
    else:
        env.pop("READ_STRING", None)
    env["PAGINATE_RETURNS"] = json.dumps(paginate_returns)
    env["HAS_EXISTING_COMMENT"] = str(has_existing).lower()
    env["ISSUE_NUMBER"] = "123"
    env["REPO_OWNER"] = "owner"
    env["REPO_NAME"] = "repo"
    # Script block passed via environment; newlines preserved literally
    env["SCRIPT_BLOCK"] = script_text

    result = subprocess.run(
        ["node", harness_path],
        capture_output=True, text=True, env=env, cwd="/tmp/sylp-export"
    )
    os.unlink(harness_path)

    creates = 0; updates = 0; c_starts = False; u_starts = False; invalid_count = 0
    update_owner = update_repo = update_comment_id = None
    for line in result.stdout.splitlines():
        if line.startswith("CREATE_COUNT:"):
            creates = int(line.split(":")[1])
        elif line.startswith("UPDATE_COUNT:"):
            updates = int(line.split(":")[1])
        elif line.startswith("CREATE_STARTS_MARKER:"):
            c_starts = line.split(":")[1].lower() == "true"
        elif line.startswith("UPDATE_STARTS_MARKER:"):
            u_starts = line.split(":")[1].lower() == "true"
        elif line.startswith("INVALID_COUNT:"):
            invalid_count = int(line.split(":")[1])
        elif line.startswith("UPDATE_OWNER:"):
            update_owner = line.split(":")[1]
        elif line.startswith("UPDATE_REPO:"):
            update_repo = line.split(":")[1]
        elif line.startswith("UPDATE_COMMENT_ID:"):
            update_comment_id = line.split(":")[1]

    # Surface node stderr when no comment actions were recorded
    if creates == 0 and updates == 0:
        print(f"  Node stderr: {result.stderr.strip()}", file=__import__('sys').stderr)

    return creates, updates, c_starts, u_starts, invalid_count, update_owner, update_repo, update_comment_id


# ──────────────────────────────────────────────────────────────────────
# InitActionTests additions
# ──────────────────────────────────────────────────────────────────────

class InitActionTests(unittest.TestCase):
    """init-action tests (extended)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', 'config', 'user.name', 't'], check=True, cwd=self.repo)
        subprocess.run(['git', 'config', 'user.email', 't@t'], check=True, cwd=self.repo)

    def _init_action_workflow(self, repo_path):
        """Run init-action and return the workflow YAML text."""
        subprocess.run(
            [sys.executable, str(ROOT / 'recorder.py'), 'init-action',
             '--repo', str(repo_path), '--force'],
            capture_output=True, text=True, check=True)
        workflow_path = repo_path / '.github' / 'workflows' / 'sylp-provenance.yml'
        return workflow_path.read_text()

    # ── YAML / template guards ──────────────────────────────────────

    def test_workflow_yaml_guards(self):
        """YAML and template guards on a generated workflow."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            subprocess.run(['git', 'config', 'user.name', 't'], check=True, cwd=repo)
            subprocess.run(['git', 'config', 'user.email', 't@t'], check=True, cwd=repo)

            yaml_text = self._init_action_workflow(repo)

            lines = yaml_text.splitlines()

            # every non-empty line is indented except the top-level name:, on:, jobs: keys
            for i, line in enumerate(lines):
                if line.strip() == "":
                    continue
                stripped = line.strip()
                # Top-level keys at column 0 may appear as "name:", "on:", "jobs:" (with possible value)
                if not line.startswith((" ", "\t")):
                    # Not indented – must be a top-level key line
                    self.assertTrue(stripped.startswith("name:") or stripped.startswith("on:") or stripped.startswith("jobs:"),
                                    f"Line {i+1} not indented and not a top-level key: {stripped}")

            # every step line matches "^      - name: " (6 spaces) and no line matches "^ {10}- name: " (10 spaces)
            for line in lines:
                self.assertNotRegex(line, r"^ {10}- name: ",
                                  f"Step line with 10-space indent found: {line.strip()!r}")
            step_lines = [l for l in lines if re.match(r"^      - name: ", l)]
            for sl in step_lines:
                self.assertRegex(sl, r"^      - name: ",
                                 f"Step line not matching 6-space indent: {sl.strip()!r}")

            # it contains "await github.paginate(" and does not contain "{data: comments}"
            self.assertIn("await github.paginate(", yaml_text,
                          "YAML missing await github.paginate( marker")
            self.assertNotIn("{data: comments}", yaml_text,
                             "YAML should not contain {data: comments}")

            # the marker <!-- sylp-provenance --> appears at least twice
            self.assertGreaterEqual(yaml_text.count("<!-- sylp-provenance -->"), 2,
                                    "Marker should appear at least twice in YAML")

            # the body-building line keeps the escaped two-character \\n after the marker
            # In the generated workflow: let commentBody = '<!-- sylp-provenance -->\\n';
            self.assertIn("<!-- sylp-provenance -->\\n", yaml_text,
                          "Body-building line should keep escaped \\n after marker")

    # ── JavaScript const-reassignment guard ───────────────────────────

    def test_generated_javascript_never_assigns_to_const(self):
        """The script: | block never re-declares const nor reassigns a const identifier with += or =."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            subprocess.run(['git', 'config', 'user.name', 't'], check=True, cwd=repo)
            subprocess.run(['git', 'config', 'user.email', 't@t'], check=True, cwd=repo)

            yaml_text = self._init_action_workflow(repo)
            script_block = _extract_script_block(yaml_text)

            # Extract identifiers declared with `const` in the script block
            import re
            const_decls = re.findall(r"const\s+(\w+)", script_block)
            # Also assert commentBody is declared with let
            self.assertIn("commentBody", re.findall(r"let\s+(\w+)", script_block),
                          "Expected let commentBody in script block")

            # Check that no const-declared identifier is later the target of += or = assignment.
            lines = script_block.splitlines()
            found_bad = False
            for i, line in enumerate(lines):
                const_match = re.match(r"^\s*const\s+(\w+)", line)
                if const_match:
                    ident = const_match.group(1)
                    # Check subsequent lines for += or = assignment targeting this identifier
                    for j in range(i + 1, min(i + 6, len(lines))):
                        next_line = lines[j]
                        if re.search(rf"{ident}\s*\+=", next_line) or re.search(rf"(?<!\w){ident}\s*=", next_line):
                            found_bad = True
                            break
                    if found_bad:
                        break
            self.assertFalse(found_bad,
                             "Generated JavaScript reassigns a const identifier with += or =")

    # ── Behavioural tests under node ────────────────────────────────

    def test_javascript_behavioural_under_node(self):
        """Behavioural test of the generated JS under Node, covering all four cases.

        Cases (each asserts exactly one createComment or updateComment call):
          1. file present, no existing comment: one create, zero updates
          2. file present, existing comment: one update, zero creates
          3. file missing, no existing comment: one create, zero updates
          4. file missing, existing comment: one update, zero creates
        """
        if shutil.which('node') is None:
            self.skipTest("node not available; skipping behavioural test")

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo'
            repo.mkdir()
            subprocess.run(['git', 'init', '-q', str(repo)], check=True)
            subprocess.run(['git', 'config', 'user.name', 't'], check=True, cwd=repo)
            subprocess.run(['git', 'config', 'user.email', 't@t'], check=True, cwd=repo)

            yaml_text = self._init_action_workflow(repo)
            script_block = _extract_script_block(yaml_text)

            # Case 1: file present, no existing comment
            creates1, updates1, c1, u1, inv1, _, _, _ = _run_node_harness(
                script_block, read_returns="sylp-provenance file content",
                paginate_returns=[], has_existing=False)
            self.assertEqual(creates1, 1, f"Case 1: expected 1 create, got {creates1}")
            self.assertEqual(updates1, 0, f"Case 1: expected 0 updates, got {updates1}")
            self.assertTrue(c1, "Case 1: created comment should start with marker")
            self.assertEqual(inv1, 0, f"Case 1: expected 0 invalid calls, got {inv1}")

            # Case 2: file present, existing comment
            creates2, updates2, c2, u2, inv2, upd_owner2, upd_repo2, upd_cid2 = _run_node_harness(
                script_block, read_returns="sylp-provenance file content",
                paginate_returns=[{"body": "<!-- sylp-provenance --> existing comment", "id": 123}],
                has_existing=True)
            self.assertEqual(creates2, 0, f"Case 2: expected 0 creates, got {creates2}")
            self.assertEqual(updates2, 1, f"Case 2: expected 1 update, got {updates2}")
            self.assertTrue(u2, "Case 2: updated comment should start with marker")
            self.assertEqual(inv2, 0, f"Case 2: expected 0 invalid calls, got {inv2}")
            self.assertEqual(upd_owner2, "owner", f"Case 2: expected update owner='owner', got '{upd_owner2}'")
            self.assertEqual(upd_repo2, "repo", f"Case 2: expected update repo='repo', got '{upd_repo2}'")
            self.assertEqual(upd_cid2, "123", f"Case 2: expected update comment_id='123', got '{upd_cid2}'")

            # Case 3: file missing, no existing comment
            creates3, updates3, c3, u3, inv3, _, _, _ = _run_node_harness(
                script_block, read_returns=None,
                paginate_returns=[], has_existing=False)
            self.assertEqual(creates3, 1, f"Case 3: expected 1 create, got {creates3}")
            self.assertEqual(updates3, 0, f"Case 3: expected 0 updates, got {updates3}")
            self.assertTrue(c3, "Case 3: created comment should start with marker")
            self.assertEqual(inv3, 0, f"Case 3: expected 0 invalid calls, got {inv3}")

            # Case 4: file missing, existing comment
            creates4, updates4, c4, u4, inv4, upd_owner4, upd_repo4, upd_cid4 = _run_node_harness(
                script_block, read_returns=None,
                paginate_returns=[{"body": "<!-- sylp-provenance --> existing comment", "id": 123}],
                has_existing=True)
            self.assertEqual(creates4, 0, f"Case 4: expected 0 creates, got {creates4}")
            self.assertEqual(updates4, 1, f"Case 4: expected 1 update, got {updates4}")
            self.assertTrue(u4, "Case 4: updated comment should start with marker")
            self.assertEqual(inv4, 0, f"Case 4: expected 0 invalid calls, got {inv4}")
            self.assertEqual(upd_owner4, "owner", f"Case 4: expected update owner='owner', got '{upd_owner4}'")
            self.assertEqual(upd_repo4, "repo", f"Case 4: expected update repo='repo', got '{upd_repo4}'")
            self.assertEqual(upd_cid4, "123", f"Case 4: expected update comment_id='123', got '{upd_cid4}'")

    # ── Source-level assertions ──────────────────────────────────────

    def test_add_parser_appearances(self):
        """Source-level: add_parser('init-action') appears exactly once, add_parser('export-pr') exactly once."""
        import recorder as r
        source = Path(r.__file__).read_text()
        init_count = source.count("add_parser('init-action')")
        export_count = source.count("add_parser('export-pr')")
        self.assertEqual(init_count, 1,
                         f"add_parser('init-action') should appear exactly once, found {init_count}")
        self.assertEqual(export_count, 1,
                         f"add_parser('export-pr') should appear exactly once, found {export_count}")

    def test_help_return_codes(self):
        """Both subcommands return 0 for --help."""
        for action in ("export-pr", "init-action"):
            result = subprocess.run(
                [sys.executable, str(ROOT / 'recorder.py'), action, '--help'],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 0,
                             f"--help for {action} returned {result.returncode}")


if __name__ == '__main__':
    unittest.main()

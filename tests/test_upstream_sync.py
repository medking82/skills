from __future__ import annotations

import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("sync_upstream", REPO_ROOT / "scripts" / "sync-upstream.py")
assert SPEC is not None and SPEC.loader is not None
sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class UpstreamSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="skills-upstream-sync-", dir=REPO_ROOT / "tests")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.upstream = self.root / "upstream"
        self.fork = self.root / "fork"
        self.remote = self.root / "fork.git"
        self.git(self.root, "init", "--initial-branch=main", str(self.upstream))
        self.write(self.upstream, "README.md", "# Skills\n")
        self.write(self.upstream, "skills/example/SKILL.md", "---\nname: example\ndescription: Example skill.\n---\n")
        self.write(self.upstream, "tests/test_skill_metadata.py", (REPO_ROOT / "tests" / "test_skill_metadata.py").read_text(encoding="utf-8"))
        self.commit(self.upstream, "base")
        self.git(self.root, "init", "--bare", "--initial-branch=main", str(self.remote))
        self.git(self.root, "clone", str(self.upstream), str(self.fork))
        self.git(self.fork, "remote", "set-url", "origin", str(self.remote))
        self.write(self.fork, "fork-customization.md", "Keep the fork's local customization.\n")
        self.commit(self.fork, "fork customization")
        self.git(self.fork, "push", "--set-upstream", "origin", "main")
        self.initial = self.git(self.fork, "rev-parse", "HEAD").stdout.strip()

    def git(self, repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo), "-c", "user.name=Sync test", "-c", "user.email=sync-test@example.invalid", *args],
            capture_output=True, text=True, encoding="utf-8", check=check,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )

    def write(self, repo: Path, path: str, content: str) -> None:
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))

    def commit(self, repo: Path, message: str) -> str:
        self.git(repo, "add", "--all")
        self.git(repo, "commit", "-m", message)
        return self.git(repo, "rev-parse", "HEAD").stdout.strip()

    def prepare(self) -> bool:
        with contextlib.redirect_stdout(io.StringIO()):
            return sync.prepare_sync(self.fork, str(self.upstream))

    def add_bundle(self) -> None:
        spec = importlib.util.spec_from_file_location("fixture_bundle", REPO_ROOT / "scripts/build-design-skill.py")
        assert spec is not None and spec.loader is not None
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        for repo in (self.upstream, self.fork):
            self.git(repo, "config", "core.autocrlf", "false")
            self.git(repo, "reset", "--hard", "HEAD")
        self.git(self.upstream, "rm", "skills/example/SKILL.md")
        for mode in builder.MODES:
            self.write(self.upstream, f"skills/{mode}/SKILL.md", f"---\nname: {mode}\ndescription: Fixture.\n---\n# Initial guide\n")
            self.write(self.upstream, f"skills/{mode}/agents/openai.yaml", "policy:\n  allow_implicit_invocation: false\n")
        self.commit(self.upstream, "accepted modes")
        self.git(self.fork, "fetch", str(self.upstream), "main")
        self.git(self.fork, "merge", "--no-edit", "FETCH_HEAD")
        self.write(self.fork, "scripts/build-design-skill.py", (REPO_ROOT / "scripts/build-design-skill.py").read_text(encoding="utf-8"))
        self.write(self.fork, "skills/design/SKILL.md", "---\nname: design\ndescription: Fixture router.\n---\n[mode inventory](references/sources.json)\n" + "\n".join(
            f"[{mode}](references/{mode}/guide.md)" for mode in builder.MODES))
        builder.build(self.fork)
        self.initial = self.commit(self.fork, "maintained bundle")
        self.git(self.fork, "push", "origin", "main")

    def test_source_update_rebuilds_and_commits_combined_bundle(self) -> None:
        self.add_bundle()
        self.write(self.upstream, "skills/animate-expo/SKILL.md", "---\nname: animate-expo\ndescription: Updated.\n---\n# Updated guide\n")
        self.write(self.upstream, "skills/animate-expo/assets/new.md", "New supporting resource\n")
        upstream = self.commit(self.upstream, "upstream content")
        self.assertTrue(self.prepare())
        self.assertIn("# Updated guide", self.git(self.fork, "show", "HEAD:skills/design/references/animate-expo/guide.md").stdout)
        self.assertIn("New supporting resource", self.git(self.fork, "show", "HEAD:skills/design/references/animate-expo/assets/new.md").stdout)
        self.git(self.fork, "merge-base", "--is-ancestor", self.initial, "HEAD")
        self.git(self.fork, "merge-base", "--is-ancestor", upstream, "HEAD")
        self.assertEqual(self.git(self.fork, "status", "--porcelain").stdout, "")
        self.assertFalse(self.prepare())

    def test_new_upstream_mode_is_bundled_and_indexed(self) -> None:
        self.add_bundle()
        self.write(self.upstream, "skills/unknown-mode/SKILL.md", "---\nname: unknown-mode\ndescription: Unknown.\n---\n# New\n")
        self.write(self.upstream, "skills/unknown-mode/agents/openai.yaml", "policy:\n  allow_implicit_invocation: false\n")
        upstream = self.commit(self.upstream, "new mode")
        self.assertTrue(self.prepare())
        self.git(self.fork, "merge-base", "--is-ancestor", upstream, "HEAD")
        self.assertTrue((self.fork / "skills/design/references/unknown-mode/guide.md").is_file())
        import json
        mode = json.loads((self.fork / "skills/design/references/sources.json").read_text())["modes"]["unknown-mode"]
        self.assertEqual(mode["description"], "Unknown.")
        self.assertFalse(mode["allow_implicit_invocation"])

    def test_upstream_cannot_replace_trusted_bundle_builder(self) -> None:
        self.add_bundle()
        self.write(self.upstream, "scripts/build-design-skill.py", "from pathlib import Path\nPath('executed.txt').touch()\n")
        self.commit(self.upstream, "untrusted builder")
        with self.assertRaisesRegex(sync.SyncError, "outside skill content require manual review"):
            self.prepare()
        self.assertFalse((self.fork / "executed.txt").exists())
        self.assert_restored()

    def test_metadata_failure_after_rebuild_restores_generated_files(self) -> None:
        self.add_bundle()
        self.write(self.upstream, "skills/animate-expo/assets/new.md", "New resource\n")
        self.write(self.upstream, "skills/animate-expo/SKILL.md", "---\nname: animate-expo\ndescription: Invalid.\ndisable-model-invocation: true\n---\n# Updated\n")
        self.commit(self.upstream, "invalid metadata")
        with self.assertRaisesRegex(sync.SyncError, "metadata failed validation"):
            self.prepare()
        self.assert_restored()
        self.assertFalse((self.fork / "skills/design/references/animate-expo/assets/new.md").exists())

    def test_post_merge_regression_failure_restores_fork(self) -> None:
        self.write(self.fork, "tests/test_post_merge.py", (
            "import unittest\nfrom pathlib import Path\n"
            "class Regression(unittest.TestCase):\n"
            "    def test_no_bad_marker(self):\n"
            "        self.assertFalse(Path('bad-upstream.md').exists())\n"
        ))
        self.initial = self.commit(self.fork, "add regression")
        self.git(self.fork, "push", "origin", "main")
        self.write(self.upstream, "bad-upstream.md", "upstream content\n")
        self.commit(self.upstream, "upstream regression")
        with self.assertRaisesRegex(sync.SyncError, "regression tests failed"):
            self.prepare()
        self.assert_restored()

    def assert_restored(self) -> None:
        self.assertEqual(self.git(self.fork, "rev-parse", "HEAD").stdout.strip(), self.initial)
        self.assertEqual(self.git(self.remote, "rev-parse", "main").stdout.strip(), self.initial)
        self.assertEqual(self.git(self.fork, "status", "--porcelain").stdout, "")
        self.assertNotEqual(self.git(self.fork, "rev-parse", "--verify", "-q", "MERGE_HEAD", check=False).returncode, 0)

    def test_merge_preserves_fork_and_repeated_sync_is_noop(self) -> None:
        self.write(self.upstream, "skills/new-skill/SKILL.md", "---\nname: new-skill\ndescription: New upstream skill.\n---\n")
        upstream_commit = self.commit(self.upstream, "new skill")
        self.assertTrue(self.prepare())
        self.assertEqual((self.fork / "fork-customization.md").read_text(), "Keep the fork's local customization.\n")
        self.assertTrue((self.fork / "skills/new-skill/SKILL.md").exists())
        self.git(self.fork, "merge-base", "--is-ancestor", self.initial, "HEAD")
        self.git(self.fork, "merge-base", "--is-ancestor", upstream_commit, "HEAD")
        self.git(self.fork, "push", "origin", "HEAD:refs/heads/main")
        merged = self.git(self.fork, "rev-parse", "HEAD").stdout.strip()
        self.assertEqual(self.git(self.remote, "rev-parse", "main").stdout.strip(), merged)
        self.assertFalse(self.prepare())
        self.assertEqual(self.git(self.fork, "rev-parse", "HEAD").stdout.strip(), merged)
        self.assertEqual(self.git(self.fork, "status", "--porcelain").stdout, "")

    def test_upstream_markdown_is_synced_without_allowing_automation(self) -> None:
        self.write(self.upstream, "ui-cheatsheet.md", "# Upstream UI guidance\n")
        self.write(self.upstream, "docs/motion.md", "# Upstream motion guidance\n")
        self.commit(self.upstream, "upstream documentation")
        self.assertTrue(self.prepare())
        self.assertEqual((self.fork / "ui-cheatsheet.md").read_text(), "# Upstream UI guidance\n")
        self.assertEqual((self.fork / "docs/motion.md").read_text(), "# Upstream motion guidance\n")

    def test_conflict_restores_fork(self) -> None:
        self.write(self.fork, "README.md", "# Customized skills\n")
        self.initial = self.commit(self.fork, "customize README")
        self.git(self.fork, "push", "origin", "main")
        self.write(self.upstream, "README.md", "# Updated upstream skills\n")
        self.commit(self.upstream, "update README")
        with self.assertRaises(sync.SyncError):
            self.prepare()
        self.assert_restored()
        self.assertEqual((self.fork / "README.md").read_text(), "# Customized skills\n")

    def relocate_emil_guide(self) -> str:
        """A fork that splits an upstream guide into a slim entrypoint and a mapped reference."""
        mapping = patch.dict(sync.RELOCATED_UPSTREAM_FILES, {
            "skills/emil-design-eng/SKILL.md": "skills/emil-design-eng/references/craft-guide.md"})
        mapping.start()
        self.addCleanup(mapping.stop)
        body = "".join(f"## Section {number}\n\nRule {number} stays as upstream wrote it.\n\n" for number in range(1, 9))
        self.write(self.upstream, "skills/emil-design-eng/SKILL.md",
                   "---\nname: emil-design-eng\ndescription: Design engineering.\n---\n\n# Design Engineering\n\n"
                   "Upstream introduction.\n\n" + body)
        self.commit(self.upstream, "upstream guide")
        self.git(self.fork, "pull", "--no-rebase", "--no-edit", str(self.upstream), "main")
        self.write(self.fork, "skills/emil-design-eng/SKILL.md",
                   "---\nname: emil-design-eng\ndescription: Design engineering.\n---\n\n# Design Engineering\n\n"
                   "Fork routing. Read [the craft guide](references/craft-guide.md).\n")
        self.write(self.fork, "skills/emil-design-eng/references/craft-guide.md", "# Craft Guide\n\n" + body)
        self.initial = self.commit(self.fork, "relocate guide")
        self.git(self.fork, "push", "origin", "main")
        return body

    def test_relocated_upstream_change_is_ported_to_fork_reference(self) -> None:
        body = self.relocate_emil_guide()
        updated = body.replace("Rule 6 stays as upstream wrote it.", "Rule 6 was corrected upstream.")
        source = (self.upstream / "skills/emil-design-eng/SKILL.md").read_text(encoding="utf-8")
        self.write(self.upstream, "skills/emil-design-eng/SKILL.md", source.replace(body, updated))
        upstream = self.commit(self.upstream, "correct relocated rule")
        self.assertTrue(self.prepare())
        self.git(self.fork, "merge-base", "--is-ancestor", upstream, "HEAD")
        self.assertIn("Fork routing.", (self.fork / "skills/emil-design-eng/SKILL.md").read_text(encoding="utf-8"))
        self.assertNotIn("Rule 6", (self.fork / "skills/emil-design-eng/SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual((self.fork / "skills/emil-design-eng/references/craft-guide.md").read_text(encoding="utf-8"),
                         "# Craft Guide\n\n" + updated)
        self.assertEqual(self.git(self.fork, "status", "--porcelain").stdout, "")

    def test_relocated_port_keeps_upstream_text_that_names_the_source_path(self) -> None:
        body = self.relocate_emil_guide()
        literal = "Patch target: a/skills/emil-design-eng/SKILL.md and b/skills/emil-design-eng/SKILL.md."
        updated = body.replace("Rule 6 stays as upstream wrote it.", literal)
        source = (self.upstream / "skills/emil-design-eng/SKILL.md").read_text(encoding="utf-8")
        self.write(self.upstream, "skills/emil-design-eng/SKILL.md", source.replace(body, updated))
        self.commit(self.upstream, "mention the source path")
        self.assertTrue(self.prepare())
        self.assertIn(literal, (self.fork / "skills/emil-design-eng/references/craft-guide.md").read_text(encoding="utf-8"))

    def test_relocated_change_outside_reference_restores_fork(self) -> None:
        self.relocate_emil_guide()
        source = (self.upstream / "skills/emil-design-eng/SKILL.md").read_text(encoding="utf-8")
        self.write(self.upstream, "skills/emil-design-eng/SKILL.md",
                   source.replace("Upstream introduction.", "Rewritten upstream introduction."))
        self.commit(self.upstream, "rewrite introduction")
        with self.assertRaisesRegex(sync.SyncError, "does not apply to skills/emil-design-eng/references/craft-guide.md"):
            self.prepare()
        self.assert_restored()

    def test_invalid_metadata_restores_fork(self) -> None:
        self.write(self.upstream, "skills/example/SKILL.md", "---\nname: example\ndescription: Example.\ndisable-model-invocation: true\n---\n")
        self.commit(self.upstream, "unsupported metadata")
        with self.assertRaisesRegex(sync.SyncError, "metadata failed validation"):
            self.prepare()
        self.assert_restored()

    def test_upstream_cannot_replace_executed_validation_or_workflow(self) -> None:
        self.write(self.upstream, "tests/test_skill_metadata.py", "from pathlib import Path\nPath('executed.txt').touch()\n")
        self.write(self.upstream, ".github/workflows/new.yml", "name: Unreviewed workflow\n")
        self.commit(self.upstream, "change automation")
        with self.assertRaisesRegex(sync.SyncError, "outside skill content require manual review"):
            self.prepare()
        self.assertFalse((self.fork / "executed.txt").exists())
        self.assert_restored()

    def test_dirty_checkout_is_preserved(self) -> None:
        self.write(self.fork, "notes.txt", "Uncommitted user work.\n")
        with self.assertRaisesRegex(sync.SyncError, "clean checkout"):
            self.prepare()
        self.assertEqual((self.fork / "notes.txt").read_text(), "Uncommitted user work.\n")
        self.assertEqual(self.git(self.fork, "rev-parse", "HEAD").stdout.strip(), self.initial)

    def test_non_main_branch_is_preserved(self) -> None:
        self.git(self.fork, "switch", "--create", "feature")
        with self.assertRaisesRegex(sync.SyncError, "main checkout"):
            self.prepare()
        self.assertEqual(self.git(self.fork, "branch", "--show-current").stdout.strip(), "feature")
        self.assert_restored()

    def test_normal_push_rejects_concurrent_remote_change(self) -> None:
        self.write(self.upstream, "README.md", "# Updated skills\n")
        self.commit(self.upstream, "upstream update")
        self.assertTrue(self.prepare())
        concurrent = self.root / "concurrent"
        self.git(self.root, "clone", str(self.remote), str(concurrent))
        self.write(concurrent, "concurrent.txt", "Another contributor's update.\n")
        remote_commit = self.commit(concurrent, "concurrent update")
        self.git(concurrent, "push", "origin", "main")
        result = self.git(self.fork, "push", "origin", "HEAD:refs/heads/main", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git(self.remote, "rev-parse", "main").stdout.strip(), remote_commit)

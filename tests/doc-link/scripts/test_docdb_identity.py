"""`docdb_identity`（[doc-db]での KEY と series）のテスト。"""

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import docdb_identity as identity  # noqa: E402
import state_store  # noqa: E402


def git_runner(common_dir, origin=None):
    """`origin=None` は、`origin` が設定されていない（`git config --get` は終了コード 1）。"""

    def run(arguments, cwd):
        if arguments == ["rev-parse", "--git-common-dir"]:
            return 0, f"{common_dir}\n"
        assert arguments == ["config", "--get", "remote.origin.url"]
        if origin is None:
            return 1, ""
        return 0, f"{origin}\n"

    return run


def no_git(arguments, cwd):
    return 128, ""


class IdentityTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.main = self.base / "my-project"
        self.worktree = self.base / "wt" / "feature"
        for directory in (self.main / ".git", self.worktree):
            directory.mkdir(parents=True)

    def test_all_worktrees_of_a_project_share_the_key(self):
        runner = git_runner(self.main / ".git")
        a = identity.key_for(self.main, "specs", runner)
        b = identity.key_for(self.worktree, "specs", runner)
        self.assertEqual(a, b)
        self.assertTrue(a.startswith("doc-link.my-project."))
        self.assertTrue(a.endswith(".specs"))

    def test_a_relative_common_dir_is_resolved_against_the_root(self):
        absolute = identity.key_for(self.main, "k", git_runner(self.main / ".git"))
        relative = identity.key_for(self.main, "k", git_runner(".git"))
        self.assertEqual(absolute, relative)

    def test_series_differs_per_worktree_and_is_stable(self):
        self.assertEqual(identity.series_for(self.main), identity.series_for(self.main))
        self.assertNotEqual(
            identity.series_for(self.main), identity.series_for(self.worktree)
        )
        self.assertTrue(identity.series_for(self.worktree).startswith("feature."))

    def test_projects_with_the_same_name_get_different_keys(self):
        other = self.base / "elsewhere" / "my-project"
        (other / ".git").mkdir(parents=True)
        a = identity.key_for(self.main, "k", git_runner(self.main / ".git"))
        b = identity.key_for(other, "k", git_runner(other / ".git"))
        self.assertNotEqual(a, b)

    def test_without_git_the_project_root_is_used(self):
        key = identity.key_for(self.main, "k", no_git)
        self.assertTrue(key.startswith("doc-link.my-project."))

    def test_unsafe_characters_in_the_project_name_are_replaced(self):
        odd = self.base / "プロジェクト名 x"
        odd.mkdir()
        key = identity.key_for(odd, "k", no_git)
        name = key.split(".")[1]
        self.assertRegex(name, r"^[A-Za-z0-9_-]+$")

    def test_toc_key_uses_the_state_file_name_encoding(self):
        key = identity.key_for(self.main, "a/b c", no_git)
        self.assertTrue(key.endswith("." + state_store.encode_name("a/b c")))

    def test_an_unencodable_toc_key_is_rejected(self):
        with self.assertRaises(state_store.StateStoreError):
            identity.key_for(self.main, "", no_git)


class OriginKeyTest(unittest.TestCase):
    """`origin` の URL から、リポジトリ単位の KEY が決まる（DES-011 §4）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve() / "any-dir"
        (self.root / ".git").mkdir(parents=True)

    def key(self, origin, root=None):
        root = root or self.root
        return identity.key_for(root, "specs", git_runner(root / ".git", origin))

    def test_ssh_and_https_give_the_same_lowercase_key(self):
        expected = "doc-link.blueeventhorizon.doc-db-mcp-server.specs"
        for origin in (
            "git@github.com:BlueEventHorizon/Doc-DB-MCP-Server.git",
            "https://github.com/BlueEventHorizon/doc-db-mcp-server",
            "https://github.com/BlueEventHorizon/doc-db-mcp-server.git",
            "https://github.com/BlueEventHorizon/doc-db-mcp-server/",
            "ssh://git@github.com:22/BlueEventHorizon/doc-db-mcp-server.git",
            "git://github.com/BlueEventHorizon/doc-db-mcp-server.git",
            "git@ssh.example.com:BlueEventHorizon/doc-db-mcp-server.git",
        ):
            with self.subTest(origin=origin):
                self.assertEqual(self.key(origin), expected)

    def test_credentials_and_port_are_not_part_of_the_key(self):
        key = self.key("https://user:s3cret-token@host.example:8443/owner/repo.git")
        self.assertEqual(key, "doc-link.owner.repo.specs")
        self.assertNotIn("s3cret", key)
        self.assertNotIn("user", key)

    def test_clones_in_other_places_share_the_key(self):
        other = self.root.parent / "elsewhere" / "renamed"
        (other / ".git").mkdir(parents=True)
        origin = "git@github.com:owner/repo.git"
        self.assertEqual(self.key(origin), self.key(origin, other))

    def test_a_fork_has_another_key(self):
        self.assertNotEqual(
            self.key("git@github.com:owner/repo.git"),
            self.key("git@github.com:forker/repo.git"),
        )

    def test_sub_groups_are_all_kept(self):
        self.assertEqual(
            self.key("https://gitlab.example/Group/Sub/Repo.git"),
            "doc-link.group.sub.repo.specs",
        )

    def test_a_long_name_is_not_truncated(self):
        repo = "r" * 100
        self.assertEqual(
            self.key(f"https://github.com/owner/{repo}"), f"doc-link.owner.{repo}.specs"
        )

    def test_dots_in_a_name_are_kept_and_other_characters_are_replaced(self):
        self.assertEqual(
            self.key("https://github.com/owner/my.repo+x"),
            "doc-link.owner.my.repo_x.specs",
        )

    def test_the_path_digest_is_used_only_when_the_name_cannot_be_taken(self):
        fallback = identity.key_for(self.root, "specs", git_runner(self.root / ".git"))
        self.assertRegex(fallback, r"^doc-link\.any-dir\.[0-9a-f]{8}\.specs$")
        for origin in (
            "",
            "/srv/git/repo.git",
            "../repo.git",
            "file:///srv/git/owner/repo.git",
            "https://github.com/onlyone",
            "https://github.com/",
            "https://github.com/../repo",
            "C:\\work\\repo",
            "not a url",
        ):
            with self.subTest(origin=origin):
                self.assertEqual(self.key(origin), fallback)

    def test_a_failing_git_without_origin_uses_the_path_digest(self):
        key = identity.key_for(self.root, "specs", no_git)
        self.assertRegex(key, r"^doc-link\.any-dir\.[0-9a-f]{8}\.specs$")

    def test_the_series_does_not_change_with_origin(self):
        self.assertTrue(identity.series_for(self.root).startswith("any-dir."))


class RunGitTest(unittest.TestCase):
    def test_it_returns_none_when_git_cannot_run(self):
        from unittest import mock
        import subprocess

        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(identity.run_git(["status"], Path(".")), (None, ""))

    def test_it_returns_the_output(self):
        with tempfile.TemporaryDirectory() as directory:
            code, output = identity.run_git(["--version"], Path(directory))
        self.assertEqual(code, 0)
        self.assertIn("git", output)


if __name__ == "__main__":
    unittest.main()

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name("check_release_bundle.py")
LOCKFILES = ("backend/uv.lock", "feishu-mock/uv.lock", "frontend/pnpm-lock.yaml")
ENV_TEMPLATE = (
    "MODEL_BASE_URL=https://api.example.test\n"
    "MODEL_API_KEY=\n"
    "MODEL_NAME=example-model\n"
    "FEISHU_WEBHOOK_URL=http://feishu-mock:9000/webhook\n"
)


def git(repo, *args):
    return subprocess.run(
        ("git", "-c", "user.name=Preflight Test", "-c", "user.email=preflight@example.test", *args),
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


def fixture_repo(directory):
    repo = Path(directory)
    for lock in LOCKFILES:
        path = repo / lock
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    (repo / ".env.example").write_text(ENV_TEMPLATE, encoding="utf-8")
    git(repo, "init", "--quiet")
    git(repo, "add", ".env.example", *LOCKFILES)
    git(repo, "commit", "--quiet", "-m", "fixture")
    return repo


def commit(repo, *paths):
    git(repo, "add", *paths)
    git(repo, "commit", "--quiet", "-m", "fixture update")


class ReleaseBundleCheckTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.repo = fixture_repo(self.directory.name)

    def run_check(self, repo=None):
        return subprocess.run(
            (sys.executable, str(SCRIPT), "--repo-root", str(repo or self.repo)),
            capture_output=True,
            text=True,
        )

    def assert_passes(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("FAIL", result.stdout)

    def assert_fails(self, result, *fragments):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        for fragment in fragments:
            self.assertIn(fragment, result.stdout)

    def test_fixture_repository_passes(self):
        result = self.run_check()
        self.assert_passes(result)
        self.assertEqual(result.stdout.count("PASS"), 8)

    def test_real_repository_passes(self):
        root = Path(__file__).resolve().parent.parent
        if not (root / ".git").exists():
            self.skipTest("real repository root has no .git")
        status = subprocess.run(
            ("git", "status", "--porcelain", "--", "frontend/tsconfig.tsbuildinfo"),
            cwd=root,
            capture_output=True,
            text=True,
        )
        if status.stdout.strip():
            self.skipTest("ambient frontend/tsconfig.tsbuildinfo is dirty")
        result = self.run_check(root)
        self.assert_passes(result)

    def test_missing_lockfile_file_fails(self):
        (self.repo / "backend/uv.lock").unlink()
        result = self.run_check()
        self.assert_fails(result, "FAIL lockfile backend/uv.lock: missing on disk")

    def test_untracked_lockfile_fails(self):
        git(self.repo, "rm", "--cached", "--quiet", "feishu-mock/uv.lock")
        result = self.run_check()
        self.assert_fails(result, "FAIL lockfile feishu-mock/uv.lock: not tracked by Git")

    def test_env_example_missing_key_fails(self):
        path = self.repo / ".env.example"
        path.write_text(ENV_TEMPLATE.replace("MODEL_NAME=example-model\n", ""), encoding="utf-8")
        commit(self.repo, ".env.example")
        result = self.run_check()
        self.assert_fails(result, "FAIL .env.example required keys: missing: MODEL_NAME")

    def test_populated_model_api_key_fails(self):
        path = self.repo / ".env.example"
        path.write_text(ENV_TEMPLATE.replace("MODEL_API_KEY=\n", "MODEL_API_KEY=secret\n"), encoding="utf-8")
        commit(self.repo, ".env.example")
        result = self.run_check()
        self.assert_fails(result, "FAIL .env.example MODEL_API_KEY empty")

    def test_tracked_env_file_fails(self):
        (self.repo / ".env").write_text("MODEL_API_KEY=secret\n", encoding="utf-8")
        commit(self.repo, ".env")
        result = self.run_check()
        self.assert_fails(result, "FAIL forbidden tracked artifacts", ".env")

    def test_tracked_local_artifacts_fail(self):
        artifacts = (
            ".env.local",
            "local-only/notes.txt",
            ".playwright-cli/state.json",
        )
        for artifact in artifacts:
            path = self.repo / artifact
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("local\n", encoding="utf-8")
            commit(self.repo, artifact)
        result = self.run_check()
        self.assert_fails(result, "FAIL forbidden tracked artifacts", *artifacts)

    def test_dirty_tsbuildinfo_fails(self):
        (self.repo / "frontend/tsconfig.tsbuildinfo").write_text("{}", encoding="utf-8")
        result = self.run_check()
        self.assert_fails(result, "FAIL frontend/tsconfig.tsbuildinfo clean", "?? frontend/tsconfig.tsbuildinfo")

    def test_missing_env_example_fails_cleanly(self):
        (self.repo / ".env.example").unlink()
        result = self.run_check()
        self.assert_fails(result, "FAIL .env.example required keys", "cannot read .env.example")

    def test_non_git_directory_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / ".env.example").write_text(ENV_TEMPLATE, encoding="utf-8")
            result = self.run_check(Path(directory))
        self.assert_fails(result, "FAIL git repository")


if __name__ == "__main__":
    unittest.main()

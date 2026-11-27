#!/usr/bin/env python3
"""Verify tracked frozen lockfiles and release-archive hygiene without writing to the repository."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCKFILES = ("backend/uv.lock", "feishu-mock/uv.lock", "frontend/pnpm-lock.yaml")
ENV_FILE = ".env.example"
REQUIRED_KEYS = ("MODEL_BASE_URL", "MODEL_API_KEY", "MODEL_NAME", "FEISHU_WEBHOOK_URL")
SECRET_KEY = "MODEL_API_KEY"
FORBIDDEN_ENV_PREFIX = ".env"
FORBIDDEN_DIRECTORIES = ("local-only/", ".playwright-cli/")
BUILD_INFO = "frontend/tsconfig.tsbuildinfo"


class GitError(Exception):
    """A read-only Git query could not run or the path is not a work tree root."""


def git(root, *args):
    """Run a read-only Git query in root and return its completed result."""
    try:
        result = subprocess.run(
            ("git", *args),
            cwd=root,
            capture_output=True,
            text=True,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
            check=False,
        )
    except OSError as exc:
        raise GitError(f"cannot run git: {exc}") from exc
    if result.returncode != 0:
        raise GitError(result.stderr.strip() or f"git {' '.join(args)} exited {result.returncode}")
    return result


class Report:
    """Print deterministic per-check diagnostics and derive the process exit code."""

    def __init__(self):
        self.total = 0
        self.failed = 0

    def check(self, label, passed, failure=""):
        self.total += 1
        line = f"{'PASS' if passed else 'FAIL'} {label}"
        if not passed:
            self.failed += 1
            if failure:
                line += f": {failure}"
        print(line)

    def summary(self):
        if self.failed:
            print(f"SUMMARY: {self.failed} of {self.total} checks failed")
            return 1
        print(f"SUMMARY: all {self.total} checks passed")
        return 0


def tracked_files(root):
    """Return work-tree-relative paths tracked by Git in the repository root."""
    if not root.is_dir():
        raise GitError(f"{root} is not a directory")
    top = git(root, "rev-parse", "--show-toplevel").stdout.strip()
    if not top:
        raise GitError(f"{root} is not a Git work tree")
    if Path(top).resolve() != root:
        raise GitError(f"{root} is not the Git work tree root (found {Path(top).resolve()})")
    return set(git(root, "ls-files", "-z").stdout.split("\0")) - {""}


def read_env_template(root):
    """Return uncommented KEY=VALUE assignments from .env.example."""
    values = {}
    for line in (root / ENV_FILE).read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#") or "=" not in entry:
            continue
        key, value = entry.split("=", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def check_lockfiles(root, tracked, report):
    for path in LOCKFILES:
        if not (root / path).is_file():
            report.check(f"lockfile {path}", False, "missing on disk")
        elif path not in tracked:
            report.check(f"lockfile {path}", False, "not tracked by Git")
        else:
            report.check(f"lockfile {path}", True)


def check_env_template(root, report):
    try:
        values = read_env_template(root)
    except OSError as exc:
        reason = f"cannot read {ENV_FILE}: {exc.strerror or exc}"
        report.check(f"{ENV_FILE} required keys", False, reason)
        report.check(f"{ENV_FILE} {SECRET_KEY} empty", False, reason)
        return
    missing = [key for key in REQUIRED_KEYS if key not in values]
    report.check(f"{ENV_FILE} required keys", not missing, "missing: " + ", ".join(missing))
    report.check(
        f"{ENV_FILE} {SECRET_KEY} empty",
        not values.get(SECRET_KEY, ""),
        f"{SECRET_KEY} must stay empty in the template",
    )


def is_forbidden(path):
    """True for tracked environment files and local artifact directories."""
    if path == ENV_FILE:
        return False
    if path == FORBIDDEN_ENV_PREFIX or path.startswith(f"{FORBIDDEN_ENV_PREFIX}."):
        return True
    return path.startswith(FORBIDDEN_DIRECTORIES)


def check_forbidden(tracked, report):
    offenders = sorted(path for path in tracked if is_forbidden(path))
    report.check("forbidden tracked artifacts", not offenders, ", ".join(offenders))


def check_build_info(root, report):
    try:
        status = git(root, "status", "--porcelain", "--", BUILD_INFO).stdout.strip()
    except GitError as exc:
        report.check(f"{BUILD_INFO} clean", False, str(exc))
        return
    report.check(f"{BUILD_INFO} clean", not status, status.replace("\n", "; "))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Verify that this checkout is safe to package.")
    parser.add_argument("--repo-root", type=Path, default=ROOT, help="Git work tree root to check")
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()
    report = Report()
    try:
        tracked = tracked_files(root)
    except GitError as exc:
        report.check("git repository", False, str(exc))
        return report.summary()
    report.check("git repository", True)
    check_lockfiles(root, tracked, report)
    check_env_template(root, report)
    check_forbidden(tracked, report)
    check_build_info(root, report)
    return report.summary()


if __name__ == "__main__":
    sys.exit(main())

"""The dashboard's web/.env.local holds VITE_OWNER_TOKEN. It must never reach git, the Docker
build context or the Cloud Build upload, or the owner token would end up in a commit or an image."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _patterns(name: str) -> set[str]:
    lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
@pytest.mark.parametrize("path", ["web/.env.local", "web/.env", "web/.env.production.local"])
def test_git_ignores_the_dashboard_env_files(path):
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "-q", path], cwd=ROOT, capture_output=True
    )
    assert result.returncode == 0, f"{path} is not git-ignored"


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_git_keeps_an_env_example():
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "-q", "web/.env.example"], cwd=ROOT, capture_output=True
    )
    assert result.returncode == 1


def test_dockerignore_excludes_env_files_at_any_depth():
    # Docker matches `.env.*` at the context root only; nested files need `**/`.
    patterns = _patterns(".dockerignore")
    assert {"**/.env", "**/.env.*"} <= patterns


def test_gcloudignore_excludes_env_files_and_the_dashboard_build():
    patterns = _patterns(".gcloudignore")
    assert {"**/.env", "**/.env.*", "web/node_modules", "web/dist"} <= patterns

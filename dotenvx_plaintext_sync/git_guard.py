import os
import subprocess
from pathlib import Path

import click


def _git(*args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["git", *args],
            env={**os.environ, "LC_ALL": "C"},
            check=False,
            capture_output=True,
        )
    except OSError:
        raise click.ClickException("Cannot run Git to verify ignore rules.") from None


def require_ignored(path: Path, label: str, *, allow_non_repo: bool = False) -> bool:
    # The configured directories can belong to different repositories. Start
    # Git in the nearest existing directory even for files we have yet to create.
    target = path.resolve()
    parent = target.parent
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent

    # Tracked files do not pass check-ignore, even with a matching ignore rule.
    result = _git("-C", str(parent), "check-ignore", "-q", "--", str(target))
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        raise click.ClickException(f"{label} must be untracked and covered by .gitignore.")
    if (
        allow_non_repo
        and result.returncode == 128
        and result.stderr.startswith(b"fatal: not a git repository (or any")
    ):
        return False
    raise click.ClickException(f"Cannot verify Git ignore rules for {label}.")

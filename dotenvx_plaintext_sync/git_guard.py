import os
import subprocess
from pathlib import Path

import click


def _git(*args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["git", *args],
            env={**os.environ, "LC_ALL": "C"},
            capture_output=True,
        )
    except OSError:
        raise click.ClickException("Cannot run Git to verify ignore rules.") from None


def in_repository() -> bool:
    result = _git("rev-parse", "--is-inside-work-tree")
    if result.returncode == 0 and result.stdout.strip() == b"true":
        return True
    if result.returncode == 128 and b"fatal: not a git repository (or any" in result.stderr:
        click.echo("Warning: outside a Git repository. Ignore rules were not checked.", err=True)
        return False
    raise click.ClickException("Cannot verify Git repository status.")


def require_ignored(path: Path, label: str) -> None:
    # check-ignore also rejects files already in the index, even with a matching rule.
    result = _git("check-ignore", "-q", "--", str(path.resolve()))
    if result.returncode == 1:
        raise click.ClickException(f"{label} must be untracked and covered by .gitignore.")
    if result.returncode != 0:
        raise click.ClickException(f"Cannot verify Git ignore rules for {label}.")

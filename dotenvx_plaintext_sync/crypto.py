import os
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

import click

from dotenvx_plaintext_sync.config import Config
from dotenvx_plaintext_sync.git_guard import in_repository, require_ignored

Action = Literal["encrypt", "decrypt"]


def transform(action: Action, env: str, cfg: Config) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", env):
        raise click.ClickException("Use letters, numbers, hyphens or underscores for ENV.")

    plain = cfg.plain_dir / f".env.{env}"
    encrypted = cfg.encrypted_dir / f".env.{env}.enc"
    key = cfg.keys_dir / f"{env}.keys"
    decrypted = cfg.decrypted_dir / f".env.{env}"
    source, destination = (plain, encrypted) if action == "encrypt" else (encrypted, decrypted)

    if not source.is_file():
        raise click.ClickException("Input file not found.")
    if (action == "decrypt" or encrypted.exists()) and not key.is_file():
        raise click.ClickException("Missing key file for existing encrypted environment.")

    check_git = in_repository()
    if check_git:
        require_ignored(key, "Key file")
        require_ignored(plain if action == "encrypt" else decrypted, "Plaintext file")

    if action == "decrypt":
        _check_encrypted(source.read_text(encoding="utf-8"))
        if destination.exists():
            click.confirm("Decrypted output already exists. Overwrite?", abort=True)
    else:
        key.parent.mkdir(parents=True, exist_ok=True)

    text = _run_dotenvx(action, source, key, env)
    if action == "encrypt":
        _check_encrypted(text)
    else:
        text = _strip_header(text)
    _publish(destination, text, check_git and action == "decrypt")


def _run_dotenvx(action: Action, source: Path, key: Path, env: str) -> str:
    # Older releases encrypted a copy named .env.ENV.enc. dotenvx uses that
    # filename to derive the key name. Reuse it without modifying the key file.
    suffix = env.upper()
    private_name = f"DOTENV_PRIVATE_KEY_{suffix}"
    # Only use the selected key file, not a different key exported in the shell.
    child_env = {
        name: value for name, value in os.environ.items()
        if not name.startswith("DOTENV_PRIVATE_KEY")
    }
    legacy = False
    if action == "encrypt" and key.is_file():
        for line in key.read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition("=")
            if name == private_name + "_ENC":
                child_env[private_name] = value.strip().strip("\"'")
                legacy = True
                break

    try:
        result = subprocess.run(
            ["dotenvx", action, "--stdout", "-fk", str(key), "-f", str(source)],
            env=child_env,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        raise click.ClickException("Install dotenvx and add it to PATH.") from None
    except subprocess.CalledProcessError as error:
        raise click.ClickException(
            f"dotenvx {action} failed (exit code {error.returncode})."
        ) from None

    # --stdout appends one newline. Never forward this stream to the terminal.
    text = result.stdout.decode("utf-8").removesuffix("\n")
    if legacy:
        public_name = f"DOTENV_PUBLIC_KEY_{suffix}"
        text = text.replace(f"{public_name}=", f"{public_name}_ENC=", 1)
    return text


def _publish(destination: Path, text: str, protect: bool) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Keep the rename on the same volume. Check the empty file before writing.
    tmp = NamedTemporaryFile(
        dir=destination.parent, prefix=destination.name + ".dxps-", delete=False
    )
    staging = Path(tmp.name)
    try:
        with tmp:
            if protect:
                require_ignored(staging, "Temporary plaintext file")
            tmp.write(text.encode("utf-8"))
            tmp.flush()
            os.fsync(tmp.fileno())
        staging.replace(destination)
    finally:
        staging.unlink(missing_ok=True)


def _check_encrypted(text: str) -> None:
    if not text.strip():
        raise click.ClickException("Empty encrypted file.")
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line.startswith(("#", "DOTENV_PUBLIC_KEY")) or "=" not in line:
            continue
        value = line.split("=", 1)[1].strip().strip("\"'")
        if not value.startswith("encrypted:"):
            raise click.ClickException(f"Unencrypted value on line {number}.")


def _strip_header(text: str) -> str:
    lines = []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("DOTENV_PUBLIC_KEY"):
            continue
        if "=" in stripped and not stripped.startswith("#"):
            if stripped.split("=", 1)[1].strip().strip("\"'").startswith("encrypted:"):
                raise click.ClickException("Decryption incomplete. Check the key file.")
        elif not lines:
            continue
        lines.append(line)
    if not lines:
        raise click.ClickException("No decrypted values returned. Output left unchanged.")
    return "".join(lines)

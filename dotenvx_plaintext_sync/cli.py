import click

from dotenvx_plaintext_sync.config import Config
from dotenvx_plaintext_sync.crypto import Action, transform


@click.group()
@click.option("-v", "--verbose", is_flag=True, help="Show progress without file contents.")
def cli(verbose: bool) -> None:
    """Encrypt or decrypt an environment file with dotenvx."""
    if verbose:
        click.echo("Checking configuration and input files...", err=True)


@cli.command()
@click.argument("env")
def encrypt(env: str) -> None:
    """Replace the encrypted file with the complete local file."""
    _run("encrypt", env)


@cli.command()
@click.argument("env")
def decrypt(env: str) -> None:
    """Write the decrypted file to the configured output directory."""
    _run("decrypt", env)


def _run(action: Action, env: str) -> None:
    try:
        cfg = Config.load()
    except (OSError, ValueError, TypeError):
        raise click.ClickException(
            "Check dxps.json for invalid paths or unknown settings."
        ) from None

    try:
        transform(action, env, cfg)
    except (OSError, ValueError):
        raise click.ClickException("Check file permissions, paths and UTF-8 encoding.") from None
    click.echo(f"dotenvx {action} completed.")


def main() -> None:
    cli()


if __name__ == "__main__":
    main()

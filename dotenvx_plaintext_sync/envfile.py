"""Validate dotenvx input and output without evaluating variable references."""

import re
from typing import Never

import click

# Only remove the generated prefix. User comments and multiline values can
# contain lines that look like dotenvx metadata.
_HEADER = re.compile(
    r"\A(?:#/[^\r\n]*\r?\n)+"
    r'DOTENV_PUBLIC_KEY(?:_[\w-]+)?="[0-9a-fA-F]{66}"[ \t]*(?:\#[^\r\n]*)?\r?\n'
    r"\r?\n# \.env\.[\w.-]+\r?\n"
)
_ASSIGNMENT = re.compile(
    r"""[ \t]*(?:export[ \t]+)?(?P<name>[\w.-]+)[ \t]*=[ \t]*+
    (?P<raw>
        "(?:[^"\\]|\\.)*"
      | '(?:[^'\\]|\\.)*'
      | `(?:[^`\\]|\\.)*`
      | (?!["'`])[^\r\n#]*+
    )
    [ \t]*(?:\#[^\r\n]*)?(?:\r?\n|\Z)
    """,
    re.VERBOSE | re.DOTALL,
)
_SKIP = re.compile(r"[ \t]*(?:#[^\r\n]*)?(?:\r?\n|\Z)")
_CIPHERTEXT = re.compile(r"encrypted:[A-Za-z0-9+/]+={0,2}")


def without_header(text: str) -> str:
    return _HEADER.sub("", text, count=1)


def values(text: str, *, encrypted: bool = False) -> dict[str, str]:
    """Read complete assignments, rejecting ambiguous or partially converted files."""
    result = {}
    text = text.removeprefix("\ufeff")
    pos = 0
    while pos < len(text):
        skip = _SKIP.match(text, pos)
        if skip:
            pos = skip.end()
            continue
        match = _ASSIGNMENT.match(text, pos)
        if not match:
            _invalid(text, pos, "Invalid .env syntax")
        name, raw = match.groups()
        if name in result or name.startswith("DOTENV_PUBLIC_KEY"):
            _invalid(text, pos, "Duplicate or reserved variable")
        value = raw.rstrip()
        if value.startswith(('"', "'", "`")):
            value = value[1:-1]
        if encrypted:
            if not _CIPHERTEXT.fullmatch(value):
                _invalid(text, pos, "Unencrypted value or invalid ciphertext")
        elif value.startswith("encrypted:"):
            _invalid(text, pos, "Unexpected encrypted value (decryption incomplete)")
        elif raw.startswith('"'):
            # dotenvx expands escaped newlines inside double quotes.
            value = value.replace("\\n", "\n").replace("\\r", "\r")
        result[name] = value
        pos = match.end()
    if not result:
        raise click.ClickException("No assignments found. Output left unchanged.")
    return result


def _invalid(text: str, pos: int, reason: str) -> Never:
    line = text.count("\n", 0, pos) + 1
    raise click.ClickException(f"{reason} on line {line}.")

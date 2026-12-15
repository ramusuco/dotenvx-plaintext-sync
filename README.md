# dotenvx-plaintext-sync

`dxps` encrypts and decrypts `.env` files with [dotenvx](https://dotenvx.com/). It never prints file contents, even with `-v`.

## Setup

Requires Python 3.11+ and both Git and dotenvx on your PATH. Tested with [dotenvx 1.51.1](https://github.com/dotenvx/dotenvx/releases/tag/v1.51.1). Install from the repository root.

```sh
python -m pip install .
```

Add `envs/` to `.gitignore`, then create `envs/.env.development`. In a Git repository, plaintext files and keys must be ignored and untracked.

## Usage

| Command | Input | Output |
|---|---|---|
| `dxps encrypt development` | `envs/.env.development` | `enc/.env.development.enc` |
| `dxps decrypt development` | `enc/.env.development.enc` | `envs/latest/.env.development` |

Replace `development` with any environment name using ASCII letters, digits, hyphens or underscores.

- **Encryption replaces the entire encrypted file** after verifying that it decrypts to the original values. Omitted keys are removed. Keep secrets out of comments.
- Use UTF-8 and unique `KEY=value` assignments. Quote multiline values. Empty files and malformed assignments are rejected.
- The first encryption creates `envs/keys/development.keys`. Keep it for decryption and re-encryption. Never commit it.
- Decryption asks before overwriting an existing file. After a forced shutdown, check the output directory for plaintext leftovers matching `.env.*.dxps-*`.

## Configuration

Create `dxps.json` in the directory where you run `dxps` to override any default paths. Update `.gitignore` if you move plaintext files or keys.

### Separate output (recommended)

These defaults work without a config file. Review decrypted files in `envs/latest/` without changing your working files.

```json
{
  "plain_dir": "envs",
  "encrypted_dir": "enc",
  "decrypted_dir": "envs/latest",
  "keys_dir": "envs/keys"
}
```

### Decrypt directly into the working file

Override just `decrypted_dir` to match the default `plain_dir`. If `envs/.env.development` already exists, `dxps decrypt development` asks before replacing it.

```json
{
  "decrypted_dir": "envs"
}
```

[MIT License](LICENSE)

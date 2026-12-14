import json
from dataclasses import dataclass
from pathlib import Path
from typing import Self


@dataclass(frozen=True)
class Config:
    plain_dir: Path = Path("envs")
    encrypted_dir: Path = Path("enc")
    decrypted_dir: Path = Path("envs/latest")
    keys_dir: Path = Path("envs/keys")

    @classmethod
    def load(cls) -> Self:
        path = Path.cwd() / "dxps.json"
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not all(
            isinstance(value, str) and value.strip() for value in data.values()
        ):
            raise ValueError("Expected directory paths")
        # The dataclass constructor rejects unknown settings.
        return cls(**{name: path.parent / value for name, value in data.items()})

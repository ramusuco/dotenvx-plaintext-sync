import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from dotenvx_plaintext_sync.cli import cli
from dotenvx_plaintext_sync.crypto import _publish

PLAIN = Path("envs/.env.development")
ENC = Path("enc/.env.development.enc")
KEY = Path("envs/keys/development.keys")
LATEST = Path("envs/latest/.env.development")
SECRET = "dummy-value-never-print"


class CliTests(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()
        self.enterContext(self.runner.isolated_filesystem())
        Path(".gitignore").write_text("envs/\n", encoding="utf-8")
        PLAIN.parent.mkdir()
        PLAIN.write_text(f"PRIVATE_SETTING={SECRET}\n", encoding="utf-8")

    def invoke(self, *args, code=0, answer=None):
        with self.assertNoLogs("dotenvx_plaintext_sync", level="DEBUG"):
            result = self.runner.invoke(cli, args, input=answer, catch_exceptions=False)
        self.assertEqual(result.exit_code, code, result.output)
        self.assertNotIn("PRIVATE_SETTING", result.output)
        self.assertNotIn(SECRET, result.output)
        self.assertNotIn("Traceback", result.output)
        return result.output

    def test_only_two_commands(self):
        self.assertEqual(set(cli.commands), {"encrypt", "decrypt"})
        self.invoke("encrypt", "development", "--update", code=2)

    @unittest.skipUnless(shutil.which("dotenvx"), "requires dotenvx")
    def test_replaces_entire_file_and_decrypts_separately(self):
        self.invoke("--verbose", "encrypt", "development")
        self.assertNotIn(SECRET, ENC.read_text(encoding="utf-8"))
        key = KEY.read_bytes()
        self.invoke("decrypt", "development")
        self.assertEqual(LATEST.read_text(encoding="utf-8"), PLAIN.read_text(encoding="utf-8"))

        PLAIN.write_text("OTHER=updated\n", encoding="utf-8")
        self.invoke("encrypt", "development")
        self.assertEqual(KEY.read_bytes(), key)
        PLAIN.write_text("LOCAL=only\n", encoding="utf-8")
        self.invoke("--verbose", "decrypt", "development", answer="y\n")
        self.assertEqual(LATEST.read_text(encoding="utf-8"), "OTHER=updated\n")
        self.assertEqual(PLAIN.read_text(encoding="utf-8"), "LOCAL=only\n")
        self.assertFalse(Path("tmp/dxps").exists())

    def test_subprocess_errors_never_print_output(self):
        ENC.parent.mkdir()
        ENC.write_text("PRIVATE_SETTING=encrypted:dummy\n", encoding="utf-8")
        KEY.parent.mkdir()
        KEY.touch()
        original = ENC.read_bytes()
        self.enterContext(patch("dotenvx_plaintext_sync.crypto.in_repository", return_value=False))
        failure = subprocess.CalledProcessError(
            17, "dotenvx", output=SECRET.encode(), stderr=SECRET.encode()
        )
        for action in ("encrypt", "decrypt"):
            for options in ([], ["--verbose"]):
                with patch("subprocess.run", side_effect=failure) as run:
                    output = self.invoke(*options, action, "development", code=1)
                    self.assertIn("exit code 17", output)
                    self.assertEqual(run.call_args.kwargs["stdout"], subprocess.PIPE)
                    self.assertEqual(run.call_args.kwargs["stderr"], subprocess.DEVNULL)
        self.assertEqual(ENC.read_bytes(), original)
        self.assertFalse(LATEST.exists())
        self.assertFalse(Path("tmp/dxps").exists())

    def test_rejects_plaintext_without_printing_the_line(self):
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value=PLAIN.read_text()):
            output = self.invoke("--verbose", "encrypt", "development", code=1)
        self.assertIn("line 1", output)
        self.assertFalse(ENC.exists())

    def test_missing_key_blocks_replacement(self):
        ENC.parent.mkdir()
        ENC.touch()
        with patch("subprocess.run") as run:
            self.assertIn("Missing key", self.invoke("encrypt", "development", code=1))
        run.assert_not_called()

    def test_git_ignore_and_tracked_files(self):
        subprocess.run(["git", "init", "-q"], check=True, capture_output=True)
        Path(".gitignore").write_text("*.keys\n", encoding="utf-8")
        self.assertIn(".gitignore", self.invoke("encrypt", "development", code=1))
        Path(".gitignore").write_text(".env.*\n*.keys\n", encoding="utf-8")
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value="X=encrypted:d"):
            self.invoke("encrypt", "development")
        KEY.parent.mkdir(exist_ok=True)
        KEY.touch()
        subprocess.run(["git", "add", "-f", str(KEY)], check=True, capture_output=True)
        self.assertIn("untracked", self.invoke("encrypt", "development", code=1))

    def test_invalid_configuration_is_not_echoed(self):
        Path("dxps.json").write_text(SECRET, encoding="utf-8")
        self.invoke("--verbose", "encrypt", "development", code=1)

    def test_incomplete_decryption_preserves_previous_output(self):
        ENC.parent.mkdir()
        ENC.write_text("PRIVATE_SETTING=encrypted:dummy\n", encoding="utf-8")
        KEY.parent.mkdir()
        KEY.touch()
        LATEST.parent.mkdir()
        LATEST.write_text(SECRET, encoding="utf-8")
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value=ENC.read_text()):
            output = self.invoke("--verbose", "decrypt", "development", code=1, answer="y\n")
        self.assertIn("incomplete", output)
        self.assertEqual(LATEST.read_text(encoding="utf-8"), SECRET)

    def test_json_direct_decrypt_requires_confirmation(self):
        Path("dxps.json").write_text(json.dumps({"decrypted_dir": "envs"}))
        ENC.parent.mkdir()
        ENC.write_text("PRIVATE_SETTING=encrypted:dummy\n")
        KEY.parent.mkdir()
        KEY.touch()
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value="X=test\n") as run:
            self.invoke("decrypt", "development", code=1, answer="n\n")
            run.assert_not_called()
            self.assertIn(SECRET, PLAIN.read_text())
            self.invoke("decrypt", "development", answer="y\n")
            self.assertEqual(PLAIN.read_text(), "X=test\n")

    def test_failed_replace_leaves_old_file_and_no_staging_file(self):
        with patch.object(Path, "replace", side_effect=OSError):
            with self.assertRaises(OSError):
                _publish(PLAIN, "new", False)
        self.assertIn(SECRET, PLAIN.read_text())
        self.assertEqual(list(PLAIN.parent.iterdir()), [PLAIN])

    def test_interrupted_write_preserves_previous_output(self):
        original = PLAIN.read_bytes()
        with patch("os.fsync", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                _publish(PLAIN, "new contents", False)
        self.assertEqual(PLAIN.read_bytes(), original)
        self.assertEqual(list(PLAIN.parent.iterdir()), [PLAIN])

    def test_git_must_ignore_staging_file_before_plaintext_is_written(self):
        subprocess.run(["git", "init", "-q"], check=True, capture_output=True)
        Path(".gitignore").write_text("*.keys\n.env.development\n")
        ENC.parent.mkdir()
        ENC.write_text("X=encrypted:dummy\n")
        KEY.parent.mkdir()
        KEY.touch()
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value="X=test\n"):
            output = self.invoke("decrypt", "development", code=1)
            self.assertIn("Temporary plaintext", output)
            self.assertEqual(list(LATEST.parent.iterdir()), [])
            Path(".gitignore").write_text("envs/\n")
            self.invoke("decrypt", "development")
            self.assertEqual(LATEST.read_text(), "X=test\n")

    def test_custom_json_directories_without_repository(self):
        Path("dxps.json").write_text(json.dumps({
            "plain_dir": "local",
            "encrypted_dir": "shared",
            "decrypted_dir": "preview",
            "keys_dir": "local/keys",
        }))
        Path("local").mkdir()
        Path("local/.env.qa-1").write_text("X=test\n")
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value="X=encrypted:x"):
            self.assertIn("Warning", self.invoke("encrypt", "qa-1"))
        self.assertTrue(Path("shared/.env.qa-1.enc").is_file())
        Path("local/keys/qa-1.keys").touch()
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value="X=test\n"):
            self.invoke("decrypt", "qa-1")
        self.assertEqual(Path("preview/.env.qa-1").read_text(), "X=test\n")

    def test_git_failure_blocks_execution(self):
        with patch("subprocess.run", side_effect=OSError(SECRET)):
            self.assertIn("Git", self.invoke("encrypt", "development", code=1))

    def test_unknown_json_key(self):
        Path("dxps.json").write_text('{"typo": "envs"}')
        self.assertIn("dxps.json", self.invoke("encrypt", "development", code=1))

    @unittest.skipUnless(shutil.which("dotenvx"), "requires dotenvx")
    def test_legacy_key_round_trip(self):
        ENC.parent.mkdir()
        KEY.parent.mkdir()
        shutil.copyfile(PLAIN, ENC)
        subprocess.run(
            ["dotenvx", "encrypt", "-fk", str(KEY), "-f", str(ENC)],
            check=True, capture_output=True,
        )
        old_key = KEY.read_bytes()
        PLAIN.write_text("REPLACED=one\n")
        self.invoke("encrypt", "development")
        self.assertEqual(old_key, KEY.read_bytes())
        self.invoke("decrypt", "development")
        self.assertEqual(LATEST.read_text(), PLAIN.read_text())

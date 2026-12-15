import json
import os
import shutil
import subprocess
import unittest
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from click.testing import CliRunner
from filelock import FileLock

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
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(chdir(directory))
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
        self.enterContext(
            patch("dotenvx_plaintext_sync.crypto.require_ignored", return_value=False)
        )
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
        with patch(
            "dotenvx_plaintext_sync.crypto._run_dotenvx",
            side_effect=["PRIVATE_SETTING=encrypted:d", PLAIN.read_text()],
        ):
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
        ENC.write_text("X=encrypted:dummy\n")
        KEY.parent.mkdir()
        KEY.touch()
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value="X=test\n") as run:
            self.invoke("decrypt", "development", code=1, answer="n\n")
            run.assert_not_called()
            self.assertIn(SECRET, PLAIN.read_text())
            self.invoke("decrypt", "development", answer="y\n")
            self.assertEqual(PLAIN.read_text(), "X=test\n")

    def test_failed_replace_leaves_old_file_and_no_staging_file(self):
        with patch.object(Path, "replace", side_effect=OSError), self.assertRaises(OSError):
            _publish(PLAIN, "new", False)
        self.assertIn(SECRET, PLAIN.read_text())
        self.assertEqual(list(PLAIN.parent.iterdir()), [PLAIN])

    def test_interrupted_write_preserves_previous_output(self):
        original = PLAIN.read_bytes()
        with patch("os.fsync", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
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
        Path("dxps.json").write_text(
            json.dumps(
                {
                    "plain_dir": "local",
                    "encrypted_dir": "shared",
                    "decrypted_dir": "preview",
                    "keys_dir": "local/keys",
                }
            )
        )
        Path("local").mkdir()
        Path("local/.env.qa-1").write_text("X=test\n")
        with patch(
            "dotenvx_plaintext_sync.crypto._run_dotenvx",
            side_effect=["X=encrypted:x", "X=test\n"],
        ):
            self.assertIn("Warning", self.invoke("encrypt", "qa-1"))
        self.assertTrue(Path("shared/.env.qa-1.enc").is_file())
        Path("local/keys/qa-1.keys").touch()
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value="X=test\n"):
            self.invoke("decrypt", "qa-1")
        self.assertEqual(Path("preview/.env.qa-1").read_text(), "X=test\n")

    def test_git_failure_blocks_execution(self):
        with patch("subprocess.run", side_effect=OSError(SECRET)):
            self.assertIn("Git", self.invoke("encrypt", "development", code=1))

    def test_git_rules_follow_configured_directories(self):
        subprocess.run(["git", "init", "-q", "envs"], check=True, capture_output=True)
        with patch("dotenvx_plaintext_sync.crypto._run_dotenvx") as run:
            self.assertIn(".gitignore", self.invoke("encrypt", "development", code=1))
            run.assert_not_called()
        self.assertFalse(KEY.exists())

    def test_unknown_json_key(self):
        Path("dxps.json").write_text('{"typo": "envs"}')
        self.assertIn("dxps.json", self.invoke("encrypt", "development", code=1))

    def test_failed_round_trip_preserves_existing_encrypted_file(self):
        KEY.parent.mkdir()
        KEY.touch()
        ENC.parent.mkdir()
        ENC.write_bytes(b"previous")
        for output in ("", "PRIVATE_SETTING=changed", "OTHER=changed"):
            with (
                self.subTest(output=output),
                patch(
                    "dotenvx_plaintext_sync.crypto._run_dotenvx",
                    side_effect=["PRIVATE_SETTING=encrypted:dummy", output],
                ),
            ):
                self.invoke("encrypt", "development", code=1)
                self.assertEqual(ENC.read_bytes(), b"previous")
                self.assertEqual(list(ENC.parent.iterdir()), [ENC])

    def test_invalid_input_stops_before_encryption(self):
        for text in ("", "# only", "X=1\nX=2", 'X="oops\n' + SECRET, "X=encrypted:dummy"):
            PLAIN.write_text(text, encoding="utf-8")
            with patch("dotenvx_plaintext_sync.crypto._run_dotenvx") as run:
                self.invoke("-v", "encrypt", "development", code=1)
                run.assert_not_called()
                self.assertFalse(ENC.exists())
                self.assertFalse(KEY.exists())

    def test_unencrypted_tail_or_missing_assignment_is_not_published(self):
        for text in ("PRIVATE_SETTING=encrypted:data\n" + SECRET, "OTHER=encrypted:data"):
            with patch("dotenvx_plaintext_sync.crypto._run_dotenvx", return_value=text):
                self.invoke("encrypt", "development", code=1)
                self.assertFalse(ENC.exists())

    def test_concurrent_operation_is_rejected(self):
        KEY.parent.mkdir()
        with (
            FileLock(KEY.with_suffix(".keys.lock")),
            patch("dotenvx_plaintext_sync.crypto._run_dotenvx") as run,
        ):
            output = self.invoke("encrypt", "development", code=1)
            self.assertIn("Another operation", output)
            run.assert_not_called()
            self.assertFalse(ENC.exists())

    def test_timeout_does_not_print_captured_output(self):
        failure = subprocess.TimeoutExpired("dotenvx", 60, output=SECRET.encode())
        with (
            patch("dotenvx_plaintext_sync.crypto.require_ignored", return_value=False),
            patch("subprocess.run", side_effect=failure),
        ):
            self.assertIn("timed out", self.invoke("-v", "encrypt", "development", code=1))
        self.assertFalse(ENC.exists())

    @unittest.skipUnless(shutil.which("dotenvx"), "requires dotenvx")
    def test_git_project_round_trip_keeps_comments_and_multiline_values(self):
        subprocess.run(["git", "init", "-q"], check=True, capture_output=True)
        body = (
            "# Heading\r\n\r\n"
            'PRIVATE_SETTING="first\nDOTENV_PUBLIC_KEY=part of value\nlast"\n'
            "UNICODE=日本語\n"
            'EMPTY=""\n'
            "export FLAG=ok # comment\n"
            "NO_FINAL_NEWLINE=last"
        ).encode()
        PLAIN.write_bytes(body)
        self.invoke("-v", "encrypt", "development")
        self.assertNotIn(b"part of value", ENC.read_bytes())
        self.invoke("-v", "decrypt", "development")
        self.assertEqual(LATEST.read_bytes(), body)
        self.assertEqual(PLAIN.read_bytes(), body)
        if os.name == "posix":
            for path in (LATEST, KEY):
                self.assertEqual(path.stat().st_mode & 0o077, 0)

    @unittest.skipUnless(shutil.which("dotenvx"), "requires dotenvx")
    def test_incorrect_decryption_key_keeps_previous_output(self):
        self.invoke("encrypt", "development")
        KEY.write_text("DOTENV_PRIVATE_KEY_DEVELOPMENT=" + "1" * 64 + "\n")
        LATEST.parent.mkdir()
        LATEST.write_bytes(b"old")
        self.invoke("decrypt", "development", answer="y\n", code=1)
        self.assertEqual(LATEST.read_bytes(), b"old")

    @unittest.skipUnless(shutil.which("dotenvx"), "requires dotenvx")
    def test_legacy_key_round_trip(self):
        ENC.parent.mkdir()
        KEY.parent.mkdir()
        shutil.copyfile(PLAIN, ENC)
        subprocess.run(
            ["dotenvx", "encrypt", "-fk", str(KEY), "-f", str(ENC)],
            check=True,
            capture_output=True,
        )
        old_key = KEY.read_bytes()
        self.invoke("decrypt", "development")
        self.assertEqual(LATEST.read_bytes(), PLAIN.read_bytes())
        PLAIN.write_text("REPLACED=one\n")
        self.invoke("encrypt", "development")
        self.assertEqual(old_key, KEY.read_bytes())
        self.invoke("decrypt", "development", answer="y\n")
        self.assertEqual(LATEST.read_text(), PLAIN.read_text())

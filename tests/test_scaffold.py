"""Phase 0 smoke tests: the CLI parses and the settings load and validate."""

import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from examgen.__main__ import build_parser, main
from examgen.config import PROJECT_ROOT, Settings

COMMANDS = ["ingest-sample", "ingest", "demo", "serve", "eval", "export-schema", "export-graph"]


def test_module_help_runs():
    result = subprocess.run(
        [sys.executable, "-m", "examgen", "--help"],
        cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    for command in COMMANDS:
        assert command in result.stdout


def test_every_command_has_help():
    parser = build_parser()
    for command in COMMANDS:
        with pytest.raises(SystemExit) as exc:
            parser.parse_args([command, "--help"])
        assert exc.value.code == 0


def test_command_is_required():
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_settings_defaults_without_env_file():
    s = Settings(_env_file=None)
    assert s.llm_provider == "google_genai"
    assert s.embeddings_provider == "fastembed"
    assert s.port == 8100
    assert s.allow_no_auth is False
    # Relative DATA_DIR resolves inside the project folder.
    assert s.data_dir == (PROJECT_ROOT / "data").resolve()
    assert s.chroma_dir == s.data_dir / "chroma"
    assert s.max_upload_bytes == 25 * 1024 * 1024


def test_settings_reject_inverted_novelty_thresholds():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, novelty_similar=0.95, novelty_too_similar=0.90)


def test_env_example_covers_every_setting():
    example = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
    keys = {
        line.split("=", 1)[0].strip()
        for line in example.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert keys == {name.upper() for name in Settings.model_fields}


def test_env_example_is_valid_config(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text((PROJECT_ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    s = Settings(_env_file=env_file)
    assert s.llm_max_rpm == 8
    assert s.novelty_similar == 0.80


def test_unfinished_commands_exit_1_with_a_message(monkeypatch, capsys):
    import examgen.__main__ as cli

    monkeypatch.setattr(cli, "_export_schema", cli._not_ready("export-schema", 1))
    assert cli.main(["export-schema"]) == 1
    assert "'export-schema' is not implemented yet (build phase 1)." in capsys.readouterr().err
    with pytest.raises(NotImplementedError):
        cli._not_ready("demo", 6)(None)

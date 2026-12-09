"""The CTranslate2 conversion tool: pinned sources, provenance and the model card."""

import hashlib
import sys
from pathlib import Path

import pytest

TRAINING_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TRAINING_DIR))

import convert_ct2  # noqa: E402

CARD = TRAINING_DIR / "engine_card_persian_turbo.md"


def test_hub_sources_parse_into_repo_and_revision():
    assert convert_ct2.parse_source("org/model@abc123") == ("org/model", "abc123")
    assert convert_ct2.parse_source("org/model") == ("org/model", None)


@pytest.mark.parametrize("spec", ["model", "org/model@", "org/", "/model", "a/b/c"])
def test_malformed_sources_are_rejected(spec):
    with pytest.raises(ValueError):
        convert_ct2.parse_source(spec)


def test_a_local_folder_is_a_source_without_revision(tmp_path):
    assert convert_ct2.parse_source(str(tmp_path)) == (str(tmp_path), None)


def test_file_digests_cover_nested_files_with_posix_names(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "model.bin").write_bytes(b"weights")
    (tmp_path / "sub" / "config.json").write_bytes(b"{}")
    assert convert_ct2.file_digests(tmp_path) == {
        "model.bin": hashlib.sha256(b"weights").hexdigest(),
        "sub/config.json": hashlib.sha256(b"{}").hexdigest(),
    }


def test_ci_run_url_only_inside_github_actions(monkeypatch):
    for name in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"):
        monkeypatch.delenv(name, raising=False)
    assert convert_ct2.ci_run_url() is None
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "Abolfazlrwm/sokhan")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    assert convert_ct2.ci_run_url() == "https://github.com/Abolfazlrwm/sokhan/actions/runs/42"


def _card_values(**overrides):
    values = {
        "source": "givia/whisper-large-v3-turbo-persian",
        "source_url": "https://huggingface.co/givia/whisper-large-v3-turbo-persian/tree/abc",
        "source_revision": "abc",
        "quantization": "int8",
        "ctranslate2": "4.9.2",
        "model_sha256": "f" * 64,
        "repo_id": "Abol0pati/whisper-large-v3-turbo-persian-ct2",
    }
    values.update(overrides)
    return values


def test_the_engine_card_renders_completely_with_licence_and_attribution():
    card = convert_ct2.render_card(CARD.read_text(encoding="utf-8"), _card_values())
    assert "{{" not in card
    assert card.startswith("---\n")
    assert "license: cc-by-4.0" in card
    assert "base_model: givia/whisper-large-v3-turbo-persian" in card
    assert "Changes from the original" in card  # CC-BY requires indicating changes
    assert 'WhisperModel("Abol0pati/whisper-large-v3-turbo-persian-ct2"' in card
    assert "f" * 64 in card


def test_an_unfilled_placeholder_fails_instead_of_publishing_a_blank():
    with pytest.raises(ValueError, match="repo_id"):
        convert_ct2.render_card("model {{repo_id}}", {"source": "x"})


def test_quantization_choices_match_ctranslate2_names():
    assert set(convert_ct2.QUANTIZATIONS) <= {
        "int8",
        "int8_float16",
        "int8_bfloat16",
        "int16",
        "float16",
        "bfloat16",
        "float32",
    }


def test_json_outputs_get_lf_line_endings_on_every_platform(tmp_path):
    (tmp_path / "config.json").write_bytes(b'{\r\n  "a": 1\r\n}')
    (tmp_path / "tokenizer.json").write_bytes(b'{"already": "lf"}\n')
    (tmp_path / "model.bin").write_bytes(b"\r\n binary is never touched")
    assert convert_ct2.normalize_line_endings(tmp_path) == ["config.json"]
    assert (tmp_path / "config.json").read_bytes() == b'{\n  "a": 1\n}'
    assert (tmp_path / "tokenizer.json").read_bytes() == b'{"already": "lf"}\n'
    assert (tmp_path / "model.bin").read_bytes() == b"\r\n binary is never touched"

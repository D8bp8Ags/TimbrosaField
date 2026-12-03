"""Unit tests for wav_save_strategies.py.

These strategies are Qt-free, so no QApplication is required. Tests use
tmp_path and monkeypatch concrete filesystem/injection calls only — no
dialogs, no real user files.

The save-manager's QDialog/QMessageBox UI layer (wav_save_manager.py) is not
covered here; that Qt-coupling is a known, separate concern tracked for
Fase 5 of the refactor plan, not addressed by this test task.
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest import mock

import pytest

import my_app.wav.save_strategies as wss
from tests.fixtures.wav import builder as wavbuild


@pytest.fixture
def source_wav(write_wav):
    """A minimal valid source WAV file path."""
    return write_wav(wavbuild.make_minimal_wav())


# ---------------------------------------------------------------------------
# save_as_edit_copy
# ---------------------------------------------------------------------------


def test_save_as_edit_copy_success(source_wav):
    result = wss.WavSaveStrategies.save_as_edit_copy(source_wav, {"INAM": "X"})

    assert result.success is True
    assert result.operation_type == "edit_copy"
    assert result.output_path.endswith("_edit.wav")
    assert os.path.exists(result.output_path)
    assert os.path.exists(source_wav)  # original untouched


def test_save_as_edit_copy_increments_on_existing_file(source_wav, tmp_path):
    base = os.path.splitext(source_wav)[0]
    existing_edit = base + "_edit.wav"
    with open(existing_edit, "wb") as f:
        f.write(b"already here")

    result = wss.WavSaveStrategies.save_as_edit_copy(source_wav, {"INAM": "X"})

    assert result.success is True
    assert result.output_path != existing_edit
    assert result.output_path.endswith("_edit_1.wav")


def test_save_as_edit_copy_validation_error_missing_source(tmp_path):
    missing = str(tmp_path / "does_not_exist.wav")

    result = wss.WavSaveStrategies.save_as_edit_copy(missing, {"INAM": "X"})

    assert result.success is False
    assert "does not exist" in result.error_message


def test_save_as_edit_copy_validation_error_bad_extension(tmp_path):
    not_wav = tmp_path / "file.txt"
    not_wav.write_text("hello")

    result = wss.WavSaveStrategies.save_as_edit_copy(str(not_wav), {"INAM": "X"})

    assert result.success is False
    assert "must be WAV format" in result.error_message


def test_save_as_edit_copy_write_error_is_reported(source_wav):
    with mock.patch(
        "my_app.wav.save_strategies.inject_info_chunk", side_effect=OSError("disk full")
    ):
        result = wss.WavSaveStrategies.save_as_edit_copy(source_wav, {"INAM": "X"})

    assert result.success is False
    assert "disk full" in result.error_message
    # No half-written edit copy should remain.
    base = os.path.splitext(source_wav)[0]
    assert not os.path.exists(base + "_edit.wav")


# ---------------------------------------------------------------------------
# save_in_place
# ---------------------------------------------------------------------------


def test_save_in_place_success(source_wav):
    original_size = os.path.getsize(source_wav)

    result = wss.WavSaveStrategies.save_in_place(source_wav, {"INAM": "In Place"})

    assert result.success is True
    assert result.output_path == source_wav
    assert os.path.getsize(source_wav) > original_size


def test_save_in_place_cancelled_by_confirm_callback(source_wav):
    original_bytes = open(source_wav, "rb").read()

    result = wss.WavSaveStrategies.save_in_place(
        source_wav, {"INAM": "X"}, confirm_callback=lambda: False
    )

    assert result.success is False
    assert "cancelled" in result.error_message.lower()
    assert open(source_wav, "rb").read() == original_bytes


def test_save_in_place_write_error_rolls_back_and_cleans_temp_file(source_wav):
    original_bytes = open(source_wav, "rb").read()

    with mock.patch(
        "my_app.wav.save_strategies.inject_info_chunk", side_effect=OSError("disk full")
    ):
        result = wss.WavSaveStrategies.save_in_place(source_wav, {"INAM": "X"})

    assert result.success is False
    assert "disk full" in result.error_message
    # Original file must be untouched (os.replace never ran).
    assert open(source_wav, "rb").read() == original_bytes
    # Temp file must be cleaned up.
    assert not os.path.exists(source_wav + ".tmp")


def test_save_in_place_output_is_re_parseable(source_wav):
    import my_app.wav.analyzer as wa

    result = wss.WavSaveStrategies.save_in_place(source_wav, {"INAM": "Parseable"})

    assert result.success is True
    parsed = wa.wav_analyze(source_wav)
    assert parsed["info"]["INAM"] == "Parseable"


# ---------------------------------------------------------------------------
# save_with_backup
# ---------------------------------------------------------------------------


def test_save_with_backup_success_creates_backup_and_updates_original(source_wav):
    original_bytes = open(source_wav, "rb").read()

    result = wss.WavSaveStrategies.save_with_backup(source_wav, {"INAM": "Backed up"})

    assert result.success is True
    assert result.backup_path == source_wav + ".bak"
    assert os.path.exists(result.backup_path)
    # Backup preserves the pre-save content.
    assert open(result.backup_path, "rb").read() == original_bytes
    # Original path now contains the mutated content.
    import my_app.wav.analyzer as wa

    assert wa.wav_analyze(source_wav)["info"]["INAM"] == "Backed up"


def test_save_with_backup_write_error_preserves_original_and_cleans_temp(source_wav):
    original_bytes = open(source_wav, "rb").read()

    with mock.patch(
        "my_app.wav.save_strategies.inject_info_chunk", side_effect=OSError("disk full")
    ):
        result = wss.WavSaveStrategies.save_with_backup(source_wav, {"INAM": "X"})

    assert result.success is False
    assert open(source_wav, "rb").read() == original_bytes
    assert not os.path.exists(source_wav + ".tmp")


def test_save_with_backup_validation_error_creates_no_backup(tmp_path):
    missing = str(tmp_path / "missing.wav")

    result = wss.WavSaveStrategies.save_with_backup(missing, {"INAM": "X"})

    assert result.success is False
    assert not os.path.exists(missing + ".bak")


def test_save_with_backup_keeps_existing_backup_on_second_save(source_wav):
    original_bytes = Path(source_wav).read_bytes()

    first = wss.WavSaveStrategies.save_with_backup(source_wav, {"INAM": "First"})
    second = wss.WavSaveStrategies.save_with_backup(source_wav, {"INAM": "Second"})

    assert first.success is True
    assert second.success is True
    assert second.backup_path == source_wav + ".bak"
    # The backup still holds the untouched original, not the first edit.
    assert Path(source_wav + ".bak").read_bytes() == original_bytes
    import my_app.wav.analyzer as wa

    assert wa.wav_analyze(source_wav)["info"]["INAM"] == "Second"


def test_save_with_backup_failure_removes_backup_it_created(source_wav):
    with mock.patch(
        "my_app.wav.save_strategies.inject_info_chunk", side_effect=OSError("disk full")
    ):
        result = wss.WavSaveStrategies.save_with_backup(source_wav, {"INAM": "X"})

    assert result.success is False
    assert not os.path.exists(source_wav + ".bak")


def test_save_with_backup_failure_keeps_preexisting_backup(source_wav):
    with open(source_wav + ".bak", "wb") as f:
        f.write(b"original backup")

    with mock.patch(
        "my_app.wav.save_strategies.inject_info_chunk", side_effect=OSError("disk full")
    ):
        result = wss.WavSaveStrategies.save_with_backup(source_wav, {"INAM": "X"})

    assert result.success is False
    assert Path(source_wav + ".bak").read_bytes() == b"original backup"


def test_batch_backup_repeated_runs_keep_original_backup(source_wav):
    original_bytes = Path(source_wav).read_bytes()

    for tags in ("birds", "birds, wind"):
        result = wss.WavSaveStrategies.save_batch_style(
            source_wav, {"ICMT": tags}, use_backup=True
        )
        assert result.success is True

    assert Path(source_wav + ".bak").read_bytes() == original_bytes


def test_ensure_backup_creates_once(source_wav):
    path, created = wss.ensure_backup(source_wav)
    assert created is True
    assert path == source_wav + ".bak"

    with open(source_wav, "ab") as f:
        f.write(b"\x00\x00")
    path_again, created_again = wss.ensure_backup(source_wav)

    assert created_again is False
    assert path_again == path
    assert os.path.getsize(path) == os.path.getsize(source_wav) - 2


# ---------------------------------------------------------------------------
# Corrupt or fake WAV input
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_wav(tmp_path):
    """A file with a .wav extension that is not a RIFF/WAVE file."""
    path = tmp_path / "fake.wav"
    path.write_bytes(b"this is not a wave file at all")
    return str(path)


@pytest.mark.parametrize(
    "save",
    [
        lambda p: wss.WavSaveStrategies.save_as_edit_copy(p, {"INAM": "X"}),
        lambda p: wss.WavSaveStrategies.save_in_place(p, {"INAM": "X"}),
        lambda p: wss.WavSaveStrategies.save_with_backup(p, {"INAM": "X"}),
        lambda p: wss.WavSaveStrategies.save_with_custom_name(
            p, {"INAM": "X"}, custom_name="renamed"
        ),
        lambda p: wss.WavSaveStrategies.save_batch_style(p, {"INAM": "X"}),
        lambda p: wss.WavSaveStrategies.save_batch_style(
            p, {"INAM": "X"}, use_backup=True
        ),
    ],
    ids=[
        "edit_copy",
        "in_place",
        "with_backup",
        "custom_name",
        "batch",
        "batch_backup",
    ],
)
def test_fake_wav_is_reported_not_raised(fake_wav, tmp_path, save):
    original_bytes = Path(fake_wav).read_bytes()

    result = save(fake_wav)

    assert result.success is False
    assert "WAVE" in result.error_message
    assert Path(fake_wav).read_bytes() == original_bytes
    # No backup, temp or output files are left behind.
    assert sorted(os.listdir(tmp_path)) == ["fake.wav"]


def test_truncated_header_wav_is_reported_not_raised(tmp_path):
    path = tmp_path / "short.wav"
    path.write_bytes(b"RIFF")

    result = wss.WavSaveStrategies.save_in_place(str(path), {"INAM": "X"})

    assert result.success is False
    assert path.read_bytes() == b"RIFF"


def test_inject_value_error_becomes_save_error(source_wav):
    with mock.patch(
        "my_app.wav.save_strategies.inject_info_chunk",
        side_effect=ValueError("Input file is not a valid WAVE file"),
    ):
        result = wss.WavSaveStrategies.save_as_edit_copy(source_wav, {"INAM": "X"})

    assert result.success is False
    assert "not a valid WAVE file" in result.error_message


# ---------------------------------------------------------------------------
# save_with_custom_name
# ---------------------------------------------------------------------------


def test_save_with_custom_name_success(source_wav, tmp_path):
    result = wss.WavSaveStrategies.save_with_custom_name(
        source_wav, {"INAM": "Custom"}, custom_name="my_recording"
    )

    assert result.success is True
    assert os.path.basename(result.output_path) == "my_recording.wav"
    assert os.path.exists(result.output_path)


def test_save_with_custom_name_adds_wav_extension_if_missing(source_wav):
    result = wss.WavSaveStrategies.save_with_custom_name(
        source_wav, {"INAM": "X"}, custom_name="no_extension"
    )

    assert result.success is True
    assert result.output_path.endswith("no_extension.wav")


def test_save_with_custom_name_rejects_empty_name(source_wav):
    result = wss.WavSaveStrategies.save_with_custom_name(
        source_wav, {"INAM": "X"}, custom_name="   "
    )

    assert result.success is False
    assert "empty" in result.error_message.lower()


def test_save_with_custom_name_increments_on_existing_file(source_wav, tmp_path):
    existing = tmp_path / "taken.wav"
    existing.write_bytes(b"already here")

    result = wss.WavSaveStrategies.save_with_custom_name(
        source_wav, {"INAM": "X"}, custom_name="taken"
    )

    assert result.success is True
    assert result.output_path != str(existing)
    assert result.output_path.endswith("taken_1.wav")


# ---------------------------------------------------------------------------
# SaveResult.files_created bookkeeping
# ---------------------------------------------------------------------------


def test_save_result_tracks_output_and_backup_paths(source_wav):
    result = wss.WavSaveStrategies.save_with_backup(source_wav, {"INAM": "X"})

    assert result.output_path in result.files_created
    assert result.backup_path in result.files_created


def test_save_result_failure_has_no_files_created(tmp_path):
    missing = str(tmp_path / "missing.wav")

    result = wss.WavSaveStrategies.save_as_edit_copy(missing, {"INAM": "X"})

    assert result.files_created == []

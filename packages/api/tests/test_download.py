"""Tests for the yt-dlp download service (subprocess-based)."""

import asyncio
import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock


@pytest.mark.asyncio
async def test_download_audio_success(tmp_path):
    """Test that download_audio calls yt-dlp subprocess and returns the downloaded file."""
    from dropcrate.services.download import download_audio

    # Create a fake downloaded file so _find_most_recent finds it
    fake_file = tmp_path / "Artist - Title.m4a"
    fake_file.write_bytes(b"\x00" * 1024)

    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = ""
    mock_result.stderr = ""

    with patch("dropcrate.services.download.subprocess.run", return_value=mock_result):
        result = await download_audio("https://www.youtube.com/watch?v=abc123", tmp_path)

    assert result == fake_file
    assert result.exists()


@pytest.mark.asyncio
async def test_download_audio_no_file_raises(tmp_path):
    """Test that download_audio raises when yt-dlp succeeds but no audio file found."""
    from dropcrate.services.download import download_audio

    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = ""
    mock_result.stderr = ""

    # Also mock the retry attempt
    mock_result_retry = MagicMock()
    mock_result_retry.returncode = 0
    mock_result_retry.stdout = ""
    mock_result_retry.stderr = ""

    with patch("dropcrate.services.download.subprocess.run", return_value=mock_result):
        with pytest.raises(RuntimeError, match="no output file found"):
            await download_audio("https://www.youtube.com/watch?v=bad", tmp_path)


@pytest.mark.asyncio
async def test_download_audio_retry_on_failure(tmp_path):
    """Test that download_audio retries with relaxed format on first failure."""
    from dropcrate.services.download import download_audio

    fake_file = tmp_path / "retry_file.m4a"
    fake_file.write_bytes(b"\x00" * 1024)

    # First call fails, retry succeeds
    fail_result = MagicMock()
    fail_result.returncode = 1
    fail_result.stdout = ""
    fail_result.stderr = "ERROR: unable to download"

    success_result = MagicMock()
    success_result.returncode = 0
    success_result.stdout = ""
    success_result.stderr = ""

    with patch("dropcrate.services.download.subprocess.run", side_effect=[fail_result, success_result]):
        result = await download_audio("https://www.youtube.com/watch?v=retry", tmp_path)

    assert result == fake_file


@pytest.mark.asyncio
async def test_download_audio_both_attempts_fail(tmp_path):
    """Test that download_audio raises after both attempts fail."""
    from dropcrate.services.download import download_audio

    fail_result = MagicMock()
    fail_result.returncode = 1
    fail_result.stdout = ""
    fail_result.stderr = "ERROR: completely failed"

    with patch("dropcrate.services.download.subprocess.run", return_value=fail_result):
        with pytest.raises(RuntimeError, match="completely failed"):
            await download_audio("https://www.youtube.com/watch?v=fail", tmp_path)


def test_find_most_recent(tmp_path):
    """Test _find_most_recent picks the newest audio file."""
    from dropcrate.services.download import _find_most_recent
    import time

    f1 = tmp_path / "old.m4a"
    f1.write_bytes(b"\x00")
    time.sleep(0.05)
    f2 = tmp_path / "new.m4a"
    f2.write_bytes(b"\x00")

    result = _find_most_recent(tmp_path)
    assert result == f2


def test_find_most_recent_empty(tmp_path):
    """Test _find_most_recent returns None for empty directory."""
    from dropcrate.services.download import _find_most_recent

    result = _find_most_recent(tmp_path)
    assert result is None


def test_find_most_recent_ignores_non_audio(tmp_path):
    """Test _find_most_recent ignores non-audio files."""
    from dropcrate.services.download import _find_most_recent

    (tmp_path / "readme.txt").write_text("hello")
    (tmp_path / "image.jpg").write_bytes(b"\xff")

    result = _find_most_recent(tmp_path)
    assert result is None


@pytest.mark.asyncio
async def test_download_uses_cookies_config(tmp_path):
    """Test that download passes cookie config to yt-dlp CLI."""
    from dropcrate.services.download import _sync_download

    fake_file = tmp_path / "test.m4a"
    fake_file.write_bytes(b"\x00" * 100)

    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = ""
    mock_result.stderr = ""

    with patch("dropcrate.services.download.config") as mock_config:
        mock_config.get_cookies_file.return_value = "/tmp/cookies.txt"
        mock_config.COOKIES_FROM_BROWSER = ""
        mock_config.COOKIES_FILE = ""

        with patch("dropcrate.services.download.subprocess.run", return_value=mock_result) as mock_run:
            result = _sync_download("https://www.youtube.com/watch?v=test", tmp_path)
            # Verify cookies flag was passed to yt-dlp
            call_args = mock_run.call_args[0][0]
            assert "--cookies" in call_args
            assert "/tmp/cookies.txt" in call_args

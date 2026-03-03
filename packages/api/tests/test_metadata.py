"""Tests for the yt-dlp metadata fetch service (subprocess-based)."""

import json
import pytest
from unittest.mock import patch, MagicMock


@pytest.mark.asyncio
async def test_fetch_video_info_returns_dict():
    """Test that fetch_video_info parses JSON output from yt-dlp subprocess."""
    from dropcrate.services.metadata import fetch_video_info

    fake_info = {
        "id": "abc123",
        "title": "Artist - Great Track (Extended Mix)",
        "uploader": "Artist",
        "duration": 420,
        "categories": ["Music"],
        "tags": ["house", "music"],
        "webpage_url": "https://www.youtube.com/watch?v=abc123",
        "description": "New release from Artist",
        "thumbnails": [{"url": "https://img.jpg", "width": 1280, "height": 720}],
    }

    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = json.dumps(fake_info)
    mock_result.stderr = ""

    with patch("dropcrate.services.metadata.subprocess.run", return_value=mock_result):
        result = await fetch_video_info("https://www.youtube.com/watch?v=abc123")

    assert result["id"] == "abc123"
    assert result["title"] == "Artist - Great Track (Extended Mix)"
    assert result["uploader"] == "Artist"
    assert result["duration"] == 420
    assert result["categories"] == ["Music"]
    assert result["tags"] == ["house", "music"]


@pytest.mark.asyncio
async def test_fetch_video_info_no_result_raises():
    """Test that fetch_video_info raises when yt-dlp returns non-zero."""
    from dropcrate.services.metadata import fetch_video_info

    fail_result = MagicMock()
    fail_result.returncode = 1
    fail_result.stdout = ""
    fail_result.stderr = "ERROR: unable to extract video data"

    # Both attempts fail (first and verbose retry)
    with patch("dropcrate.services.metadata.subprocess.run", return_value=fail_result):
        with pytest.raises(RuntimeError, match="failed"):
            await fetch_video_info("https://www.youtube.com/watch?v=bad")


@pytest.mark.asyncio
async def test_fetch_video_info_has_timeout():
    """Test that fetch_video_info has a timeout."""
    import inspect
    from dropcrate.services.metadata import fetch_video_info

    source = inspect.getsource(fetch_video_info)
    assert "wait_for" in source or "timeout" in source


@pytest.mark.asyncio
async def test_fetch_video_info_parses_json():
    """Test that fetch_video_info correctly parses JSON from stdout."""
    from dropcrate.services.metadata import _sync_fetch_info

    fake_info = {"id": "test123", "title": "Test Video"}
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = json.dumps(fake_info)
    mock_result.stderr = ""

    with patch("dropcrate.services.metadata.subprocess.run", return_value=mock_result):
        result = _sync_fetch_info("https://www.youtube.com/watch?v=test")

    assert result["id"] == "test123"
    assert result["title"] == "Test Video"


@pytest.mark.asyncio
async def test_fetch_video_info_retries_on_failure():
    """Test that fetch_video_info retries with verbose on first failure."""
    from dropcrate.services.metadata import _sync_fetch_info

    fake_info = {"id": "retry", "title": "Retry Success"}

    fail_result = MagicMock()
    fail_result.returncode = 1
    fail_result.stdout = ""
    fail_result.stderr = "first attempt failed"

    success_result = MagicMock()
    success_result.returncode = 0
    success_result.stdout = json.dumps(fake_info)
    success_result.stderr = ""

    with patch(
        "dropcrate.services.metadata.subprocess.run",
        side_effect=[fail_result, success_result],
    ):
        result = _sync_fetch_info("https://www.youtube.com/watch?v=retry")

    assert result["id"] == "retry"


def test_sync_fetch_info_timeout_raises():
    """Test that subprocess timeout is handled."""
    import subprocess as sp
    from dropcrate.services.metadata import _sync_fetch_info

    with patch(
        "dropcrate.services.metadata.subprocess.run",
        side_effect=sp.TimeoutExpired(cmd="yt-dlp", timeout=90),
    ):
        with pytest.raises(RuntimeError, match="timed out"):
            _sync_fetch_info("https://www.youtube.com/watch?v=slow")


def test_sync_fetch_info_invalid_json_raises():
    """Test that invalid JSON output raises."""
    from dropcrate.services.metadata import _sync_fetch_info

    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = "not valid json"
    mock_result.stderr = ""

    # First call returns invalid JSON, retry also returns invalid JSON
    with patch("dropcrate.services.metadata.subprocess.run", return_value=mock_result):
        with pytest.raises((RuntimeError, Exception)):
            _sync_fetch_info("https://www.youtube.com/watch?v=json")

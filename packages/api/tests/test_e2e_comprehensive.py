"""
Comprehensive E2E tests — real data, real ffmpeg, real database, real services.

These tests exercise the COMPLETE DropCrate pipeline using actual audio data,
real ffmpeg processing, real database operations, and real HTTP endpoints.
No mocking of core logic — only external services (YouTube, OpenAI, AcoustID)
are simulated with realistic data.

Run:
    cd packages/api
    python -m pytest tests/test_e2e_comprehensive.py -v -s
"""

import asyncio
import json
import os
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch, AsyncMock, MagicMock
from xml.etree.ElementTree import parse as parse_xml

import numpy as np
import pytest

# ─── Helper: generate a real WAV file with audio content ─────────────────────


def make_test_wav(path: Path, duration_seconds: float = 5.0, sample_rate: int = 44100) -> Path:
    """Generate a real WAV file with a 440 Hz sine wave."""
    n_samples = int(sample_rate * duration_seconds)
    t = np.linspace(0, duration_seconds, n_samples, endpoint=False)
    # 440 Hz sine wave at half volume
    samples = (np.sin(2 * np.pi * 440 * t) * 16383).astype(np.int16)

    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(samples.tobytes())

    return path


def make_test_wav_stereo(
    path: Path, duration_seconds: float = 10.0, sample_rate: int = 44100
) -> Path:
    """Generate a stereo WAV with varying energy (simulates a DJ track)."""
    n_samples = int(sample_rate * duration_seconds)
    t = np.linspace(0, duration_seconds, n_samples, endpoint=False)

    # Left: 440 Hz with amplitude envelope (builds energy)
    envelope = np.linspace(0.1, 1.0, n_samples)
    left = (np.sin(2 * np.pi * 440 * t) * envelope * 16383).astype(np.int16)

    # Right: 550 Hz with reverse envelope
    right = (np.sin(2 * np.pi * 550 * t) * envelope[::-1] * 16383).astype(np.int16)

    interleaved = np.empty(n_samples * 2, dtype=np.int16)
    interleaved[0::2] = left
    interleaved[1::2] = right

    with wave.open(str(path), "w") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(interleaved.tobytes())

    return path


# ─── Realistic test data ─────────────────────────────────────────────────────

REAL_VIDEO_INFO = {
    "id": "dQw4w9WgXcQ",
    "title": "Black Coffee - Drive feat. David Guetta & Delilah Montagu (Extended Mix)",
    "uploader": "Black Coffee",
    "channel": "Black Coffee",
    "description": (
        "Black Coffee - Drive feat. David Guetta & Delilah Montagu (Extended Mix)\n"
        "Released on: 2024-03-15\nLabel: Soulistic Music\n"
        "Genre: Afro House\n#BlackCoffee #DavidGuetta #AfroHouse"
    ),
    "duration": 420,
    "categories": ["Music"],
    "tags": [
        "black coffee",
        "david guetta",
        "afro house",
        "drive",
        "extended mix",
        "soulistic music",
    ],
    "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "thumbnails": [
        {"url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/default.jpg", "width": 120, "height": 90},
        {
            "url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
            "width": 1280,
            "height": 720,
        },
        {"url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg", "width": 480, "height": 360},
    ],
    "upload_date": "20240315",
}

REAL_VIDEO_INFO_SET = {
    "id": "set123abc",
    "title": "ARTBAT Live at Tomorrowland 2024 Main Stage Full DJ Set",
    "uploader": "Tomorrowland",
    "channel": "Tomorrowland",
    "description": "ARTBAT closing set at Tomorrowland 2024.",
    "duration": 5400,
    "categories": ["Music"],
    "tags": ["dj set", "tomorrowland", "artbat", "melodic techno", "live"],
    "webpage_url": "https://www.youtube.com/watch?v=set123abc",
    "thumbnails": [{"url": "https://img/thumb.jpg", "width": 1280, "height": 720}],
}

REAL_VIDEO_INFO_TUTORIAL = {
    "id": "tut456def",
    "title": "How To Beatmatch — DJing Tutorial For Beginners",
    "uploader": "DJ Courses Online",
    "channel": "DJ Courses Online",
    "description": "Learn beatmatching basics for Rekordbox and CDJs.",
    "duration": 720,
    "categories": ["Education"],
    "tags": ["tutorial", "dj", "beatmatching", "cdj", "rekordbox"],
    "webpage_url": "https://www.youtube.com/watch?v=tut456def",
    "thumbnails": [],
}


# ═══════════════════════════════════════════════════════════════════════════════
# E2E: REAL FFMPEG AUDIO PROCESSING
# ═══════════════════════════════════════════════════════════════════════════════


class TestRealTranscode:
    """Test real ffmpeg transcoding with actual audio data."""

    @pytest.mark.asyncio
    async def test_transcode_wav_to_aiff(self, tmp_path):
        from dropcrate.services.transcode import transcode

        src = make_test_wav(tmp_path / "input.wav")
        out = tmp_path / "output.aiff"
        result = await transcode(src, out, "aiff")

        assert result.exists()
        assert result.stat().st_size > 0
        assert result.suffix == ".aiff"
        # Verify it's real AIFF via ffprobe
        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", str(result)],
            capture_output=True,
            text=True,
        )
        streams = json.loads(probe.stdout).get("streams", [])
        assert len(streams) >= 1
        assert streams[0]["codec_name"] == "pcm_s16be"
        assert streams[0]["sample_rate"] == "44100"

    @pytest.mark.asyncio
    async def test_transcode_wav_to_mp3(self, tmp_path):
        from dropcrate.services.transcode import transcode

        src = make_test_wav(tmp_path / "input.wav")
        out = tmp_path / "output.mp3"
        result = await transcode(src, out, "mp3")

        assert result.exists()
        assert result.stat().st_size > 0
        assert result.suffix == ".mp3"

    @pytest.mark.asyncio
    async def test_transcode_wav_to_flac(self, tmp_path):
        from dropcrate.services.transcode import transcode

        src = make_test_wav(tmp_path / "input.wav")
        out = tmp_path / "output.flac"
        result = await transcode(src, out, "flac")

        assert result.exists()
        assert result.stat().st_size > 0
        assert result.suffix == ".flac"

    @pytest.mark.asyncio
    async def test_transcode_wav_to_wav(self, tmp_path):
        from dropcrate.services.transcode import transcode

        src = make_test_wav(tmp_path / "input.wav")
        out = tmp_path / "output_44100.wav"
        result = await transcode(src, out, "wav")

        assert result.exists()
        assert result.stat().st_size > 0

    @pytest.mark.asyncio
    async def test_transcode_preserves_sample_rate(self, tmp_path):
        """Output should always be 44100 Hz regardless of input."""
        from dropcrate.services.transcode import transcode

        # Create 22050 Hz input
        src = make_test_wav(tmp_path / "input_22k.wav", sample_rate=22050)
        out = tmp_path / "output.aiff"
        await transcode(src, out, "aiff")

        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", str(out)],
            capture_output=True,
            text=True,
        )
        streams = json.loads(probe.stdout)["streams"]
        assert streams[0]["sample_rate"] == "44100"

    @pytest.mark.asyncio
    async def test_transcode_strips_video(self, tmp_path):
        """ffmpeg -vn flag should strip any video streams."""
        from dropcrate.services.transcode import transcode

        src = make_test_wav(tmp_path / "input.wav")
        out = tmp_path / "out.aiff"
        await transcode(src, out, "aiff")

        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", str(out)],
            capture_output=True,
            text=True,
        )
        streams = json.loads(probe.stdout)["streams"]
        # Only audio streams
        for s in streams:
            assert s["codec_type"] == "audio"


class TestRealNormalize:
    """Test real EBU R128 normalization with actual audio data and ffmpeg."""

    @pytest.mark.asyncio
    async def test_normalize_creates_output(self, tmp_path):
        from dropcrate.services.normalize import loudnorm_two_pass

        src = make_test_wav(tmp_path / "input.wav", duration_seconds=3.0)
        out = tmp_path / "normalized.aiff"
        result = await loudnorm_two_pass(src, out, "aiff")

        assert result.exists()
        assert result.stat().st_size > 0

    @pytest.mark.asyncio
    async def test_normalize_output_is_valid_audio(self, tmp_path):
        from dropcrate.services.normalize import loudnorm_two_pass

        src = make_test_wav(tmp_path / "input.wav", duration_seconds=3.0)
        out = tmp_path / "normalized.aiff"
        await loudnorm_two_pass(src, out, "aiff")

        # Verify the output is playable audio
        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(out)],
            capture_output=True,
            text=True,
        )
        assert probe.returncode == 0
        fmt = json.loads(probe.stdout)["format"]
        assert float(fmt["duration"]) > 2.0

    @pytest.mark.asyncio
    async def test_normalize_custom_targets(self, tmp_path):
        from dropcrate.services.normalize import loudnorm_two_pass

        src = make_test_wav(tmp_path / "input.wav", duration_seconds=3.0)
        out = tmp_path / "custom.aiff"
        result = await loudnorm_two_pass(
            src, out, "aiff", target_i=-16.0, target_tp=-2.0, target_lra=9.0
        )
        assert result.exists()

    @pytest.mark.asyncio
    async def test_normalize_all_formats(self, tmp_path):
        from dropcrate.services.normalize import loudnorm_two_pass

        src = make_test_wav(tmp_path / "input.wav", duration_seconds=3.0)
        for fmt, ext in [("aiff", ".aiff"), ("wav", ".wav"), ("flac", ".flac"), ("mp3", ".mp3")]:
            out = tmp_path / f"normalized{ext}"
            result = await loudnorm_two_pass(src, out, fmt)
            assert result.exists(), f"Failed to normalize to {fmt}"
            assert result.stat().st_size > 0, f"{fmt} output is empty"


class TestRealTagger:
    """Test real ID3 tagging with ffmpeg on actual audio files."""

    @pytest.mark.asyncio
    async def test_tag_aiff(self, tmp_path):
        from dropcrate.services.transcode import transcode
        from dropcrate.services.tagger import apply_tags_and_artwork, _build_tags

        src = make_test_wav(tmp_path / "input.wav")
        tagged = tmp_path / "tagged.aiff"
        await transcode(src, tagged, "aiff")

        tags = _build_tags(
            artist="Black Coffee",
            title="Drive (Extended Mix)",
            genre="Afro House",
            energy="3/5",
            time_slot="Peak",
            vibe="Tribal, Organic",
            source_url="https://youtube.com/watch?v=abc",
            source_id="abc",
            album="Drive EP",
            year="2024",
            label="Soulistic Music",
        )

        await apply_tags_and_artwork(tagged, ".aiff", tags)

        # Read tags back with ffprobe
        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(tagged)],
            capture_output=True,
            text=True,
        )
        file_tags = json.loads(probe.stdout).get("format", {}).get("tags", {})
        lower_tags = {k.lower(): v for k, v in file_tags.items()}

        assert lower_tags.get("artist") == "Black Coffee"
        assert lower_tags.get("title") == "Drive (Extended Mix)"
        assert lower_tags.get("genre") == "Afro House"
        assert lower_tags.get("album") == "Drive EP"
        assert lower_tags.get("date") == "2024"
        assert lower_tags.get("publisher") == "Soulistic Music"
        assert "ENERGY: 3/5" in lower_tags.get("comment", "")
        assert "TIME: Peak" in lower_tags.get("comment", "")
        assert "VIBE: Tribal, Organic" in lower_tags.get("comment", "")
        assert lower_tags.get("grouping") == "Peak"

    @pytest.mark.asyncio
    async def test_tag_mp3(self, tmp_path):
        from dropcrate.services.transcode import transcode
        from dropcrate.services.tagger import apply_tags_and_artwork, _build_tags

        src = make_test_wav(tmp_path / "input.wav")
        tagged = tmp_path / "tagged.mp3"
        await transcode(src, tagged, "mp3")

        tags = _build_tags(artist="ARTBAT", title="Flame", genre="Melodic Techno")
        await apply_tags_and_artwork(tagged, ".mp3", tags)

        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(tagged)],
            capture_output=True,
            text=True,
        )
        file_tags = json.loads(probe.stdout).get("format", {}).get("tags", {})
        lower_tags = {k.lower(): v for k, v in file_tags.items()}
        assert lower_tags.get("artist") == "ARTBAT"
        assert lower_tags.get("title") == "Flame"

    @pytest.mark.asyncio
    async def test_tag_flac(self, tmp_path):
        from dropcrate.services.transcode import transcode
        from dropcrate.services.tagger import apply_tags_and_artwork, _build_tags

        src = make_test_wav(tmp_path / "input.wav")
        tagged = tmp_path / "tagged.flac"
        await transcode(src, tagged, "flac")

        tags = _build_tags(artist="Amelie Lens", title="Hypnosis", genre="Techno")
        await apply_tags_and_artwork(tagged, ".flac", tags)

        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(tagged)],
            capture_output=True,
            text=True,
        )
        file_tags = json.loads(probe.stdout).get("format", {}).get("tags", {})
        lower_tags = {k.lower(): v for k, v in file_tags.items()}
        assert lower_tags.get("artist") == "Amelie Lens"

    @pytest.mark.asyncio
    async def test_tag_with_artwork(self, tmp_path):
        """Test tagging with embedded artwork (JPEG)."""
        from dropcrate.services.transcode import transcode
        from dropcrate.services.tagger import apply_tags_and_artwork, _build_tags

        src = make_test_wav(tmp_path / "input.wav")
        tagged = tmp_path / "tagged_art.aiff"
        await transcode(src, tagged, "aiff")

        # Create a minimal valid JPEG (1x1 pixel)
        artwork = tmp_path / "cover.jpg"
        _create_minimal_jpeg(artwork)

        tags = _build_tags(artist="Test", title="Art", genre="House")
        await apply_tags_and_artwork(tagged, ".aiff", tags, artwork_path=artwork)

        assert tagged.exists()
        assert tagged.stat().st_size > 0

    @pytest.mark.asyncio
    async def test_tag_with_bpm_and_key(self, tmp_path):
        from dropcrate.services.transcode import transcode
        from dropcrate.services.tagger import apply_tags_and_artwork, _build_tags

        src = make_test_wav(tmp_path / "input.wav")
        tagged = tmp_path / "tagged_bpm_key.aiff"
        await transcode(src, tagged, "aiff")

        tags = _build_tags(
            artist="Boris Brejcha",
            title="Gravity",
            genre="Melodic Techno",
            bpm=128,
            key="8B",
        )
        await apply_tags_and_artwork(tagged, ".aiff", tags)

        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(tagged)],
            capture_output=True,
            text=True,
        )
        file_tags = json.loads(probe.stdout).get("format", {}).get("tags", {})
        lower_tags = {k.lower(): v for k, v in file_tags.items()}
        assert lower_tags.get("bpm") == "128"
        assert lower_tags.get("initialkey") == "8B"


def _create_minimal_jpeg(path: Path):
    """Create a minimal 1x1 JPEG file for testing artwork embedding."""
    # Use ffmpeg to create a tiny image
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=64x64:d=1",
            "-frames:v",
            "1",
            str(path),
        ],
        capture_output=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# E2E: REKORDBOX XML GENERATION
# ═══════════════════════════════════════════════════════════════════════════════


class TestRekordboxXml:
    """Test Rekordbox XML generation with real track data."""

    def test_generate_xml_single_track(self, tmp_path):
        from dropcrate.services.rekordbox_xml import generate_rekordbox_xml

        audio = make_test_wav(tmp_path / "track.wav")
        tracks = [
            {
                "id": "track-1",
                "file_path": str(audio),
                "artist": "Black Coffee",
                "title": "Drive (Extended Mix)",
                "genre": "Afro House",
                "audio_format": "wav",
                "energy": "3/5",
                "time_slot": "Peak",
                "vibe": "Tribal",
                "duration_seconds": 420,
                "downloaded_at": "2024-03-15T12:00:00Z",
                "source_url": "https://youtube.com/watch?v=abc",
                "source_id": "abc",
                "album": "Drive EP",
                "year": "2024",
                "label": "Soulistic Music",
            }
        ]

        xml_path = tmp_path / "rekordbox.xml"
        result = generate_rekordbox_xml(tracks, xml_path)

        assert result.exists()
        content = result.read_text("utf-8")
        # Must use double-quoted XML declaration
        assert '<?xml version="1.0" encoding="UTF-8"?>' in content

        tree = parse_xml(str(result))
        root = tree.getroot()
        assert root.tag == "DJ_PLAYLISTS"
        assert root.get("Version") == "1.0.0"

        # COLLECTION
        collection = root.find("COLLECTION")
        assert collection is not None
        assert collection.get("Entries") == "1"

        track = collection.find("TRACK")
        assert track is not None
        assert track.get("Name") == "Drive (Extended Mix)"
        assert track.get("Artist") == "Black Coffee"
        assert track.get("Genre") == "Afro House"
        assert track.get("Rating") == "153"  # 3/5 energy
        assert track.get("TotalTime") == "420"
        assert track.get("Grouping") == "Peak"
        assert track.get("Album") == "Drive EP"
        assert track.get("Year") == "2024"
        assert track.get("Label") == "Soulistic Music"
        assert "file://localhost/" in track.get("Location")
        assert "ENERGY: 3/5" in track.get("Comments")
        assert "TIME: Peak" in track.get("Comments")
        assert "VIBE: Tribal" in track.get("Comments")

    def test_generate_xml_auto_playlists(self, tmp_path):
        from dropcrate.services.rekordbox_xml import generate_rekordbox_xml

        tracks = [
            {
                "id": "t1",
                "file_path": "/music/a.aiff",
                "artist": "A",
                "title": "Track A",
                "genre": "Afro House",
                "audio_format": "aiff",
                "energy": "3/5",
                "time_slot": "Peak",
            },
            {
                "id": "t2",
                "file_path": "/music/b.aiff",
                "artist": "B",
                "title": "Track B",
                "genre": "Tech House",
                "audio_format": "aiff",
                "energy": "4/5",
                "time_slot": "Warmup",
            },
            {
                "id": "t3",
                "file_path": "/music/c.aiff",
                "artist": "C",
                "title": "Track C",
                "genre": "Afro House",
                "audio_format": "aiff",
                "energy": "3/5",
                "time_slot": "Peak",
            },
        ]

        xml_path = tmp_path / "playlists.xml"
        generate_rekordbox_xml(tracks, xml_path)
        tree = parse_xml(str(xml_path))

        # Find DropCrate folder
        playlists = tree.getroot().find("PLAYLISTS")
        root_node = playlists.find("NODE")
        dc_folder = root_node.find("NODE")
        assert dc_folder.get("Name") == "DropCrate"

        # Genre playlists
        genre_folder = None
        for node in dc_folder:
            if node.get("Name") == "By Genre":
                genre_folder = node
                break
        assert genre_folder is not None
        genre_names = [n.get("Name") for n in genre_folder]
        assert "Afro House" in genre_names
        assert "Tech House" in genre_names

        # Afro House should have 2 tracks
        afro_playlist = [n for n in genre_folder if n.get("Name") == "Afro House"][0]
        assert afro_playlist.get("Entries") == "2"

    def test_generate_xml_file_uri_encoding(self, tmp_path):
        from dropcrate.services.rekordbox_xml import _file_uri

        # Spaces become %20
        uri = _file_uri("/Users/kareem/Music/Dua Lipa - Levitating.aiff")
        assert uri == "file://localhost/Users/kareem/Music/Dua%20Lipa%20-%20Levitating.aiff"

        # Forward slashes NOT encoded
        assert "//localhost/" in uri
        assert "%2F" not in uri

    def test_generate_xml_energy_rating_mapping(self, tmp_path):
        from dropcrate.services.rekordbox_xml import ENERGY_RATING

        assert ENERGY_RATING["1/5"] == "51"
        assert ENERGY_RATING["2/5"] == "102"
        assert ENERGY_RATING["3/5"] == "153"
        assert ENERGY_RATING["4/5"] == "204"
        assert ENERGY_RATING["5/5"] == "255"

    def test_generate_xml_with_hot_cues(self, tmp_path):
        from dropcrate.services.rekordbox_xml import generate_rekordbox_xml

        hot_cues = json.dumps([
            {"name": "Intro", "time": 0.5, "color": "white"},
            {"name": "Drop 1", "time": 30.0, "color": "red"},
        ])
        tracks = [
            {
                "id": "hc-1",
                "file_path": "/music/track.aiff",
                "artist": "A",
                "title": "B",
                "genre": "House",
                "audio_format": "aiff",
                "hot_cues": hot_cues,
                "bpm": 125,
            }
        ]

        xml_path = tmp_path / "cues.xml"
        generate_rekordbox_xml(tracks, xml_path)
        tree = parse_xml(str(xml_path))

        track_el = tree.getroot().find("COLLECTION").find("TRACK")
        marks = track_el.findall("MARK")
        assert len(marks) == 2
        assert marks[0].get("Name") == "Intro"
        assert marks[1].get("Name") == "Drop 1"

    def test_generate_xml_with_bpm_and_key(self, tmp_path):
        from dropcrate.services.rekordbox_xml import generate_rekordbox_xml

        tracks = [
            {
                "id": "bk-1",
                "file_path": "/music/track.aiff",
                "artist": "A",
                "title": "B",
                "genre": "House",
                "audio_format": "aiff",
                "bpm": 128,
                "key": "8B",
            }
        ]

        xml_path = tmp_path / "bpm_key.xml"
        generate_rekordbox_xml(tracks, xml_path)
        tree = parse_xml(str(xml_path))

        track_el = tree.getroot().find("COLLECTION").find("TRACK")
        assert track_el.get("AverageBpm") == "128"
        assert track_el.get("Tonality") == "8B"


# ═══════════════════════════════════════════════════════════════════════════════
# E2E: HARMONIC ANALYSIS (BPM, Key, Hot Cues) WITH REAL AUDIO
# ═══════════════════════════════════════════════════════════════════════════════


def make_beat_wav(path: Path, bpm: int = 128, duration_seconds: float = 15.0) -> Path:
    """Generate a WAV with rhythmic beats (kick-like pulses) for BPM detection."""
    sr = 22050
    n_samples = int(sr * duration_seconds)
    t = np.linspace(0, duration_seconds, n_samples, endpoint=False)

    # Create kick drum pulses at the given BPM
    beat_interval = 60.0 / bpm
    signal = np.zeros(n_samples, dtype=np.float64)

    for beat_time in np.arange(0, duration_seconds, beat_interval):
        beat_start = int(beat_time * sr)
        # Short sine burst at 80Hz (kick-like), decaying quickly
        kick_len = min(int(0.05 * sr), n_samples - beat_start)
        kick_t = np.arange(kick_len) / sr
        kick = np.sin(2 * np.pi * 80 * kick_t) * np.exp(-kick_t * 40)
        signal[beat_start : beat_start + kick_len] += kick

    # Add a harmonic layer for key detection (C major chord: C4, E4, G4)
    signal += 0.15 * np.sin(2 * np.pi * 261.63 * t)  # C4
    signal += 0.10 * np.sin(2 * np.pi * 329.63 * t)  # E4
    signal += 0.10 * np.sin(2 * np.pi * 392.00 * t)  # G4

    # Normalize
    signal = signal / np.max(np.abs(signal)) * 0.9
    samples = (signal * 32767).astype(np.int16)

    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())
    return path


class TestRealHarmonicAnalysis:
    """Test BPM/key detection with real audio data using librosa."""

    def test_analyze_returns_bpm_key_cues(self, tmp_path):
        from dropcrate.services.harmonic import analyze_audio

        src = make_beat_wav(tmp_path / "track.wav", bpm=128, duration_seconds=15.0)
        bpm, key, hot_cues = analyze_audio(str(src))

        assert isinstance(bpm, int)
        assert bpm > 0, "BPM should be positive"
        # librosa might detect half-time or double-time, but should be in range
        assert 60 <= bpm <= 260, f"BPM {bpm} out of reasonable range"
        assert isinstance(key, str)
        assert len(key) >= 2, "Key should be like '8B' or '5A'"
        assert key[-1] in ("A", "B"), f"Key should end with A or B, got: {key}"
        assert isinstance(hot_cues, list)

    def test_analyze_returns_valid_camelot_key(self, tmp_path):
        from dropcrate.services.harmonic import analyze_audio, CAMELOT_MAJOR, CAMELOT_MINOR

        src = make_beat_wav(tmp_path / "key_test.wav", bpm=125, duration_seconds=10.0)
        _, key, _ = analyze_audio(str(src))

        all_keys = set(CAMELOT_MAJOR + CAMELOT_MINOR)
        # If key is detected, it should be valid Camelot
        if key:
            assert key in all_keys, f"Invalid Camelot key: {key}"

    def test_hot_cues_have_correct_structure(self, tmp_path):
        from dropcrate.services.harmonic import analyze_audio

        src = make_beat_wav(tmp_path / "cue_test.wav", bpm=130, duration_seconds=20.0)
        _, _, hot_cues = analyze_audio(str(src))

        for cue in hot_cues:
            assert "name" in cue
            assert "time" in cue
            assert "color" in cue
            assert isinstance(cue["time"], float)
            assert cue["time"] >= 0
            assert cue["color"] in ("white", "red")

    def test_first_cue_is_intro(self, tmp_path):
        from dropcrate.services.harmonic import analyze_audio

        src = make_beat_wav(tmp_path / "intro_test.wav", bpm=126, duration_seconds=15.0)
        _, _, hot_cues = analyze_audio(str(src))

        if hot_cues:
            assert hot_cues[0]["name"] == "Intro"
            assert hot_cues[0]["color"] == "white"


# ═══════════════════════════════════════════════════════════════════════════════
# E2E: TITLE PARSER + NAMING + CLASSIFY (REAL DATA PATTERNS)
# ═══════════════════════════════════════════════════════════════════════════════


class TestRealTitleParserChain:
    """E2E tests chaining title parsing → naming → classification with real DJ data."""

    REAL_TITLES = [
        ("Black Coffee - Drive feat. David Guetta (Extended Mix)", "Black Coffee", "Drive"),
        ("ARTBAT - Flame (Extended Mix)", "Artbat", "Flame"),
        ("Amelie Lens - Hypnosis", "Amelie Lens", "Hypnosis"),
        ("Boris Brejcha - Gravity (Original Mix)", "Boris Brejcha", "Gravity"),
        ("CamelPhat & Elderbrook - Cola (Extended Mix)", "Camelphat & Elderbrook", "Cola"),
        ("Solomun - Customer Is King", "Solomun", "Customer Is King"),
    ]

    @pytest.mark.parametrize("raw_title,expected_artist,expected_title_part", REAL_TITLES)
    def test_parse_real_dj_titles(self, raw_title, expected_artist, expected_title_part):
        from dropcrate.services.title_parser import normalize_from_youtube_title

        result = normalize_from_youtube_title(raw_title)
        assert result.artist == expected_artist
        assert expected_title_part in result.title

    @pytest.mark.parametrize("raw_title,expected_artist,_", REAL_TITLES)
    def test_generate_rekordbox_safe_filenames(self, raw_title, expected_artist, _):
        from dropcrate.services.title_parser import normalize_from_youtube_title
        from dropcrate.services.naming import make_rekordbox_filename

        parsed = normalize_from_youtube_title(raw_title)
        filename = make_rekordbox_filename(parsed.artist, parsed.title, ".aiff")

        assert filename.endswith(".aiff")
        assert len(filename) > 5
        for ch in ['/', '\\', ':', '*', '?', '"', '<', '>', '|']:
            assert ch not in filename, f"Bad char '{ch}' in: {filename}"

    def test_classify_real_dj_track(self):
        from dropcrate.services.classify_heuristic import heuristic_classify

        result = heuristic_classify("item-1", REAL_VIDEO_INFO)
        assert result.kind == "track"
        assert result.genre == "Afro House"
        assert result.confidence > 0.5

    def test_classify_real_dj_set(self):
        from dropcrate.services.classify_heuristic import heuristic_classify

        result = heuristic_classify("item-2", REAL_VIDEO_INFO_SET)
        assert result.kind == "set"

    def test_classify_real_tutorial(self):
        from dropcrate.services.classify_heuristic import heuristic_classify

        result = heuristic_classify("item-3", REAL_VIDEO_INFO_TUTORIAL)
        assert result.kind == "video"
        assert result.genre is None

    def test_full_title_classify_tag_chain(self):
        """Full chain: parse title → classify → build tags → verify."""
        from dropcrate.services.title_parser import normalize_from_youtube_title
        from dropcrate.services.classify_heuristic import heuristic_classify
        from dropcrate.services.tagger import _build_tags
        from dropcrate.services.naming import make_rekordbox_filename

        # Parse
        parsed = normalize_from_youtube_title(
            REAL_VIDEO_INFO["title"], REAL_VIDEO_INFO.get("uploader")
        )
        assert parsed.artist == "Black Coffee"

        # Classify
        classification = heuristic_classify("e2e-1", REAL_VIDEO_INFO)
        assert classification.kind == "track"

        # Build tags
        tags = _build_tags(
            artist=parsed.artist,
            title=parsed.title,
            genre=classification.genre or "Other",
            energy=classification.energy or "",
            time_slot=classification.time or "",
            vibe=classification.vibe or "",
            source_url=REAL_VIDEO_INFO["webpage_url"],
            source_id=REAL_VIDEO_INFO["id"],
        )
        assert tags["artist"] == "Black Coffee"
        assert tags["genre"] == "Afro House"
        assert "SOURCE: YouTube" in tags["comment"]

        # Generate filename
        filename = make_rekordbox_filename(parsed.artist, parsed.title, ".aiff")
        assert "Black Coffee" in filename
        assert filename.endswith(".aiff")


# ═══════════════════════════════════════════════════════════════════════════════
# E2E: FULL PIPELINE (metadata → classify → download → normalize → tag → xml)
# ═══════════════════════════════════════════════════════════════════════════════


class TestFullPipelineE2E:
    """Full pipeline E2E with real ffmpeg — only mock YouTube/AcoustID APIs."""

    @pytest.mark.asyncio
    async def test_complete_dj_safe_pipeline(self, tmp_path):
        """
        Complete DJ-safe pipeline: metadata → classify → download → fingerprint
        → normalize → tag → finalize → Rekordbox XML.
        """
        from dropcrate.services.title_parser import normalize_from_youtube_title
        from dropcrate.services.classify_heuristic import heuristic_classify
        from dropcrate.services.transcode import transcode
        from dropcrate.services.normalize import loudnorm_two_pass
        from dropcrate.services.tagger import apply_tags_and_artwork, _build_tags
        from dropcrate.services.naming import make_rekordbox_filename
        from dropcrate.services.rekordbox_xml import generate_rekordbox_xml

        # Stage 1: Metadata (use real data structure)
        info = REAL_VIDEO_INFO

        # Stage 2: Parse title
        parsed = normalize_from_youtube_title(info["title"], info.get("uploader"))
        assert parsed.artist == "Black Coffee"

        # Stage 3: Classify
        classification = heuristic_classify("pipe-1", info)
        assert classification.genre == "Afro House"

        # Stage 4: "Download" — use real WAV as stand-in
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        audio_path = make_test_wav(work_dir / "downloaded.wav", duration_seconds=5.0)

        # Stage 5: Normalize (real ffmpeg EBU R128)
        normalized = tmp_path / "normalized.aiff"
        await loudnorm_two_pass(
            audio_path, normalized, "aiff", target_i=-14.0, target_tp=-1.0, target_lra=11.0
        )
        assert normalized.exists()

        # Stage 6: Tag (real ffmpeg tagging)
        tags = _build_tags(
            artist=parsed.artist,
            title=parsed.title,
            genre=classification.genre or "Other",
            energy=classification.energy or "",
            time_slot=classification.time or "",
            vibe=classification.vibe or "",
            source_url=info["webpage_url"],
            source_id=info["id"],
            album="Drive EP",
            year="2024",
            label="Soulistic Music",
        )
        await apply_tags_and_artwork(normalized, ".aiff", tags)

        # Stage 7: Finalize — generate filename and move
        final_name = make_rekordbox_filename(parsed.artist, parsed.title, ".aiff")
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        final_path = inbox / final_name
        shutil.move(str(normalized), str(final_path))
        assert final_path.exists()
        assert final_path.stat().st_size > 1000

        # Verify embedded tags
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                str(final_path),
            ],
            capture_output=True,
            text=True,
        )
        file_tags = json.loads(probe.stdout).get("format", {}).get("tags", {})
        lower_tags = {k.lower(): v for k, v in file_tags.items()}
        assert lower_tags.get("artist") == "Black Coffee"
        assert lower_tags.get("genre") == "Afro House"

        # Stage 8: Generate Rekordbox XML
        xml_path = tmp_path / "inbox" / "dropcrate_import.xml"
        generate_rekordbox_xml(
            [
                {
                    "id": "pipe-1",
                    "file_path": str(final_path),
                    "artist": parsed.artist,
                    "title": parsed.title,
                    "genre": classification.genre or "Other",
                    "energy": classification.energy or "",
                    "time_slot": classification.time or "",
                    "vibe": classification.vibe or "",
                    "audio_format": "aiff",
                    "duration_seconds": 420,
                    "downloaded_at": "2024-03-15T12:00:00Z",
                    "source_url": info["webpage_url"],
                    "source_id": info["id"],
                }
            ],
            xml_path,
        )
        assert xml_path.exists()
        tree = parse_xml(str(xml_path))
        track_el = tree.getroot().find("COLLECTION").find("TRACK")
        assert track_el.get("Name") is not None
        assert "file://localhost/" in track_el.get("Location")

    @pytest.mark.asyncio
    async def test_fast_mode_pipeline(self, tmp_path):
        """Fast mode: transcode instead of normalize."""
        from dropcrate.services.transcode import transcode
        from dropcrate.services.tagger import apply_tags_and_artwork, _build_tags
        from dropcrate.services.naming import make_rekordbox_filename

        audio = make_test_wav(tmp_path / "fast.wav")
        output = tmp_path / "fast_output.mp3"
        await transcode(audio, output, "mp3")

        tags = _build_tags(artist="Fast Artist", title="Fast Track", genre="Tech House")
        await apply_tags_and_artwork(output, ".mp3", tags)

        final_name = make_rekordbox_filename("Fast Artist", "Fast Track", ".mp3")
        inbox = tmp_path / "inbox"
        inbox.mkdir()
        final = inbox / final_name
        shutil.move(str(output), str(final))

        assert final.exists()
        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(final)],
            capture_output=True,
            text=True,
        )
        file_tags = json.loads(probe.stdout).get("format", {}).get("tags", {})
        lower_tags = {k.lower(): v for k, v in file_tags.items()}
        assert lower_tags.get("artist") == "Fast Artist"

    @pytest.mark.asyncio
    async def test_multi_track_batch(self, tmp_path):
        """Simulate a multi-track batch processing (3 items)."""
        from dropcrate.services.transcode import transcode
        from dropcrate.services.tagger import apply_tags_and_artwork, _build_tags
        from dropcrate.services.naming import make_rekordbox_filename
        from dropcrate.services.rekordbox_xml import generate_rekordbox_xml

        inbox = tmp_path / "inbox"
        inbox.mkdir()
        track_data = []

        batch = [
            ("Black Coffee", "Drive", "Afro House", "3/5", "Peak"),
            ("ARTBAT", "Flame", "Melodic Techno", "4/5", "Peak"),
            ("Solomun", "Customer Is King", "House", "2/5", "Warmup"),
        ]

        for i, (artist, title, genre, energy, time_slot) in enumerate(batch):
            audio = make_test_wav(tmp_path / f"track_{i}.wav", duration_seconds=3.0)
            out = tmp_path / f"out_{i}.aiff"
            await transcode(audio, out, "aiff")

            tags = _build_tags(
                artist=artist,
                title=title,
                genre=genre,
                energy=energy,
                time_slot=time_slot,
            )
            await apply_tags_and_artwork(out, ".aiff", tags)

            filename = make_rekordbox_filename(artist, title, ".aiff")
            final = inbox / filename
            shutil.move(str(out), str(final))

            track_data.append(
                {
                    "id": f"batch-{i}",
                    "file_path": str(final),
                    "artist": artist,
                    "title": title,
                    "genre": genre,
                    "energy": energy,
                    "time_slot": time_slot,
                    "audio_format": "aiff",
                }
            )

        # Generate batch XML
        xml_path = inbox / "dropcrate_import.xml"
        generate_rekordbox_xml(track_data, xml_path)

        tree = parse_xml(str(xml_path))
        collection = tree.getroot().find("COLLECTION")
        assert collection.get("Entries") == "3"

        tracks = collection.findall("TRACK")
        assert len(tracks) == 3


# ═══════════════════════════════════════════════════════════════════════════════
# E2E: DATABASE + API ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


class TestDatabaseE2E:
    """Test database operations end-to-end."""

    @pytest.mark.asyncio
    async def test_db_schema_creation(self, client):
        """Verify database has both required tables."""
        from dropcrate.database import get_db

        db = await get_db()
        cursor = await db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = [row[0] for row in await cursor.fetchall()]
        assert "settings" in tables
        assert "library_tracks" in tables

    @pytest.mark.asyncio
    async def test_db_settings_crud(self, client):
        """Full CRUD cycle on settings via API."""
        # Read defaults
        resp = await client.get("/api/settings")
        assert resp.status_code == 200
        defaults = resp.json()
        assert defaults["mode"] == "dj-safe"
        assert defaults["audio_format"] == "aiff"

        # Update mode
        resp = await client.put("/api/settings", json={"mode": "fast"})
        assert resp.status_code == 200

        # Verify update
        resp = await client.get("/api/settings")
        assert resp.json()["mode"] == "fast"

        # Update format
        resp = await client.put("/api/settings", json={"audio_format": "flac"})
        assert resp.status_code == 200
        resp = await client.get("/api/settings")
        assert resp.json()["audio_format"] == "flac"

        # Update loudness
        resp = await client.put(
            "/api/settings",
            json={"loudness": {"target_i": -16.0, "target_tp": -2.0, "target_lra": 9.0}},
        )
        assert resp.status_code == 200
        resp = await client.get("/api/settings")
        loud = resp.json()["loudness"]
        assert loud["target_i"] == -16.0

    @pytest.mark.asyncio
    async def test_db_library_track_lifecycle(self, client, tmp_path):
        """Insert → query → search → sort → download lifecycle."""
        from dropcrate.database import get_db

        db = await get_db()

        # Create real file
        audio = make_test_wav(tmp_path / "lifecycle.wav")

        # Insert
        await db.execute(
            """INSERT INTO library_tracks
               (id, file_path, artist, title, genre, energy, time_slot, vibe,
                source_url, source_id, duration_seconds, audio_format,
                album, year, label, downloaded_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "lc-1",
                str(audio),
                "Black Coffee",
                "Drive",
                "Afro House",
                "3/5",
                "Peak",
                "Tribal",
                "https://youtube.com/watch?v=abc",
                "abc",
                420.0,
                "wav",
                "Drive EP",
                "2024",
                "Soulistic Music",
                "2024-03-15T12:00:00Z",
            ),
        )
        await db.commit()

        # Query
        resp = await client.get("/api/library")
        assert resp.status_code == 200
        data = resp.json()
        assert any(t["id"] == "lc-1" for t in data)

        track = next(t for t in data if t["id"] == "lc-1")
        assert track["artist"] == "Black Coffee"
        assert track["title"] == "Drive"
        assert track["genre"] == "Afro House"
        assert track["energy"] == "3/5"
        assert track["time"] == "Peak"
        assert track["vibe"] == "Tribal"
        assert track["audio_format"] == "wav"

        # Search
        resp = await client.get("/api/library?search=Black%20Coffee")
        data = resp.json()
        assert any(t["id"] == "lc-1" for t in data)

        resp = await client.get("/api/library?search=Afro%20House")
        data = resp.json()
        assert any(t["id"] == "lc-1" for t in data)

        # Download
        resp = await client.get("/api/library/lc-1/download")
        assert resp.status_code == 200


class TestAPIEndpointsE2E:
    """E2E tests for all API endpoints."""

    @pytest.mark.asyncio
    async def test_health_endpoint(self, client):
        resp = await client.get("/api/health")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}

    @pytest.mark.asyncio
    async def test_classify_endpoint_with_realistic_data(self, client):
        """Test classify endpoint returns correct DJ tags for a real track."""
        with patch(
            "dropcrate.routers.classify.fetch_video_info",
            new_callable=AsyncMock,
            return_value=REAL_VIDEO_INFO,
        ):
            resp = await client.post(
                "/api/classify",
                json={"items": [{"id": "e2e-1", "url": REAL_VIDEO_INFO["webpage_url"]}]},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert len(data["results"]) == 1

        result = data["results"][0]
        assert result["kind"] == "track"
        assert result["genre"] == "Afro House"
        assert result["confidence"] > 0

    @pytest.mark.asyncio
    async def test_classify_batch(self, client):
        """Test classifying multiple tracks at once."""
        call_idx = 0
        infos = [REAL_VIDEO_INFO, REAL_VIDEO_INFO_SET, REAL_VIDEO_INFO_TUTORIAL]

        async def mock_fetch(url):
            nonlocal call_idx
            result = infos[call_idx % len(infos)]
            call_idx += 1
            return result

        with patch("dropcrate.routers.classify.fetch_video_info", side_effect=mock_fetch):
            resp = await client.post(
                "/api/classify",
                json={
                    "items": [
                        {"id": "b1", "url": "https://youtube.com/watch?v=1"},
                        {"id": "b2", "url": "https://youtube.com/watch?v=2"},
                        {"id": "b3", "url": "https://youtube.com/watch?v=3"},
                    ]
                },
            )

        data = resp.json()
        assert len(data["results"]) == 3
        assert data["results"][0]["kind"] == "track"
        assert data["results"][1]["kind"] == "set"
        assert data["results"][2]["kind"] == "video"

    @pytest.mark.asyncio
    async def test_queue_start_and_stop(self, client):
        """Test queue start → stop lifecycle."""
        with patch("dropcrate.routers.queue.run_pipeline", new_callable=AsyncMock):
            resp = await client.post(
                "/api/queue/start",
                json={
                    "inbox_dir": "/data/inbox",
                    "mode": "dj-safe",
                    "audio_format": "aiff",
                    "normalize_enabled": True,
                    "loudness": {"target_i": -14, "target_tp": -1, "target_lra": 11},
                    "items": [
                        {
                            "id": "q-1",
                            "url": "https://youtube.com/watch?v=abc",
                            "preset_snapshot": {
                                "genre": "Afro House",
                                "energy": "3/5",
                                "time": "Peak",
                                "vibe": "Tribal",
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        job_id = resp.json()["job_id"]
        assert len(job_id) > 0

        # Stop
        resp = await client.post("/api/queue/stop", json={"job_id": job_id})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True

    @pytest.mark.asyncio
    async def test_queue_validation(self, client):
        """Test queue validation rejects bad input."""
        # Empty items
        resp = await client.post(
            "/api/queue/start",
            json={
                "inbox_dir": "/data/inbox",
                "mode": "dj-safe",
                "audio_format": "aiff",
                "normalize_enabled": True,
                "loudness": {"target_i": -14, "target_tp": -1, "target_lra": 11},
                "items": [],
            },
        )
        assert resp.status_code == 422

        # Invalid format
        resp = await client.post(
            "/api/queue/start",
            json={
                "inbox_dir": "/data/inbox",
                "mode": "dj-safe",
                "audio_format": "ogg",
                "normalize_enabled": True,
                "loudness": {"target_i": -14, "target_tp": -1, "target_lra": 11},
                "items": [{"id": "q1", "url": "https://youtube.com/watch?v=abc"}],
            },
        )
        assert resp.status_code == 422

        # Invalid mode
        resp = await client.post(
            "/api/queue/start",
            json={
                "inbox_dir": "/data/inbox",
                "mode": "turbo",
                "audio_format": "aiff",
                "normalize_enabled": True,
                "loudness": {"target_i": -14, "target_tp": -1, "target_lra": 11},
                "items": [{"id": "q1", "url": "https://youtube.com/watch?v=abc"}],
            },
        )
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_settings_roundtrip(self, client):
        """Full settings update roundtrip with all fields."""
        resp = await client.put(
            "/api/settings",
            json={
                "mode": "fast",
                "audio_format": "mp3",
                "normalize_enabled": False,
                "inbox_dir": "/tmp/my_inbox",
                "loudness": {"target_i": -16.0, "target_tp": -2.0, "target_lra": 9.0},
            },
        )
        assert resp.status_code == 200

        resp = await client.get("/api/settings")
        data = resp.json()
        assert data["mode"] == "fast"
        assert data["audio_format"] == "mp3"
        assert data["normalize_enabled"] is False
        assert data["inbox_dir"] == "/tmp/my_inbox"
        assert data["loudness"]["target_i"] == -16.0
        assert data["loudness"]["target_tp"] == -2.0
        assert data["loudness"]["target_lra"] == 9.0

    @pytest.mark.asyncio
    async def test_library_rekordbox_xml_export(self, client, tmp_path):
        """Test the full Rekordbox XML export endpoint."""
        from dropcrate.database import get_db

        db = await get_db()
        audio = make_test_wav(tmp_path / "export_test.wav")

        await db.execute(
            """INSERT INTO library_tracks
               (id, file_path, artist, title, genre, energy, time_slot,
                audio_format, downloaded_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "xml-1",
                str(audio),
                "Export Artist",
                "Export Track",
                "House",
                "3/5",
                "Peak",
                "wav",
                "2024-01-01",
            ),
        )
        await db.commit()

        resp = await client.get("/api/library/rekordbox-xml")
        assert resp.status_code == 200
        content = resp.text
        assert '<?xml version="1.0" encoding="UTF-8"?>' in content
        assert "DJ_PLAYLISTS" in content
        assert "Export Artist" in content
        assert "Export Track" in content

    @pytest.mark.asyncio
    async def test_library_sort_options(self, client):
        """Test all sort options return 200."""
        from dropcrate.database import get_db

        db = await get_db()
        for i, (artist, title) in enumerate(
            [("Zzz", "TrackZ"), ("Aaa", "TrackA"), ("Mmm", "TrackM")]
        ):
            await db.execute(
                """INSERT OR REPLACE INTO library_tracks
                   (id, file_path, artist, title, genre, downloaded_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (f"sort-e2e-{i}", f"/tmp/{i}.aiff", artist, title, "House", f"2024-0{i+1}-01"),
            )
        await db.commit()

        for sort in ["date", "artist", "title", "genre"]:
            resp = await client.get(f"/api/library?sort={sort}")
            assert resp.status_code == 200, f"Sort by {sort} failed"

    @pytest.mark.asyncio
    async def test_queue_events_404_for_unknown_job(self, client):
        resp = await client.get("/api/queue/events?job_id=nonexistent")
        assert resp.status_code == 404


# ═══════════════════════════════════════════════════════════════════════════════
# E2E: PIPELINE ORCHESTRATOR WITH REAL EVENT BROADCASTING
# ═══════════════════════════════════════════════════════════════════════════════


class TestPipelineOrchestratorE2E:
    """Test the pipeline orchestrator with real event broadcasting."""

    @pytest.mark.asyncio
    async def test_pipeline_emits_all_stages(self, tmp_path):
        from dropcrate.services.job_manager import JobManager
        from dropcrate.services.pipeline import run_pipeline
        from dropcrate.models.schemas import (
            QueueStartRequest,
            QueueItemInput,
            DJTags,
            LoudnessConfig,
            AudioFormat,
            DownloadMode,
        )

        manager = JobManager()
        job = manager.create_job()
        events = []

        original_broadcast = manager.broadcast

        def capture(j, event):
            events.append(event)
            original_broadcast(j, event)

        audio = make_test_wav(tmp_path / "pipeline.wav")

        req = QueueStartRequest(
            inbox_dir=str(tmp_path / "inbox"),
            mode=DownloadMode("dj-safe"),
            audio_format=AudioFormat("aiff"),
            normalize_enabled=True,
            loudness=LoudnessConfig(target_i=-14, target_tp=-1, target_lra=11),
            items=[
                QueueItemInput(
                    id="orch-1",
                    url="https://youtube.com/watch?v=abc",
                    preset_snapshot=DJTags(
                        genre="Afro House", energy="3/5", time="Peak", vibe="Tribal"
                    ),
                )
            ],
        )

        with patch.object(manager, "broadcast", side_effect=capture):
            with patch("dropcrate.services.pipeline.job_manager", manager):
                with patch(
                    "dropcrate.services.pipeline.fetch_video_info",
                    new_callable=AsyncMock,
                    return_value=REAL_VIDEO_INFO,
                ):
                    with patch(
                        "dropcrate.services.pipeline.download.download_audio",
                        new_callable=AsyncMock,
                        return_value=audio,
                    ):
                        with patch(
                            "dropcrate.services.pipeline.fingerprint.try_match_music_metadata",
                            new_callable=AsyncMock,
                            return_value=None,
                        ):
                            with patch(
                                "dropcrate.services.pipeline.tagger.download_thumbnail",
                                new_callable=AsyncMock,
                                return_value=None,
                            ):
                                with patch(
                                    "dropcrate.services.pipeline.get_db",
                                    new_callable=AsyncMock,
                                ):
                                    await run_pipeline(job, req)

        event_types = [e["type"] for e in events]
        assert "queue-start" in event_types
        assert "item-start" in event_types
        assert "queue-done" in event_types

        stages = [e.get("stage") for e in events if e.get("type") == "item-progress"]
        assert "metadata" in stages
        assert "classify" in stages
        assert "download" in stages
        assert "fingerprint" in stages
        assert "normalize" in stages
        assert "tag" in stages
        assert "finalize" in stages

    @pytest.mark.asyncio
    async def test_pipeline_error_handling(self, tmp_path):
        """Pipeline should handle per-item errors gracefully."""
        from dropcrate.services.job_manager import JobManager
        from dropcrate.services.pipeline import run_pipeline
        from dropcrate.models.schemas import (
            QueueStartRequest,
            QueueItemInput,
            DJTags,
            LoudnessConfig,
            AudioFormat,
            DownloadMode,
        )

        manager = JobManager()
        job = manager.create_job()
        events = []

        original_broadcast = manager.broadcast

        def capture(j, event):
            events.append(event)
            original_broadcast(j, event)

        req = QueueStartRequest(
            inbox_dir=str(tmp_path),
            mode=DownloadMode("dj-safe"),
            audio_format=AudioFormat("aiff"),
            normalize_enabled=True,
            loudness=LoudnessConfig(target_i=-14, target_tp=-1, target_lra=11),
            items=[
                QueueItemInput(id="err-1", url="https://youtube.com/watch?v=bad")
            ],
        )

        with patch.object(manager, "broadcast", side_effect=capture):
            with patch("dropcrate.services.pipeline.job_manager", manager):
                with patch(
                    "dropcrate.services.pipeline.fetch_video_info",
                    new_callable=AsyncMock,
                    side_effect=RuntimeError("Network error"),
                ):
                    await run_pipeline(job, req)

        event_types = [e["type"] for e in events]
        # Pipeline now offers upload fallback when metadata fails
        assert "item-upload-needed" in event_types or "item-error" in event_types
        assert "queue-done" in event_types

    @pytest.mark.asyncio
    async def test_pipeline_cancel(self, tmp_path):
        """Cancelling a pipeline should stop processing."""
        from dropcrate.services.job_manager import JobManager
        from dropcrate.services.pipeline import run_pipeline
        from dropcrate.models.schemas import (
            QueueStartRequest,
            QueueItemInput,
            LoudnessConfig,
            AudioFormat,
            DownloadMode,
        )

        manager = JobManager()
        job = manager.create_job()
        job.cancel_requested = True
        events = []

        original_broadcast = manager.broadcast

        def capture(j, event):
            events.append(event)
            original_broadcast(j, event)

        req = QueueStartRequest(
            inbox_dir=str(tmp_path),
            mode=DownloadMode("dj-safe"),
            audio_format=AudioFormat("aiff"),
            normalize_enabled=True,
            loudness=LoudnessConfig(target_i=-14, target_tp=-1, target_lra=11),
            items=[
                QueueItemInput(id="cancel-1", url="https://youtube.com/watch?v=x")
            ],
        )

        with patch.object(manager, "broadcast", side_effect=capture):
            with patch("dropcrate.services.pipeline.job_manager", manager):
                await run_pipeline(job, req)

        event_types = [e["type"] for e in events]
        assert "queue-done" in event_types


# ═══════════════════════════════════════════════════════════════════════════════
# E2E: SSE EVENT SYSTEM
# ═══════════════════════════════════════════════════════════════════════════════


class TestSSEEventSystem:
    """Test the SSE event system end-to-end."""

    def test_job_manager_full_lifecycle(self):
        from dropcrate.services.job_manager import JobManager

        manager = JobManager()

        # Create job
        job = manager.create_job()
        assert job.id
        assert not job.cancel_requested

        # Subscribe
        client_id, queue = manager.subscribe(job)
        assert client_id in job.subscribers

        # Broadcast
        event = {"type": "test-event", "data": "hello"}
        manager.broadcast(job, event)
        assert len(job.history) == 1

        # Cancel
        manager.cancel_job(job.id)
        assert job.cancel_requested

        # Unsubscribe
        manager.unsubscribe(job, client_id)
        assert client_id not in job.subscribers

        # Cleanup
        manager.cleanup_job(job.id)
        assert manager.get_job(job.id) is None

    @pytest.mark.asyncio
    async def test_sse_history_replay(self):
        from dropcrate.services.job_manager import JobManager

        manager = JobManager()
        job = manager.create_job()

        # Broadcast before subscribe
        for i in range(5):
            manager.broadcast(job, {"type": f"event-{i}", "idx": i})

        # Subscribe — should replay history
        _, queue = manager.subscribe(job)

        replayed = []
        for _ in range(5):
            event = await asyncio.wait_for(queue.get(), timeout=1.0)
            replayed.append(event)

        assert len(replayed) == 5
        assert replayed[0]["type"] == "event-0"
        assert replayed[4]["type"] == "event-4"

    @pytest.mark.asyncio
    async def test_sse_concurrent_subscribers(self):
        from dropcrate.services.job_manager import JobManager

        manager = JobManager()
        job = manager.create_job()

        _, q1 = manager.subscribe(job)
        _, q2 = manager.subscribe(job)
        _, q3 = manager.subscribe(job)

        manager.broadcast(job, {"type": "broadcast"})

        for q in [q1, q2, q3]:
            event = await asyncio.wait_for(q.get(), timeout=1.0)
            assert event["type"] == "broadcast"


# ═══════════════════════════════════════════════════════════════════════════════
# E2E: PYDANTIC SCHEMA VALIDATION
# ═══════════════════════════════════════════════════════════════════════════════


class TestSchemaValidation:
    """Test Pydantic schema validation with real-world data."""

    def test_queue_request_schema(self):
        from dropcrate.models.schemas import (
            QueueStartRequest,
            QueueItemInput,
            DJTags,
            LoudnessConfig,
        )

        req = QueueStartRequest(
            inbox_dir="/data/inbox",
            mode="dj-safe",
            audio_format="aiff",
            normalize_enabled=True,
            loudness=LoudnessConfig(target_i=-14.0, target_tp=-1.0, target_lra=11.0),
            items=[
                QueueItemInput(
                    id="q-1",
                    url="https://youtube.com/watch?v=abc",
                    preset_snapshot=DJTags(
                        genre="Afro House", energy="3/5", time="Peak", vibe="Tribal"
                    ),
                )
            ],
        )

        assert req.mode == "dj-safe"
        assert req.items[0].preset_snapshot.genre == "Afro House"

    def test_classify_result_schema(self):
        from dropcrate.models.schemas import ClassifyResult, ContentKind

        result = ClassifyResult(
            id="test",
            kind=ContentKind.TRACK,
            genre="Afro House",
            energy="3/5",
            time="Peak",
            vibe="Tribal, Organic",
            confidence=0.85,
            notes="Detected from title and tags",
        )

        assert result.kind == ContentKind.TRACK
        assert result.genre == "Afro House"
        assert result.confidence == 0.85

    def test_settings_schema(self):
        from dropcrate.models.schemas import Settings, LoudnessConfig

        settings = Settings(
            inbox_dir="/data/inbox",
            mode="dj-safe",
            audio_format="aiff",
            normalize_enabled=True,
            loudness=LoudnessConfig(target_i=-14.0, target_tp=-1.0, target_lra=11.0),
        )

        assert settings.mode == "dj-safe"
        assert settings.loudness.target_i == -14.0

    def test_queue_request_rejects_invalid_mode(self):
        from dropcrate.models.schemas import QueueStartRequest, QueueItemInput, LoudnessConfig
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            QueueStartRequest(
                inbox_dir="/data/inbox",
                mode="turbo",
                audio_format="aiff",
                normalize_enabled=True,
                loudness=LoudnessConfig(target_i=-14, target_tp=-1, target_lra=11),
                items=[QueueItemInput(id="q1", url="https://youtube.com/watch?v=x")],
            )

    def test_queue_request_rejects_invalid_format(self):
        from dropcrate.models.schemas import QueueStartRequest, QueueItemInput, LoudnessConfig
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            QueueStartRequest(
                inbox_dir="/data/inbox",
                mode="dj-safe",
                audio_format="ogg",
                normalize_enabled=True,
                loudness=LoudnessConfig(target_i=-14, target_tp=-1, target_lra=11),
                items=[QueueItemInput(id="q1", url="https://youtube.com/watch?v=x")],
            )

    def test_library_item_schema(self):
        from dropcrate.models.schemas import LibraryItem

        item = LibraryItem(
            id="lib-1",
            file_path="/data/inbox/Black Coffee - Drive.aiff",
            artist="Black Coffee",
            title="Drive",
            genre="Afro House",
            energy="3/5",
            time="Peak",
            vibe="Tribal",
            audio_format="aiff",
            downloaded_at="2024-03-15T12:00:00Z",
            download_url="/api/library/lib-1/download",
        )

        assert item.artist == "Black Coffee"
        assert item.download_url == "/api/library/lib-1/download"

    def test_all_content_kinds(self):
        from dropcrate.models.schemas import ContentKind

        assert ContentKind.TRACK == "track"
        assert ContentKind.SET == "set"
        assert ContentKind.PODCAST == "podcast"
        assert ContentKind.VIDEO == "video"
        assert ContentKind.UNKNOWN == "unknown"

    def test_all_audio_formats(self):
        from dropcrate.models.schemas import AudioFormat

        assert AudioFormat.AIFF == "aiff"
        assert AudioFormat.WAV == "wav"
        assert AudioFormat.FLAC == "flac"
        assert AudioFormat.MP3 == "mp3"

    def test_all_download_modes(self):
        from dropcrate.models.schemas import DownloadMode

        assert DownloadMode.DJ_SAFE == "dj-safe"
        assert DownloadMode.FAST == "fast"

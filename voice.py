"""Transcribe bounded utterances with preinstalled local weights and ephemeral audio."""

import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from scenarios import ROOT

SNAPSHOT = "aa0678c3466ed62c5c6114ec600a0e1f96820089"
MODEL = Path(
    os.environ.get(
        "FIELDWORK_WHISPER_MODEL",
        Path.home()
        / ".cache/huggingface/hub"
        / "models--mlx-community--whisper-base.en-mlx/snapshots"
        / SNAPSHOT,
    )
)
CLI = Path(os.environ.get("FIELDWORK_VOICE_CLI", ROOT / ".voice/bin/mlx_whisper"))
FORMATS = {
    "audio/webm": "matroska",
    "audio/mp4": "mov",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
}
LOCK = threading.Lock()


def available():
    return bool(
        CLI.is_file()
        and os.access(CLI, os.X_OK)
        and shutil.which("ffmpeg")
        and all((MODEL / f).is_file() for f in ("weights.npz", "config.json"))
    )


def transcribe(data, mime, *, scratch=None):
    if not available():
        raise ValueError(
            "Install the optional local voice runtime and cached model first."
        )
    if mime not in FORMATS:
        raise ValueError("Unsupported audio format.")
    if not LOCK.acquire(blocking=False):
        raise ValueError("A recording is already being transcribed.")
    try:
        with tempfile.TemporaryDirectory(prefix="fieldwork-voice-", dir=scratch) as tmp:
            root = Path(tmp)
            audio = root / "recording"
            audio.write_bytes(data)
            wav = root / "audio.wav"
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file,pipe",
                    "-f",
                    FORMATS[mime],
                    "-i",
                    str(audio),
                    "-t",
                    "60",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-af",
                    "highpass=f=100,afftdn=nr=8:nf=-45:tn=1",
                    str(wav),
                ],
                check=True,
                capture_output=True,
                timeout=20,
            )
            subprocess.run(
                [
                    str(CLI),
                    str(wav),
                    "--model",
                    str(MODEL.resolve()),
                    "--language",
                    "en",
                    "--condition-on-previous-text",
                    "False",
                    "--output-dir",
                    tmp,
                    "--output-name",
                    "transcript",
                    "--output-format",
                    "txt",
                    "--verbose",
                    "False",
                ],
                env={
                    **os.environ,
                    "HF_HUB_OFFLINE": "1",
                    "HF_HUB_DISABLE_TELEMETRY": "1",
                },
                check=True,
                capture_output=True,
                timeout=100,
            )
            transcript = (root / "transcript.txt").read_text().strip()
            if not transcript:
                raise ValueError("No speech was transcribed.")
            return transcript
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError(
            "Local transcription failed. Try a shorter recording or type the request."
        ) from exc
    finally:
        LOCK.release()

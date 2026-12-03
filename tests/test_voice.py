import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import voice


class VoiceTests(unittest.TestCase):
    def test_transcription_uses_local_model_and_protected_scratch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            samples = b"synthetic audio"
            audio_paths = []

            def run_command(command, **kwargs):
                if command[0] == "ffmpeg":
                    recording = Path(command[command.index("-i") + 1])
                    audio_paths.append(recording)
                    self.assertEqual(recording.read_bytes(), samples)
                    self.assertEqual(
                        command[command.index("-protocol_whitelist") + 1], "file,pipe"
                    )
                    self.assertIn("afftdn", command[command.index("-af") + 1])
                    return
                scratch = Path(command[command.index("--output-dir") + 1])
                self.assertEqual(kwargs["env"]["HF_HUB_OFFLINE"], "1")
                self.assertTrue(
                    Path(command[command.index("--model") + 1]).is_absolute()
                )
                self.assertEqual(scratch.parent, root)
                (scratch / "transcript.txt").write_text("Draft the partner brief.")

            with (
                patch.object(voice, "available", return_value=True),
                patch.object(voice.subprocess, "run", side_effect=run_command),
            ):
                self.assertEqual(
                    voice.transcribe(samples, "audio/wav", scratch=root),
                    "Draft the partner brief.",
                )

            self.assertEqual(len(audio_paths), 1)
            self.assertEqual(audio_paths[0].parent.parent, root)
            self.assertEqual(list(root.iterdir()), [])

    def test_failed_decode_removes_audio_and_releases_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            failure = subprocess.CalledProcessError(1, ["ffmpeg"])
            with (
                patch.object(voice, "available", return_value=True),
                patch.object(voice.subprocess, "run", side_effect=failure),
            ):
                for _ in range(2):
                    with self.assertRaisesRegex(
                        ValueError, "Local transcription failed"
                    ):
                        voice.transcribe(b"invalid audio", "audio/wav", scratch=root)
            self.assertEqual(list(root.iterdir()), [])

    def test_nonlocal_and_unsupported_formats_never_reach_decoder(self):
        with (
            patch.object(voice, "available", return_value=True),
            patch.object(voice.subprocess, "run") as run,
        ):
            with self.assertRaisesRegex(ValueError, "Unsupported audio format"):
                voice.transcribe(b"remote.example/audio", "text/uri-list")
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()

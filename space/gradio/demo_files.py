"""File handling of the Gradio demo, free of Gradio imports so it is testable.

Two rules keep concurrent visitors apart:

- every request writes its subtitles to a file of its own (the demo used one
  fixed path in the shared temp directory, so a visitor could download the
  subtitles of whoever transcribed last);
- the handler only opens an audio path inside the directory Gradio stores
  uploads and recordings in, resolved through ``..`` and symlinks.
"""

import os
import tempfile


def upload_dir() -> str:
    """Gradio's upload directory: GRADIO_TEMP_DIR, else the OS temp directory."""
    return os.path.realpath(os.environ.get("GRADIO_TEMP_DIR") or tempfile.gettempdir())


def resolve_upload(audio_path: str | None) -> str | None:
    """The real path of an uploaded clip, or None for anything else."""
    if not audio_path:
        return None
    resolved = os.path.realpath(audio_path)
    if not resolved.startswith(upload_dir() + os.sep) or not os.path.isfile(resolved):
        return None
    return resolved


def write_srt(subtitles: str) -> str:
    """Store one request's subtitles in a new private file and return its path."""
    descriptor, path = tempfile.mkstemp(prefix="sokhan-", suffix=".srt")
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(subtitles)
    return path

"""Dictation worker: turns recordings into text with Whisper.

A request is one JSON header line (`{"version": 1, "settings": {...}}`) followed by a 16-bit mono WAV
file, or only the header line with the WAV file's path in `"audio"`, which is then streamed from disk. A
reply is `{"text": ..., "backend": ...}`, or `{"error": ...}`.

Long-form requests set `"mode": "longform"` and `"save_wav": "<path>"`. The worker copies or converts the
named media into that 16-bit mono WAV (kept for history and re-transcription), may emit progress frames
`{"progress": {"done_seconds": N, "total_seconds": T}}`, then the final text reply.
The worker can also emit `{"model_status": "..."}` during model setup, including before the first
request. An empty status clears the message.

`--once` reads one request from stdin, prints the reply and exits. Errors go to stderr with a non-zero
exit code.

`--stdio MODEL DEVICE` is how the Windows app transcribes. It starts this process when a recording starts,
so Whisper loads while the user is still speaking, then sends each request as a frame on stdin (an 8-byte
little-endian length, then the payload) and reads each reply as a frame on stdout. Closing stdin ends the
process, which is how the app frees the model's memory after a few idle minutes.
"""

import io
import json
import logging
import os
import socket
import struct
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

LOG = logging.getLogger("openflow.worker")
MAX_PAYLOAD = 1 << 30
DEFAULTS = {"model": "small", "device": "auto", "vocabulary": "", "clean_fillers": True, "spoken_breaks": False,
            "noise_reduction": True, "auto_gain": True, "mode": "dictation"}


def cache_dir():
    """Model cache beside the app's other data. An existing folder from the previous name is renamed once."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        current_name, previous_name = "OpenFlow", "Local Dictation"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        current_name, previous_name = "openflow", "local-dictation"
    current = base / current_name
    previous = base / previous_name
    if not current.exists() and previous.is_dir():
        try:
            previous.rename(current)
        except OSError:
            if not current.exists():
                current = previous
    return current / "models"


def open_wav(stream):
    """Check a 16-bit mono WAV stream and leave it at the first sample. Returns (sample rate, frames)."""
    head = stream.read(12)
    if head[:4] != b"RIFF" or head[8:12] != b"WAVE":
        raise ValueError("The request audio is not a WAV file.")
    rate = None
    while True:
        chunk = stream.read(8)
        if len(chunk) < 8:
            raise ValueError("The request audio is incomplete.")
        name, size = struct.unpack("<4sI", chunk)
        if name == b"data":
            if rate is None:
                raise ValueError("The request audio is incomplete.")
            return rate, size // 2
        if name == b"fmt ":
            body = stream.read(16) if size >= 16 else b""
            if len(body) < 16:
                raise ValueError("The request audio is incomplete.")
            audio_format, channels, rate, _, _, bits = struct.unpack("<HHIIHH", body)
            if (audio_format, channels, bits) != (1, 1, 16) or rate == 0:
                raise ValueError("The request audio must be 16-bit mono PCM.")
            size -= len(body)
        stream.seek(size + (size & 1), os.SEEK_CUR)


@contextmanager
def open_request(payload):
    """Split a request into settings and the recording, read from the WAV after the header line or from
    the file the header names in `audio`.

    Long-form requests may name any supported media in `audio` and a destination WAV in `save_wav`. The
    media is normalized into that WAV first so the app can keep it for history and later analysis.
    A long-form request without `save_wav` transcribes the WAV named in `audio` (a recording already kept).
    """
    from .transcription import normalize_to_wav

    line, separator, wav = payload.partition(b"\n")
    if not separator:
        raise ValueError("The request has no header line.")
    header = json.loads(line)
    if header.get("version") != 1:
        raise ValueError("Unsupported request version.")
    values = {**DEFAULTS, **{key: value for key, value in header.get("settings", {}).items() if key in DEFAULTS}}
    if header.get("mode") in ("dictation", "longform"):
        values["mode"] = header["mode"]
    source = header.get("audio")
    save_wav = header.get("save_wav")
    if save_wav:
        if not source:
            raise ValueError("A long-form request needs an audio path.")
        normalize_to_wav(Path(source), Path(save_wav))
        source = save_wav
    with (open(source, "rb") if source else io.BytesIO(wav)) as stream:
        rate, frames = open_wav(stream)
        yield SimpleNamespace(**values), SimpleNamespace(stream=stream, sample_rate=rate, frames=frames)


def new_transcriber(on_model_status=None):
    from .transcription import Transcriber

    return Transcriber(cache_dir(), on_model_status)


def transcribe_request(payload, transcriber=None, on_progress=None):
    with open_request(payload) as (settings, recording):
        if transcriber is None:
            transcriber = new_transcriber()
        text, backend = transcriber.transcribe(recording, settings, threading.Event(), on_progress)
    return {"text": text, "backend": backend or "Unknown", "host": socket.gethostname()}


def once():
    """Transcribe one request in this process, then exit and free the model."""
    payload = sys.stdin.buffer.read(MAX_PAYLOAD + 1)
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("The dictation payload is too large.")
    reply = transcribe_request(payload)
    sys.stdout.write(json.dumps(reply))
    sys.stdout.flush()


def read_exact(stream, size):
    """Read exactly `size` bytes, or return None at the end of the stream."""
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            return None
        data += chunk
    return bytes(data)


def serve_stdio(model, device):
    """Answer framed requests on stdin until it closes."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    requests = sys.stdin.buffer
    # Replies own the real stdout. Anything else printed, by Python or native libraries, goes to stderr.
    replies = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdout = sys.stderr
    def send_reply(reply):
        data = json.dumps(reply).encode()
        replies.write(struct.pack("<Q", len(data)) + data)
        replies.flush()

    transcriber = new_transcriber(lambda status: send_reply({"model_status": status}))
    try:
        transcriber.load(model, device)
    except Exception:
        # The first request loads again and reports the problem.
        LOG.exception("Whisper could not load ahead of the first request.")
    while True:
        header = read_exact(requests, 8)
        if header is None:
            return
        (size,) = struct.unpack("<Q", header)
        if size > MAX_PAYLOAD:
            raise ValueError("The dictation payload is too large.")
        payload = read_exact(requests, size)
        if payload is None:
            return
        try:
            def progress(done_seconds, total_seconds):
                send_reply({
                    "progress": {"done_seconds": done_seconds, "total_seconds": total_seconds},
                })

            reply = transcribe_request(payload, transcriber, progress)
        except Exception as error:
            LOG.exception("Dictation request failed.")
            reply = {"error": str(error) or type(error).__name__}
        send_reply(reply)


def main():
    try:
        if sys.argv[1:] == ["--once"]:
            once()
        elif len(sys.argv) == 4 and sys.argv[1] == "--stdio":
            serve_stdio(sys.argv[2], sys.argv[3])
        else:
            raise ValueError("Usage: python -m openflow.worker --once | --stdio MODEL DEVICE")
    except Exception as error:
        print(f"Dictation worker: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

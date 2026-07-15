"""Whisper transcription service (faster-whisper, CPU by default)."""

from __future__ import annotations

import os
import tempfile

from fastapi import FastAPI, File, UploadFile

MODEL_SIZE = os.getenv("WHISPER_MODEL", "small")
DEVICE = os.getenv("WHISPER_DEVICE", "cpu")
COMPUTE = os.getenv("WHISPER_COMPUTE", "int8")

app = FastAPI(title="Task Optimizer Audio Processor")
_model = None


def get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        _model = WhisperModel(
            MODEL_SIZE, device=DEVICE, compute_type=COMPUTE, download_root="/models"
        )
    return _model


@app.get("/health")
async def health():
    return {"status": "ok", "model": MODEL_SIZE, "device": DEVICE}


@app.post("/transcribe")
async def transcribe(file: UploadFile = File(...)):
    suffix = os.path.splitext(file.filename or "audio.wav")[1] or ".wav"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name
    try:
        segments, info = get_model().transcribe(tmp_path, vad_filter=True)
        text = " ".join(segment.text.strip() for segment in segments)
        return {"text": text, "language": info.language, "duration": info.duration}
    finally:
        os.unlink(tmp_path)

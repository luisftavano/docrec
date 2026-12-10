"""Transcrição: local (faster-whisper) ou API compatível com OpenAI."""
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

import httpx

from . import config
from .media import MediaError

Segments = list[dict]  # [{"start": float, "end": float, "text": str}]
_local_model = {}


def available() -> dict:
    provider = config.TRANSCRIBE_PROVIDER
    if provider == "local":
        try:
            import faster_whisper  # noqa: F401
            return {"provider": "local", "ok": True, "detail": f"faster-whisper ({config.WHISPER_MODEL})"}
        except ImportError:
            return {"provider": "local", "ok": False, "detail": "faster-whisper não instalado"}
    if provider == "openai":
        ok = bool(config.TRANSCRIBE_API_KEY)
        return {"provider": "openai", "ok": ok, "detail": config.TRANSCRIBE_MODEL if ok else "falta TRANSCRIBE_API_KEY"}
    return {"provider": "none", "ok": False, "detail": "transcrição desligada"}


def transcribe(audio: Path, duration: float, language: str, model_size: str,
               on_progress: Callable[[float], None]) -> tuple[Segments, str]:
    provider = config.TRANSCRIBE_PROVIDER
    lang = None if language in ("", "auto") else language
    if provider == "local":
        return _local(audio, duration, lang, model_size or config.WHISPER_MODEL, on_progress)
    if provider == "openai":
        return _api(audio, duration, lang, on_progress)
    raise MediaError("Transcrição desligada (TRANSCRIBE_PROVIDER=none).")


def _local(audio, duration, lang, model_size, on_progress):
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise MediaError("faster-whisper não está instalado neste servidor.") from e
    if model_size not in _local_model:
        _local_model[model_size] = WhisperModel(
            model_size, device="cpu", compute_type="int8", download_root=str(config.MODELS_DIR)
        )
    model = _local_model[model_size]
    gen, info = model.transcribe(str(audio), language=lang, vad_filter=True, beam_size=1)
    segments: Segments = []
    for seg in gen:
        text = seg.text.strip()
        if text:
            segments.append({"start": float(seg.start), "end": float(seg.end), "text": text})
        if duration > 0:
            on_progress(min(1.0, seg.end / duration))
    return segments, info.language or (lang or "")


def _api(audio, duration, lang, on_progress):
    if not config.TRANSCRIBE_API_KEY:
        raise MediaError("Falta TRANSCRIBE_API_KEY para transcrever pela API.")
    piece_seconds = 600  # 10 min a 48 kbps ≈ 3,6 MB, bem abaixo do limite de 25 MB das APIs
    segments: Segments = []
    language = lang or ""
    with tempfile.TemporaryDirectory() as tmp:
        pattern = str(Path(tmp) / "p_%04d.mp3")
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", str(audio),
             "-f", "segment", "-segment_time", str(piece_seconds), "-reset_timestamps", "1",
             "-c", "copy", pattern],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            raise MediaError(f"Falha ao dividir o áudio: {proc.stderr[-300:]}")
        pieces = sorted(Path(tmp).glob("p_*.mp3"))
        if not pieces:
            raise MediaError("O áudio extraído está vazio.")
        with httpx.Client(timeout=httpx.Timeout(600.0, connect=30.0)) as client:
            for i, piece in enumerate(pieces):
                offset = i * piece_seconds
                data = {"model": config.TRANSCRIBE_MODEL, "response_format": "verbose_json"}
                if lang:
                    data["language"] = lang
                result = _post_with_retry(client, piece, data)
                language = language or result.get("language", "")
                for s in result.get("segments") or []:
                    text = (s.get("text") or "").strip()
                    if text:
                        segments.append({"start": offset + float(s["start"]), "end": offset + float(s["end"]), "text": text})
                on_progress((i + 1) / len(pieces))
    return segments, language


def _post_with_retry(client: httpx.Client, piece: Path, data: dict) -> dict:
    url = f"{config.TRANSCRIBE_BASE_URL}/audio/transcriptions"
    headers = {"Authorization": f"Bearer {config.TRANSCRIBE_API_KEY}"}
    last = ""
    for attempt in range(4):
        with piece.open("rb") as fh:
            resp = client.post(url, headers=headers, data=data, files={"file": (piece.name, fh, "audio/mpeg")})
        if resp.status_code == 200:
            return resp.json()
        last = f"{resp.status_code}: {resp.text[:300]}"
        if resp.status_code in (429, 500, 502, 503, 504):
            time.sleep(2 ** attempt * 2)
            continue
        break
    raise MediaError(f"A API de transcrição recusou o pedido ({last}).")

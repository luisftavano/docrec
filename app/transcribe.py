"""Transcrição: local (faster-whisper) ou API compatível com OpenAI."""
import re
import subprocess
import tempfile
import unicodedata
from collections import Counter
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
    return segments, lang_code(info.language or (lang or ""))


def _api(audio, duration, lang, on_progress):
    if not config.TRANSCRIBE_API_KEY:
        raise MediaError("Falta TRANSCRIBE_API_KEY para transcrever pela API.")
    piece_seconds = 600  # 10 min a 48 kbps ≈ 3,6 MB, bem abaixo do limite de 25 MB das APIs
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
        results: list[tuple[str, Segments]] = []  # (idioma detectado, falas) de cada parte
        with httpx.Client(timeout=httpx.Timeout(600.0, connect=30.0)) as client:
            def run(i: int, piece: Path, force: str | None) -> tuple[str, Segments]:
                data = {"model": config.TRANSCRIBE_MODEL, "response_format": "verbose_json"}
                if force:
                    data["language"] = force
                result = _post_with_retry(client, piece, data)
                offset = i * piece_seconds
                segs = []
                for s in result.get("segments") or []:
                    text = (s.get("text") or "").strip()
                    if text and float(s.get("no_speech_prob") or 0) < 0.8:
                        segs.append({"start": offset + float(s["start"]), "end": offset + float(s["end"]), "text": text})
                return lang_code(result.get("language", "")) or (force or ""), segs

            for i, piece in enumerate(pieces):
                results.append(run(i, piece, lang))
                on_progress((i + 1) / len(pieces) * (0.9 if not lang else 1.0))
            language = lang or _majority(results)
            if not lang and language:
                # Partes com silêncio ou pouca fala costumam ser "ouvidas" em outro idioma
                # ("Thank you", "Gracias"). Refaz só essas, já no idioma do vídeo.
                for i, (got, segs) in enumerate(results):
                    if segs and got and got != language:
                        results[i] = run(i, pieces[i], language)
            on_progress(1.0)
    segments = [s for _, segs in results for s in segs]
    return segments, language


def lang_code(value: str) -> str:
    """'Portuguese', 'portuguese', 'pt' -> 'pt'."""
    v = (value or "").strip().lower()
    if not v:
        return ""
    if re.fullmatch(r"[a-z]{2,3}", v):
        return v
    return LANG_NAMES.get(v) or {k.lower(): c for c, k in LANG_LABELS.items()}.get(v, v)


LANG_NAMES = {"portuguese": "pt", "english": "en", "spanish": "es", "french": "fr", "german": "de",
              "italian": "it", "dutch": "nl", "japanese": "ja", "chinese": "zh", "russian": "ru"}
LANG_LABELS = {"pt": "Português", "en": "Inglês", "es": "Espanhol", "fr": "Francês", "de": "Alemão",
               "it": "Italiano", "nl": "Holandês", "ja": "Japonês", "zh": "Chinês", "ru": "Russo"}


def _majority(results: list[tuple[str, Segments]]) -> str:
    weight: Counter = Counter()
    for got, segs in results:
        if got:
            weight[got] += sum(len(s["text"]) for s in segs)
    return weight.most_common(1)[0][0] if weight else ""


# Palavras muito comuns de cada idioma, para conferir o idioma pelo próprio texto.
_STOP = {
    "pt": "que não você ele ela isso aqui então para com uma mais tem está vai porque também já gente".split(),
    "en": "the and you that this with have not are what for they there just know".split(),
    "es": "que pero los las esto aquí entonces para usted está porque también ya nosotros".split(),
}
# Frases que o Whisper "inventa" em trechos de silêncio.
_HALLUCINATIONS = {"thank you", "thanks for watching", "thank you for watching", "gracias", "bye", "you",
                   "obrigado", "obrigada", "legendas pela comunidade amaraorg", "subtitles by the amaraorg community",
                   "tchau", "muchas gracias"}


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", "", t).strip()


def guess_language(segments: Segments) -> str:
    words = Counter(w for s in segments for w in _norm(s["text"]).split())
    score = {lang: sum(words[w] for w in stop) for lang, stop in _STOP.items()}
    best = max(score, key=score.get)
    others = max((v for k, v in score.items() if k != best), default=0)
    return best if score[best] >= 30 and score[best] >= 2 * others else ""


def clean(segments: Segments, language: str) -> tuple[Segments, str]:
    """Acerta o idioma pelo texto e tira frases inventadas em trechos de silêncio."""
    code = lang_code(language)
    guess = guess_language(segments)
    if guess and guess != code:
        code = guess
    kept = [s for s in segments if _norm(s["text"]) not in _HALLUCINATIONS]
    return (kept or segments), label(code)


def label(language: str) -> str:
    code = lang_code(language)
    return LANG_LABELS.get(code, language)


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

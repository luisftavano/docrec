"""Funções de apoio para ffmpeg/ffprobe e formatação de tempo."""
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Callable


class MediaError(Exception):
    pass


def fmt_time(t: float, srt: bool = False) -> str:
    t = max(0.0, float(t))
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    if srt:
        ms = int(round((t - int(t)) * 1000))
        if ms == 1000:
            ms, s = 0, s + 1
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}"


def probe(path: Path) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise MediaError("Não consegui ler o arquivo. Ele pode estar corrompido ou não ser vídeo/áudio.")
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not video and not audio:
        raise MediaError("O arquivo não tem faixa de vídeo nem de áudio.")
    fmt = data.get("format", {})

    def num(x, default=0.0):
        try:
            return float(x)
        except (TypeError, ValueError):
            return default

    fps = 0.0
    if video and video.get("avg_frame_rate", "0/0") not in ("0/0", ""):
        a, _, b = video["avg_frame_rate"].partition("/")
        fps = round(num(a) / num(b, 1.0), 2) if num(b, 1.0) else 0.0

    return {
        "duration": num(fmt.get("duration")) or num((video or audio).get("duration")),
        "container": path.suffix.lstrip(".").upper() or fmt.get("format_name", ""),
        "bit_rate": int(num(fmt.get("bit_rate"))),
        "has_video": video is not None,
        "has_audio": audio is not None,
        "width": int(video.get("width", 0)) if video else 0,
        "height": int(video.get("height", 0)) if video else 0,
        "fps": fps,
        "video_codec": video.get("codec_name", "") if video else "",
        "audio_codec": audio.get("codec_name", "") if audio else "",
        "creation_time": (fmt.get("tags") or {}).get("creation_time", ""),
    }


def run_ffmpeg(args: list[str], duration: float = 0.0, on_progress: Callable[[float], None] | None = None) -> None:
    """Roda ffmpeg; se houver duração, reporta progresso (0..1) via -progress."""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1", "-nostats", *args]
    with tempfile.TemporaryFile("w+") as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True)
        assert proc.stdout is not None
        for line in proc.stdout:
            if on_progress and duration > 0 and line.startswith("out_time_us="):
                try:
                    on_progress(min(1.0, int(line.split("=")[1]) / 1_000_000 / duration))
                except ValueError:
                    pass
        proc.wait()
        if proc.returncode != 0:
            err.seek(0)
            tail = err.read()[-600:].strip()
            raise MediaError(f"ffmpeg falhou: {tail or 'erro desconhecido'}")

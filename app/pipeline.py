"""Pipeline de documentação de um vídeo: ffprobe → áudio → transcrição → quadros → compressão → resumo."""
import json
import logging
import shutil
from pathlib import Path

from . import brand as brandmod
from . import config, db, render, shots, summarize, transcribe
from .media import MediaError, fmt_time, probe, run_ffmpeg

log = logging.getLogger("docrec")

OUTPUTS = ["audio.mp3", "compressed.mp4", "transcript.txt", "transcript.srt", "transcript.json",
           "summary.md", "report.json", "report.prev.json", "documento.md", "documento.html", "documento.pdf", "frames.json", "meta.json"]
# Ao "refazer só o resumo", estes arquivos são mantidos (transcrição, áudio, quadros, versão comprimida).
KEEP_ON_REUSE = {"audio.mp3", "compressed.mp4", "transcript.txt", "transcript.srt", "transcript.json", "frames.json", "meta.json"}


def video_dir(video_id: str) -> Path:
    return config.VIDEOS_DIR / video_id


def can_drop_original(vdir: Path) -> bool:
    """O original pode sair quando o que dá para refazer sem ele já está guardado."""
    return (vdir / "meta.json").exists() and ((vdir / "transcript.json").exists() or (vdir / "compressed.mp4").exists())


def original_file(video_id: str) -> Path | None:
    for p in video_dir(video_id).glob("original*"):
        return p
    return None


class Progress:
    """Distribui o progresso (0..1) entre as etapas escolhidas, ponderando pelo peso de cada uma."""

    def __init__(self, video_id: str, plan: list[tuple[str, str, float]]):
        self.video_id = video_id
        self.plan = plan
        self.total = sum(w for _, _, w in plan) or 1.0
        self.done = 0.0
        self.current_weight = 0.0

    def start(self, key: str) -> None:
        for k, label, w in self.plan:
            if k == key:
                self.current_weight = w
                db.update(self.video_id, step=label, progress=round(self.done / self.total, 4))
                return

    def frac(self, f: float) -> None:
        db.update(self.video_id, progress=round((self.done + self.current_weight * f) / self.total, 4))

    def finish_step(self) -> None:
        self.done += self.current_weight
        self.current_weight = 0.0


def process(video_id: str) -> None:
    row = db.one("SELECT * FROM videos WHERE id=?", (video_id,))
    if row is None:
        return
    try:
        _process(video_id, row)
    except MediaError as e:
        db.update(video_id, status="error", error=str(e), step="")
    except Exception as e:  # noqa: BLE001 - qualquer falha vira erro visível na interface
        log.exception("Falha inesperada em %s", video_id)
        db.update(video_id, status="error", error=f"Erro inesperado: {type(e).__name__}: {e}", step="")


def _process(video_id: str, row) -> None:
    opts = json.loads(row["options"])
    reuse = bool(opts.pop("reuse_transcript", False))  # vale só para esta execução
    if "reuse_transcript" in json.loads(row["options"]):
        db.update(video_id, options=json.dumps(opts))
    vdir = video_dir(video_id)
    src = original_file(video_id)
    # Reprocessar: apaga só o que foi gerado antes, nunca o original.
    reuse = reuse and (vdir / "transcript.json").exists()
    if src is None and not (reuse and (vdir / "meta.json").exists()):
        raise MediaError("O arquivo original não está mais no servidor. Dá para refazer só o resumo, "
                         "mas não para transcrever de novo.")
    previous_report = None  # se a IA falhar ao refazer, o resumo que já existia não se perde
    if reuse and (vdir / "report.json").exists():
        try:
            previous_report = json.loads((vdir / "report.json").read_text(encoding="utf-8"))
        except ValueError:
            previous_report = None
    for name in OUTPUTS:
        if reuse and name in KEEP_ON_REUSE:
            continue
        (vdir / name).unlink(missing_ok=True)
    if not reuse:
        shutil.rmtree(vdir / "frames", ignore_errors=True)
    db.update(video_id, error="", warning="", summary="", language="", progress=0, step="Lendo o arquivo")

    if src is not None:
        meta = probe(src)
        (vdir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    else:  # original já apagado: refazer o resumo usa o que foi guardado da primeira vez
        meta = json.loads((vdir / "meta.json").read_text(encoding="utf-8"))
    db.update(video_id, meta=meta)
    duration = meta["duration"]
    warnings: list[str] = []

    want_transcribe = bool(opts.get("transcribe")) and meta["has_audio"]
    want_frames = bool(opts.get("frames")) and meta["has_video"]
    want_compress = bool(opts.get("compress")) and meta["has_video"]
    want_summary = bool(opts.get("summary"))
    if opts.get("transcribe") and not meta["has_audio"]:
        warnings.append("O arquivo não tem áudio, então não há transcrição.")
    if want_summary and not summarize.available():
        warnings.append("Documento com resumo não gerado: nenhuma IA de texto configurada no servidor.")
        want_summary = False
    if reuse:  # reaproveita o que já existe; só a IA e o documento são refeitos
        want_transcribe = want_frames = want_compress = False

    plan = []
    if want_transcribe:
        plan += [("audio", "Extraindo áudio", 6), ("transcribe", "Transcrevendo", 55)]
    if want_frames:
        plan.append(("frames", "Extraindo quadros", 9))
    if want_compress:
        plan.append(("compress", "Convertendo para mp4", 22))
    if want_summary:
        plan.append(("summary", "Gerando resumo", 6))
        if meta["has_video"]:
            plan.append(("shots", "Tirando os prints dos passos", 4))
    plan.append(("docs", "Montando documento", 2))
    prog = Progress(video_id, plan)

    segments: list[dict] = []
    language = ""
    frames: list[dict] = []
    writing = brandmod.load()["writing"]
    vocab = transcribe.vocab_prompt(writing.get("vocabulary", ""), row["name"])
    if reuse:
        tj = json.loads((vdir / "transcript.json").read_text(encoding="utf-8"))
        segments, language = tj.get("segments", []), tj.get("language", "")
        if segments:
            before = transcribe.lang_code(language)
            segments, language = transcribe.clean(segments, language)
            audio = vdir / "audio.mp3"
            if before and before != transcribe.lang_code(language) and audio.exists():
                # Transcrições antigas tiravam o idioma dos primeiros 10 min; se ele estava errado,
                # esse trecho foi transcrito no idioma errado. Refaz só ele.
                try:
                    segments = transcribe.redo_window(audio, segments, 0, 600, language, vocab)
                    segments, language = transcribe.clean(segments, language)
                except Exception as e:  # noqa: BLE001
                    warnings.append(f"Não consegui refazer o começo da transcrição: {str(e)[:200]}")
        if (vdir / "frames.json").exists():
            frames = json.loads((vdir / "frames.json").read_text(encoding="utf-8"))

    if want_transcribe:
        prog.start("audio")
        audio = vdir / "audio.mp3"
        run_ffmpeg(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "48k", str(audio)],
                   duration, prog.frac)
        prog.finish_step()

        prog.start("transcribe")
        try:
            segments, language = transcribe.transcribe(
                audio, duration, opts.get("language", "auto"), opts.get("whisper_model", ""), prog.frac, vocab)
        except MediaError as e:
            warnings.append(f"Transcrição falhou: {e}")
        prog.finish_step()
        if segments:
            segments, language = transcribe.clean(segments, language)
        if not segments and not warnings:
            warnings.append("Nenhuma fala foi detectada no áudio.")

    if want_frames:
        prog.start("frames")
        frames = _extract_frames(src, vdir, duration, int(opts.get("frames_max", 60)), prog.frac)
        prog.finish_step()

    if want_compress:
        prog.start("compress")
        height = int(opts.get("compress_height", 720))
        vf = ["-vf", f"scale=-2:'min({height},ih)'"] if height > 0 else []
        run_ffmpeg(["-i", str(src), *vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
                    str(vdir / "compressed.mp4")], duration, prog.frac)
        prog.finish_step()

    summary = ""
    report: dict | None = None
    if want_summary:
        prog.start("summary")
        if segments:
            try:
                report = summarize.generate(row["name"], duration, segments, opts.get("context", ""),
                                            opts.get("doc_type", "geral"), writing, prog.frac)
                summary = summarize.to_markdown(report)
                (vdir / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
            except Exception as e:  # noqa: BLE001
                if previous_report:
                    report = previous_report
                    summary = summarize.to_markdown(report)
                    (vdir / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
                    warnings.append(f"Não consegui refazer o resumo ({str(e)[:160]}); mantive o anterior.")
                else:
                    warnings.append(f"Resumo falhou: {type(e).__name__}: {str(e)[:240]}")
        else:
            warnings.append("Resumo não gerado: não há transcrição para resumir.")
        prog.finish_step()
        if meta["has_video"]:
            prog.start("shots")
            if report:
                video = src if src is not None else (vdir / "compressed.mp4" if (vdir / "compressed.mp4").exists() else None)
                try:
                    shots.step_shots(report, vdir, video, frames, duration, prog.frac)
                    (vdir / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
                except Exception as e:  # noqa: BLE001 - sem prints o documento ainda sai
                    log.warning("prints dos passos falharam em %s: %s", video_id, e)
                    warnings.append("Não consegui tirar os prints dos passos.")
            prog.finish_step()

    prog.start("docs")
    _write_documents(vdir, row["name"], meta, language, segments, frames, summary, warnings, report)
    warnings += render.build_documents(vdir, row["name"], meta, language, segments, frames, summary, list(warnings),
                                       report=report)
    db.index_for_search(video_id, row["name"], summary + "\n" + " ".join(s["text"] for s in segments))
    prog.finish_step()

    # O áudio, a transcrição e os quadros ficam guardados, então o original não é mais preciso
    # para refazer o resumo ou o documento.
    if opts.get("delete_original") and src is not None and can_drop_original(vdir):
        src.unlink(missing_ok=True)

    db.update(video_id, status="done", step="", progress=1.0, language=language, summary=summary,
              warning=" ".join(warnings), finished_at=db.now())


def _extract_frames(src: Path, vdir: Path, duration: float, max_frames: int, on_progress) -> list[dict]:
    max_frames = max(1, min(max_frames, 200))
    interval = max(5.0, round(duration / max_frames, 1)) if duration > 0 else 5.0
    fdir = vdir / "frames"
    fdir.mkdir(exist_ok=True)
    run_ffmpeg(["-i", str(src), "-an", "-vf", f"fps=1/{interval},scale=640:-2", "-q:v", "5",
                "-frames:v", str(max_frames), str(fdir / "f_%04d.jpg")], duration, on_progress)
    files = sorted(fdir.glob("f_*.jpg"))
    frames = [{"file": f"frames/{p.name}", "t": round(i * interval, 1)} for i, p in enumerate(files)]
    (vdir / "frames.json").write_text(json.dumps(frames), encoding="utf-8")
    return frames


def _write_documents(vdir: Path, name: str, meta: dict, language: str, segments: list[dict],
                     frames: list[dict], summary: str, warnings: list[str], report: dict | None = None) -> None:
    (vdir / "transcript.json").write_text(
        json.dumps({"language": language, "segments": segments}, ensure_ascii=False), encoding="utf-8")
    (vdir / "transcript.txt").write_text(
        "\n".join(f"[{fmt_time(s['start'])}] {s['text']}" for s in segments), encoding="utf-8")
    srt = []
    for i, s in enumerate(segments, 1):
        srt.append(f"{i}\n{fmt_time(s['start'], True)} --> {fmt_time(s['end'], True)}\n{s['text']}\n")
    (vdir / "transcript.srt").write_text("\n".join(srt), encoding="utf-8")
    if summary:
        (vdir / "summary.md").write_text(summary, encoding="utf-8")

    res = f"{meta['width']}x{meta['height']}" if meta["has_video"] else "somente áudio"
    lines = [f"# {name}", "", "| | |", "|---|---|",
             f"| Duração | {fmt_time(meta['duration'])} |",
             f"| Formato | {meta['container']} |",
             f"| Resolução | {res} |"]
    if meta["has_video"]:
        lines.append(f"| FPS | {meta['fps']} |")
    if language:
        lines.append(f"| Idioma | {language} |")
    if meta["creation_time"]:
        lines.append(f"| Gravado em | {meta['creation_time']} |")
    lines.append("")
    if warnings:
        lines += ["> **Avisos:** " + " ".join(warnings), ""]
    if summary:
        lines += [summary, ""]
    if report:
        lines += ["_A transcrição completa está em transcript.txt._", ""]
    else:
        if segments:
            lines += ["## Transcrição", ""] + [f"- **[{fmt_time(s['start'])}]** {s['text']}" for s in segments] + [""]
        if frames:
            lines += ["## Quadros", ""] + [f"- [{fmt_time(f['t'])}]({f['file']})" for f in frames] + [""]
    (vdir / "documento.md").write_text("\n".join(lines), encoding="utf-8")

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

from . import brand as brandmod
from . import actions, attach, config, db, doczin, pipeline, render, summarize, transcribe

log = logging.getLogger("docrec")
logging.basicConfig(level=logging.INFO)
for _noisy in ("weasyprint", "weasyprint.progress", "httpx", "fontTools"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
_stop = threading.Event()


def _claim_next():
    with db.conn() as c:
        row = c.execute("SELECT id FROM videos WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
        if not row:
            return None
        cur = c.execute("UPDATE videos SET status='processing', step='Na fila', progress=0 "
                        "WHERE id=? AND status='queued'", (row["id"],))
        return row["id"] if cur.rowcount else None


def _worker():
    while not _stop.is_set():
        try:
            vid = _claim_next()
        except Exception:  # noqa: BLE001
            log.exception("Erro ao pegar próximo da fila")
            vid = None
        if vid is None:
            _stop.wait(2.0)
            continue
        pipeline.process(vid)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    if not config.APP_PASSWORD:
        log.warning("APP_PASSWORD não definido: qualquer pessoa com o link pode usar o app.")
    _stop.clear()
    for _i in range(config.WORKERS):
        threading.Thread(target=_worker, daemon=True).start()
    yield
    _stop.set()


app = FastAPI(title="DocRec", lifespan=lifespan)


SESSION_COOKIE = "docrec_session"
SESSION_MAX_AGE = 30 * 24 * 3600
PUBLIC_PATHS = {"/healthz", "/login", "/logout"}


def _session_token() -> str:
    """Derivado da senha: trocar APP_PASSWORD desconecta todo mundo."""
    return hmac.new(config.APP_PASSWORD.encode(), b"docrec-session-v1", hashlib.sha256).hexdigest()


def _authorized(request: Request) -> bool:
    cookie = request.cookies.get(SESSION_COOKIE, "")
    if cookie and secrets.compare_digest(cookie.encode(), _session_token().encode()):
        return True
    header = request.headers.get("authorization", "")  # HTTP Basic continua valendo para scripts
    if header.lower().startswith("basic "):
        try:
            _, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
            return secrets.compare_digest(password.encode(), config.APP_PASSWORD.encode())
        except Exception:  # noqa: BLE001
            return False
    return False


@app.middleware("http")
async def no_stale_pages(request: Request, call_next):
    # A página, o CSS e o JS mudam a cada publicação: o navegador sempre confere se há versão nova.
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith((".html", ".css", ".js")):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if not config.APP_PASSWORD or path in PUBLIC_PATHS or path.startswith("/doczin.svg") or path == "/assets/libercon.png" or _authorized(request):
        return await call_next(request)
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        return RedirectResponse("/login", status_code=303)
    return JSONResponse({"detail": "Entre com a senha do DocRec."}, status_code=401)


def _login_page(error: str = "") -> HTMLResponse:
    msg = f'<p class="err" role="alert">{error}</p>' if error else ""
    return HTMLResponse(LOGIN_HTML.replace("{{msg}}", msg), status_code=401 if error else 200)


LOGIN_HTML = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Entrar no DocRec</title>
<link rel="icon" type="image/svg+xml" href="/doczin.svg?state=happy&color=084975"><meta name="theme-color" content="#f2f4f7">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap">
<style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f2f4f7;color:#0a2238;
font:15px/1.5 "DM Sans",system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding:24px}
form{width:100%;max-width:360px;background:#fff;border:2px solid #0a2238;border-radius:6px;padding:32px;box-shadow:6px 6px 0 #0a2238}
img{display:block;margin:0 0 14px}h1{margin:0 0 4px;font:700 24px/1.1 "Space Grotesk",sans-serif;letter-spacing:-.03em}p{margin:0 0 20px;color:#4b4b46}
label{display:block;font-weight:600;margin-bottom:6px}
input{width:100%;padding:10px 12px;border-radius:4px;border:2px solid #0a2238;background:#fff;color:#0a2238;font:inherit;font-size:15px}
input:focus{outline:none;box-shadow:3px 3px 0 #9fc0e0}
button{margin-top:16px;width:100%;padding:11px;border:2px solid #0a2238;border-radius:4px;background:#084975;color:#fff;font:inherit;font-weight:700;cursor:pointer;transition:transform .1s,box-shadow .1s}
button:hover{background:#e02926;color:#fff;transform:translate(-2px,-2px);box-shadow:3px 3px 0 #0a2238}.err{color:#c4121f;margin:12px 0 0;font-weight:600}
</style></head><body>
<form method="post" action="/login">
<img src="/assets/libercon.png" height="26" alt="Libercon" style="height:26px;width:auto;margin-bottom:22px"><img src="/doczin.svg?state=happy&color=084975&size=56" width="56" height="56" alt="Doczin">
<h1>Entrar no DocRec</h1><p>Digite a senha da sua empresa.</p>
<label for="password">Senha</label>
<input id="password" name="password" type="password" autocomplete="current-password" required autofocus>
<button type="submit">Entrar</button>{{msg}}
</form></body></html>"""


@app.get("/login")
def login_form(request: Request):
    if not config.APP_PASSWORD or _authorized(request):
        return RedirectResponse("/", status_code=303)
    return _login_page()


@app.post("/login")
async def login_submit(request: Request):
    form = await request.form()
    password = str(form.get("password", ""))
    if not config.APP_PASSWORD or secrets.compare_digest(password.encode(), config.APP_PASSWORD.encode()):
        resp = RedirectResponse("/", status_code=303)
        if config.APP_PASSWORD:
            secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
            resp.set_cookie(SESSION_COOKIE, _session_token(), max_age=SESSION_MAX_AGE, httponly=True,
                            secure=secure, samesite="lax")
        return resp
    await asyncio.sleep(1.0)  # freia tentativas em sequência
    return _login_page("Senha incorreta. Tente de novo.")


@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(SESSION_COOKIE)
    return resp


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/api/config")
def get_config():
    tr = transcribe.available()
    free = shutil.disk_usage(config.DATA_DIR).free
    return {"transcribe": tr, "summary": summarize.available(), "summary_by": summarize.describe(), "chunk_size": config.CHUNK_SIZE,
            "free_bytes": free, "protected": bool(config.APP_PASSWORD),
            "whisper_model": config.WHISPER_MODEL}


# ---------------------------------------------------------------- upload em pedaços

DEFAULT_OPTIONS = {"transcribe": True, "language": "auto", "whisper_model": "", "frames": True,
                   "frames_max": 60, "compress": False, "compress_height": 720, "summary": True,
                   "delete_original": False, "context": "", "doc_type": "geral", "reuse_transcript": False}


def _clean_options(raw: dict) -> dict:
    o = {**DEFAULT_OPTIONS, **{k: v for k, v in (raw or {}).items() if k in DEFAULT_OPTIONS}}
    for k in ("transcribe", "frames", "compress", "summary", "delete_original", "reuse_transcript"):
        o[k] = bool(o[k])
    o["language"] = o["language"] if re.fullmatch(r"auto|[a-z]{2,3}", str(o["language"])) else "auto"
    o["whisper_model"] = o["whisper_model"] if o["whisper_model"] in ("", "tiny", "base", "small", "medium") else ""
    o["frames_max"] = max(1, min(int(o["frames_max"] or 60), 200))
    o["context"] = str(o["context"] or "")[:2000]
    o["doc_type"] = o["doc_type"] if o["doc_type"] in ("geral", "aula", "reuniao", "treinamento") else "geral"
    o["compress_height"] = int(o["compress_height"]) if int(o["compress_height"] or 0) in (0, 480, 720, 1080) else 720
    return o


class InitUpload(BaseModel):
    name: str
    size: int
    options: dict = {}


def _chunk_count(size: int) -> int:
    return max(1, math.ceil(size / config.CHUNK_SIZE))


@app.post("/api/uploads")
def init_upload(body: InitUpload):
    if body.size <= 0:
        raise HTTPException(400, "Arquivo vazio.")
    free = shutil.disk_usage(config.DATA_DIR).free
    if body.size + config.MIN_FREE_BYTES > free:
        raise HTTPException(507, "Sem espaço no servidor para este arquivo.")
    vid = uuid.uuid4().hex[:12]
    name = Path(body.name).name[:200] or "video"
    ext = re.sub(r"[^a-z0-9]", "", Path(name).suffix.lower())[:6]
    vdir = pipeline.video_dir(vid)
    vdir.mkdir(parents=True)
    with (vdir / f"original.{ext or 'bin'}.part").open("wb") as f:
        f.truncate(body.size)
    db.run("INSERT INTO videos(id,name,size,status,options,created_at) VALUES (?,?,?,?,?,?)",
           (vid, name, body.size, "uploading", json.dumps(_clean_options(body.options)), db.now()))
    return {"id": vid, "chunks": _chunk_count(body.size), "chunk_size": config.CHUNK_SIZE}


def _part_file(vid: str) -> Path:
    parts = list(pipeline.video_dir(vid).glob("original.*.part"))
    if not parts:
        raise HTTPException(404, "Upload não encontrado.")
    return parts[0]


def _write_chunk(path: Path, offset: int, data: bytes) -> None:
    with path.open("r+b") as f:
        f.seek(offset)
        f.write(data)


@app.get("/api/uploads/{vid}")
def upload_status(vid: str):
    row = db.one("SELECT size, status FROM videos WHERE id=?", (vid,))
    if not row:
        raise HTTPException(404, "Upload não encontrado.")
    got = [r["idx"] for r in db.many("SELECT idx FROM chunks WHERE video_id=?", (vid,))]
    return {"received": got, "chunks": _chunk_count(row["size"]), "status": row["status"]}


@app.put("/api/uploads/{vid}/chunk/{index}")
async def upload_chunk(vid: str, index: int, request: Request):
    row = db.one("SELECT size, status FROM videos WHERE id=?", (vid,))
    if not row or row["status"] != "uploading":
        raise HTTPException(404, "Upload não encontrado ou já finalizado.")
    total = _chunk_count(row["size"])
    if not 0 <= index < total:
        raise HTTPException(400, "Pedaço fora do intervalo.")
    data = await request.body()
    expected = min(config.CHUNK_SIZE, row["size"] - index * config.CHUNK_SIZE)
    if len(data) != expected:
        raise HTTPException(400, f"Tamanho do pedaço inválido (esperado {expected}, veio {len(data)}).")
    await run_in_threadpool(_write_chunk, _part_file(vid), index * config.CHUNK_SIZE, data)
    db.run("INSERT OR IGNORE INTO chunks(video_id, idx) VALUES (?,?)", (vid, index))
    return {"ok": True}


@app.post("/api/uploads/{vid}/complete")
def complete_upload(vid: str):
    row = db.one("SELECT size, status FROM videos WHERE id=?", (vid,))
    if not row or row["status"] != "uploading":
        raise HTTPException(404, "Upload não encontrado ou já finalizado.")
    got = db.one("SELECT COUNT(*) AS n FROM chunks WHERE video_id=?", (vid,))["n"]
    if got != _chunk_count(row["size"]):
        raise HTTPException(409, f"Faltam pedaços ({got}/{_chunk_count(row['size'])}).")
    part = _part_file(vid)
    part.rename(part.with_suffix(""))  # original.mp4.part -> original.mp4
    db.run("DELETE FROM chunks WHERE video_id=?", (vid,))
    db.update(vid, status="queued", step="Na fila")
    return {"ok": True}


# ---------------------------------------------------------------- biblioteca

def _summary_row(r) -> dict:
    return {"id": r["id"], "name": r["name"], "size": r["size"], "status": r["status"], "step": r["step"],
            "progress": r["progress"], "error": r["error"], "warning": r["warning"],
            "duration": json.loads(r["meta"]).get("duration", 0), "language": r["language"],
            "created_at": r["created_at"], "has_summary": bool(r["summary"])}


@app.get("/api/videos")
def list_videos(q: str = ""):
    q = q.strip()
    if q:
        fq = db.fts_query(q)
        if not fq:
            return []
        rows = db.many(
            "SELECT v.*, snippet(search, 2, '[[', ']]', '…', 14) AS snip FROM search "
            "JOIN videos v ON v.id = search.video_id WHERE search MATCH ? ORDER BY bm25(search) LIMIT 100", (fq,))
        return [{**_summary_row(r), "snippet": r["snip"]} for r in rows]
    rows = db.many("SELECT * FROM videos WHERE status!='uploading' ORDER BY created_at DESC")
    return [_summary_row(r) for r in rows]


@app.get("/api/videos/{vid}")
def video_detail(vid: str):
    r = db.one("SELECT * FROM videos WHERE id=?", (vid,))
    if not r:
        raise HTTPException(404, "Vídeo não encontrado.")
    vdir = pipeline.video_dir(vid)
    original = pipeline.original_file(vid)
    compressed = vdir / "compressed.mp4"
    playable = None
    if compressed.exists():
        playable = "compressed.mp4"
    elif original and original.suffix.lower() in config.BROWSER_PLAYABLE:
        playable = original.name
    elif (vdir / "audio.mp3").exists():
        playable = "audio.mp3"  # sem mp4 (áudio em formato que o navegador não toca, ou original apagado)
    segments, frames = [], []
    if (vdir / "transcript.json").exists():
        segments = json.loads((vdir / "transcript.json").read_text(encoding="utf-8")).get("segments", [])
    if (vdir / "frames.json").exists():
        frames = json.loads((vdir / "frames.json").read_text(encoding="utf-8"))
    return {**_summary_row(r), "meta": json.loads(r["meta"]), "options": json.loads(r["options"]),
            "summary": r["summary"], "segments": segments, "frames": frames, "playable": playable,
            "original": original.name if original else None,
            "docs": {"pdf": (vdir / "documento.pdf").exists(), "html": (vdir / "documento.html").exists()},
            "compressed": compressed.name if compressed.exists() else None,
            "can_drop_original": bool(original) and pipeline.can_drop_original(vdir),
            "is_audio_only": playable == "audio.mp3" or not json.loads(r["meta"]).get("has_video", True)}


@app.post("/api/videos/{vid}/retry")
def retry(vid: str, body: dict | None = None):
    r = db.one("SELECT status, options FROM videos WHERE id=?", (vid,))
    if not r:
        raise HTTPException(404, "Vídeo não encontrado.")
    if r["status"] in ("uploading", "processing", "queued"):
        raise HTTPException(409, "Este vídeo ainda está em andamento.")
    opts = _clean_options({**json.loads(r["options"]), **((body or {}).get("options") or {})})
    vdir = pipeline.video_dir(vid)
    if pipeline.original_file(vid) is None and not (
            opts.get("reuse_transcript") and (vdir / "transcript.json").exists() and (vdir / "meta.json").exists()):
        raise HTTPException(409, "O arquivo original foi apagado. Dá para refazer só o resumo, mas não reprocessar tudo.")
    db.update(vid, status="queued", step="Na fila", progress=0, error="", options=json.dumps(opts))
    return {"ok": True}


@app.delete("/api/videos/{vid}/original")
def delete_original(vid: str):
    """Apaga só o vídeo original, mantendo áudio, transcrição, quadros e documentos."""
    r = db.one("SELECT status FROM videos WHERE id=?", (vid,))
    if not r:
        raise HTTPException(404, "Vídeo não encontrado.")
    if r["status"] != "done":
        raise HTTPException(409, "Só dá para apagar o original de um vídeo que já terminou.")
    src = pipeline.original_file(vid)
    if src is None:
        return {"ok": True, "freed": 0}
    if not pipeline.can_drop_original(pipeline.video_dir(vid)):
        raise HTTPException(409, "Este vídeo não tem transcrição nem mp4 guardados; sem o original não daria para refazer nada.")
    freed = src.stat().st_size
    src.unlink(missing_ok=True)
    return {"ok": True, "freed": freed}


@app.delete("/api/videos/{vid}")
def delete_video(vid: str):
    r = db.one("SELECT status FROM videos WHERE id=?", (vid,))
    if not r:
        raise HTTPException(404, "Vídeo não encontrado.")
    if r["status"] == "processing":
        raise HTTPException(409, "Está sendo processado agora. Espere terminar para apagar.")
    shutil.rmtree(pipeline.video_dir(vid), ignore_errors=True)
    db.run("DELETE FROM videos WHERE id=?", (vid,))
    db.run("DELETE FROM chunks WHERE video_id=?", (vid,))
    db.remove_from_search(vid)
    return {"ok": True}


# ---------------------------------------------------------------- arquivos e exportação

ALLOWED = re.compile(r"^(original\.[a-z0-9]+|compressed\.mp4|audio\.mp3|transcript\.(txt|srt|json)|"
                     r"summary\.md|documento\.(md|html|pdf)|meta\.json|frames/f_\d+\.jpg)$")


@app.get("/files/{vid}/{path:path}")
def get_file(vid: str, path: str, download: int = 0):
    if not ALLOWED.match(path):
        raise HTTPException(404, "Arquivo não encontrado.")
    full = (pipeline.video_dir(vid) / path).resolve()
    if not full.is_file() or pipeline.video_dir(vid).resolve() not in full.parents:
        raise HTTPException(404, "Arquivo não encontrado.")
    if download:
        r = db.one("SELECT name FROM videos WHERE id=?", (vid,))
        base = _safe(Path(r["name"]).stem if r else vid)
        return FileResponse(full, filename=f"{base}-{full.name}" if not path.startswith("original") else
                            (r["name"] if r else full.name), content_disposition_type="attachment")
    # Documento é refeito no mesmo endereço; sem isso o navegador mostra a versão antiga do cache.
    headers = {"Cache-Control": "no-cache"} if full.name.startswith("documento.") else None
    return FileResponse(full, headers=headers)


def _safe(name: str) -> str:
    return re.sub(r"[^\w.\- ]", "_", name, flags=re.UNICODE).strip() or "video"


def _add_video_to_zip(zf: zipfile.ZipFile, vid: str, prefix: str, frames: bool, video: bool) -> None:
    vdir = pipeline.video_dir(vid)
    for name in ("documento.pdf", "documento.html", "documento.md", "summary.md", "transcript.txt", "transcript.srt", "transcript.json", "meta.json"):
        if (vdir / name).exists():
            zf.write(vdir / name, f"{prefix}{name}")
    if frames and (vdir / "frames").exists():
        for p in sorted((vdir / "frames").glob("f_*.jpg")):
            zf.write(p, f"{prefix}frames/{p.name}")
    if video and (vdir / "compressed.mp4").exists():
        zf.write(vdir / "compressed.mp4", f"{prefix}compressed.mp4")


def _zip_response(build, filename: str) -> FileResponse:
    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    tmp.close()
    with zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_DEFLATED) as zf:
        build(zf)
    return FileResponse(tmp.name, filename=filename, media_type="application/zip",
                        background=BackgroundTask(os.unlink, tmp.name))


@app.get("/api/videos/{vid}/export.zip")
def export_one(vid: str, frames: int = 1, video: int = 0):
    r = db.one("SELECT name, status FROM videos WHERE id=?", (vid,))
    if not r or r["status"] != "done":
        raise HTTPException(404, "Vídeo não está pronto.")
    return _zip_response(lambda zf: _add_video_to_zip(zf, vid, "", bool(frames), bool(video)),
                         f"{_safe(Path(r['name']).stem)}-documentacao.zip")


@app.get("/api/export.zip")
def export_all(frames: int = 0, video: int = 0):
    rows = db.many("SELECT id, name FROM videos WHERE status='done' ORDER BY created_at")
    if not rows:
        raise HTTPException(404, "Nenhum vídeo documentado ainda.")

    def build(zf):
        used = set()
        for r in rows:
            base = _safe(Path(r["name"]).stem)
            folder, n = base, 2
            while folder in used:
                folder, n = f"{base}-{n}", n + 1
            used.add(folder)
            _add_video_to_zip(zf, r["id"], f"{folder}/", bool(frames), bool(video))
    return _zip_response(build, "documentacao-videos.zip")



# ---------------------------------------------------------------- estilo da empresa e Doczin

@app.get("/doczin.svg")
def doczin_svg(state: str = "happy", color: str = "084975", face: str = "ffffff", size: int = 0):
    body = doczin.svg(state, "#" + color.lstrip("#"), "#" + face.lstrip("#"), size or None)
    return Response(body, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/brand")
def get_brand():
    fonts = [{"key": k, "label": v[0]} for k, v in brandmod.FONT_CHOICES.items()]
    return {"brand": brandmod.load(), "fonts": fonts, "defaults": brandmod.clean({})}


@app.put("/api/brand")
def put_brand(body: dict):
    return {"brand": brandmod.save(body)}


@app.post("/api/brand/preview")
def brand_preview(body: dict):
    return HTMLResponse(render.preview_html(brandmod.clean(body)))


async def _upload_asset(request: Request, kind: str, filename: str, slot: str = ""):
    data = await request.body()
    try:
        return {"brand": await run_in_threadpool(brandmod.save_asset, kind, filename, data, slot)}
    except brandmod.BrandError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/brand/logo")
async def upload_logo(request: Request, filename: str):
    return await _upload_asset(request, "logo", filename)


@app.delete("/api/brand/logo")
def delete_logo():
    return {"brand": brandmod.remove_asset("logo")}


@app.post("/api/brand/font/{slot}")
async def upload_font(slot: str, request: Request, filename: str):
    if slot not in ("heading", "body"):
        raise HTTPException(404, "Campo de fonte inválido.")
    return await _upload_asset(request, "font", filename, slot)


@app.delete("/api/brand/font/{slot}")
def delete_font(slot: str):
    if slot not in ("heading", "body"):
        raise HTTPException(404, "Campo de fonte inválido.")
    return {"brand": brandmod.remove_asset("font", slot)}


@app.get("/brand-files/{name}")
def brand_file(name: str):
    if not re.fullmatch(r"logo\.[a-z]+|font-(heading|body)\.[a-z0-9]+", name) or not (brandmod.BRAND_DIR / name).is_file():
        raise HTTPException(404, "Arquivo não encontrado.")
    # sandbox: um SVG enviado como logo não pode rodar script se for aberto direto.
    return FileResponse(brandmod.BRAND_DIR / name, headers={"Content-Security-Policy": "sandbox", "Cache-Control": "no-cache"})


_rebuild = {"running": False, "done": 0, "total": 0, "failed": 0}
_rebuild_lock = threading.Lock()


def _rebuild_all(ids: list[str]) -> None:
    b = brandmod.load()
    for vid in ids:
        try:
            if render.rebuild_for_video(vid, b):
                _rebuild["failed"] += 1
        except Exception:  # noqa: BLE001
            log.exception("Falha ao refazer documentos de %s", vid)
            _rebuild["failed"] += 1
        _rebuild["done"] += 1
    _rebuild["running"] = False


@app.post("/api/documents/rebuild")
def rebuild_documents():
    with _rebuild_lock:
        if _rebuild["running"]:
            raise HTTPException(409, "Já existe uma reconstrução em andamento.")
        ids = [r["id"] for r in db.many("SELECT id FROM videos WHERE status='done' ORDER BY created_at")]
        _rebuild.update(running=bool(ids), done=0, total=len(ids), failed=0)
    if ids:
        threading.Thread(target=_rebuild_all, args=(ids,), daemon=True).start()
    return dict(_rebuild)


@app.get("/api/documents/rebuild")
def rebuild_status():
    return dict(_rebuild)


@app.post("/api/videos/{vid}/rebuild-docs")
def rebuild_one(vid: str):
    r = db.one("SELECT status FROM videos WHERE id=?", (vid,))
    if not r or r["status"] != "done":
        raise HTTPException(404, "Vídeo não está pronto.")
    problems = render.rebuild_for_video(vid)
    return {"ok": not problems, "problems": problems}


_doczin_lock = threading.Lock()


@app.get("/api/videos/{vid}/doczin")
def doczin_info(vid: str):
    return actions.info(vid)


@app.post("/api/videos/{vid}/doczin")
def doczin_action(vid: str, body: dict):
    """Ações fixas do Doczin sobre o documento."""
    action = str((body or {}).get("action", ""))
    if not _doczin_lock.acquire(timeout=1):
        raise HTTPException(409, "O Doczin já está ajustando um documento. Espere um pouco.")
    try:
        if action == "replace":
            out = actions.replace_term(vid, str(body.get("old", "")), str(body.get("new", "")))
        elif action == "replace_many":
            out = actions.replace_terms(vid, body.get("pairs") or [])
        elif action == "remove_section":
            out = actions.remove_section(vid, int(body.get("section", -1)))
        elif action == "redo_section":
            out = actions.redo_section(vid, int(body.get("section", -1)))
        elif action == "shorten":
            out = actions.shorten(vid)
        elif action == "undo":
            out = actions.undo(vid)
        else:
            raise HTTPException(400, "Ação desconhecida.")
    except actions.DoczinError as e:
        raise HTTPException(400, str(e))
    except summarize.LLMError as e:
        raise HTTPException(502, f"A IA não respondeu agora ({str(e)[:160]}). Nada foi mudado.")
    except (TypeError, ValueError):
        raise HTTPException(400, "Pedido inválido.")
    finally:
        _doczin_lock.release()
    return {**out, **actions.info(vid)}


@app.post("/api/doczin/attach")
async def doczin_attach(file: UploadFile = File(...)):
    """Lê um arquivo anexado na conversa e devolve o texto. O arquivo não fica salvo no servidor."""
    raw = await file.read(attach.MAX_BYTES + 1)
    try:
        return await run_in_threadpool(attach.read, file.filename or "arquivo", raw)
    except attach.AttachError as e:
        raise HTTPException(400, str(e))


@app.post("/api/videos/{vid}/doczin/chat")
def doczin_chat(vid: str, body: dict):
    """Conversa com o Doczin sobre um documento. Mudanças só voltam como proposta de ação."""
    history = (body or {}).get("messages") or []
    if not isinstance(history, list):
        raise HTTPException(400, "Pedido inválido.")
    try:
        return actions.chat(vid, history, attach.clean((body or {}).get("file")))
    except actions.DoczinError as e:
        raise HTTPException(400, str(e))
    except summarize.LLMError as e:
        raise HTTPException(502, f"O Doczin não conseguiu responder agora ({str(e)[:160]}).")


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

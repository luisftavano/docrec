"""Prints para o documento: a tela do sistema no momento de cada passo.

Gravações de reunião (Teams, Meet, Zoom) alternam entre a tela compartilhada e o quadro de quem fala
(fundo escuro com um círculo e uma inicial). Só a tela compartilhada serve como print de um passo, então
cada quadro recebe uma nota de "parece uma tela de sistema" e os quadros de pessoa ficam de fora.
A faixa escura com os participantes, ao lado da tela compartilhada, é cortada.
"""
import subprocess
from pathlib import Path

from PIL import Image, ImageFilter

SHOT_WIDTH = 1280
MAX_STEP_SHOTS = 60
# Tentativas em volta do horário do passo: a ação costuma aparecer logo depois de ser falada.
OFFSETS = (4, 10, 0, 18, -6, 30)


def screen_metrics(im: Image.Image) -> dict:
    g = im.convert("L").resize((160, 90))
    px = list(g.getdata())
    n = len(px)
    edges = list(g.filter(ImageFilter.FIND_EDGES).getdata())
    return {"dark": round(sum(p < 45 for p in px) / n, 3),
            "light": round(sum(p > 170 for p in px) / n, 3),
            "detail": round(sum(e > 40 for e in edges) / n, 3)}


def is_screen(im: Image.Image) -> bool:
    """True se o quadro parece uma tela de sistema (muito texto e linhas), não o quadro escuro de uma pessoa."""
    m = screen_metrics(im)
    return m["dark"] < 0.8 and (m["detail"] >= 0.06 or (m["light"] >= 0.3 and m["detail"] >= 0.03))


def screen_score(im: Image.Image) -> float:
    m = screen_metrics(im)
    return m["detail"] * 2 + m["light"] - m["dark"]


def _runs(flags: list[bool], gap: int) -> tuple[int, int] | None:
    best, start, last = None, None, None
    for i, f in enumerate(flags + [False] * (gap + 1)):
        if f:
            if start is None or (last is not None and i - last > gap + 1):
                if start is not None and (best is None or last - start > best[1] - best[0]):
                    best = (start, last)
                start = i
            last = i
    if start is not None and last is not None and (best is None or last - start > best[1] - best[0]):
        best = (start, last)
    return best


def crop_box(im: Image.Image) -> tuple[int, int, int, int] | None:
    """Recorte da tela compartilhada, sem a faixa escura dos participantes. None se não houver o que cortar."""
    w, h = im.size
    sw, sh = 320, 180
    g = im.convert("L").resize((sw, sh))
    px = g.load()
    cols = [sum(px[x, y] > 150 for y in range(sh)) / sh > 0.3 for x in range(sw)]
    xr = _runs(cols, 4)
    if not xr:
        return None
    x0, x1 = xr
    rows = [sum(px[x, y] > 150 for x in range(x0, x1 + 1)) / (x1 - x0 + 1) > 0.3 for y in range(sh)]
    yr = _runs(rows, 4)
    if not yr:
        return None
    y0, y1 = yr
    area = (x1 - x0 + 1) * (y1 - y0 + 1) / (sw * sh)
    if area < 0.25 or area > 0.92:
        return None
    pad = 2
    return (max(0, (x0 - pad) * w // sw), max(0, (y0 - pad) * h // sh),
            min(w, (x1 + 1 + pad) * w // sw), min(h, (y1 + 1 + pad) * h // sh))


def tidy(im: Image.Image) -> Image.Image:
    box = crop_box(im)
    return im.crop(box) if box else im


def _grab(src: Path, t: float, out: Path) -> Image.Image | None:
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(src),
         "-frames:v", "1", "-vf", f"scale='min({SHOT_WIDTH},iw)':-2", "-q:v", "3", str(out)],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0 or not out.exists():
        return None
    try:
        with Image.open(out) as im:
            return im.convert("RGB")
    except OSError:
        return None


def _thumb(im: Image.Image) -> list[int]:
    return list(im.convert("L").resize((32, 18)).getdata())


def _same(a: list[int] | None, b: list[int]) -> bool:
    return a is not None and sum(abs(x - y) for x, y in zip(a, b)) / len(b) < 5.0


def step_shots(report: dict, vdir: Path, src: Path | None, pool: list[dict], duration: float,
               on_progress=None, only: list[dict] | None = None, prefix: str = "s") -> int:
    """Para cada passo do relatório, guarda em steps/ o print da tela no horário do passo.

    Com o vídeo à mão, tira o quadro exato (em boa resolução); sem ele, usa os quadros já extraídos.
    Anota em cada passo "img" (arquivo relativo) e "img_t". Devolve quantos prints foram feitos.
    """
    sdir = vdir / "steps"
    sdir.mkdir(exist_ok=True)
    if only is None:  # documento inteiro: refaz todos os prints
        for old in sdir.glob("*.jpg"):
            old.unlink()
        steps = [p for s in report.get("secoes", []) for p in s.get("passos", []) if isinstance(p, dict)]
    else:  # só alguns passos (ex.: uma seção refeita); os prints das outras seções ficam
        steps = [p for p in only if isinstance(p, dict)]
    for p in steps:
        p.pop("img", None)
        p.pop("img_t", None)
    timed = [p for p in steps if p.get("inicio") is not None]
    if not timed:
        return 0
    if len(timed) > MAX_STEP_SHOTS:  # muitos passos: espalha os prints pelo vídeo todo
        idx = {round(i * (len(timed) - 1) / (MAX_STEP_SHOTS - 1)) for i in range(MAX_STEP_SHOTS)}
        timed = [p for i, p in enumerate(timed) if i in idx]
    pool_ok: list[dict] | None = None
    made, last = 0, None
    tmp = sdir / "_tmp.jpg"
    for i, p in enumerate(timed, 1):
        t0 = float(p["inicio"])
        chosen = None
        if src is not None:
            for off in OFFSETS:
                t = t0 + off
                if t < 0 or (duration and t > duration - 0.5):
                    continue
                im = _grab(src, t, tmp)
                if im is not None and is_screen(im):
                    chosen = (tidy(im), t)
                    break
        else:
            if pool_ok is None:
                pool_ok = []
                for f in pool:
                    try:
                        with Image.open(vdir / f["file"]) as im:
                            if is_screen(im):
                                pool_ok.append(f)
                    except OSError:
                        continue
            near = [f for f in pool_ok if t0 - 10 <= f["t"] <= t0 + 60]
            if near:
                f = min(near, key=lambda f: abs(f["t"] - (t0 + 5)))
                with Image.open(vdir / f["file"]) as im:
                    chosen = (tidy(im.convert("RGB")), f["t"])
        if chosen:
            im, t = chosen
            th = _thumb(im)
            if not _same(last, th):  # mesma tela do passo anterior: não repete o print
                name = f"steps/{prefix}_{made + 1:03d}.jpg"
                im.save(vdir / name, "JPEG", quality=80)
                p["img"], p["img_t"] = name, round(t, 1)
                made += 1
                last = th
        if on_progress:
            on_progress(i / len(timed))
    tmp.unlink(missing_ok=True)
    return made

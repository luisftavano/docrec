"""Perfil de estilo da empresa: logo, paleta, fontes, layout do documento e tom de escrita."""
import copy
import json
import re
from pathlib import Path

from . import config

BRAND_DIR = config.DATA_DIR / "brand"
BRAND_JSON = BRAND_DIR / "brand.json"

# Fontes instaladas na imagem Docker (saem certas no PDF). google = nome para o link do Google Fonts no HTML.
FONT_CHOICES = {
    "Inter": ("Inter", "'Inter', 'Helvetica Neue', Arial, sans-serif", "Inter"),
    "Roboto": ("Roboto", "'Roboto', Arial, sans-serif", "Roboto"),
    "Open Sans": ("Open Sans", "'Open Sans', Arial, sans-serif", "Open Sans"),
    "Montserrat": ("Montserrat", "'Montserrat', Arial, sans-serif", "Montserrat"),
    "Lato": ("Lato", "'Lato', Arial, sans-serif", "Lato"),
    "Arial": ("Arial", "Arial, 'Liberation Sans', Helvetica, sans-serif", None),
    "Calibri": ("Calibri", "Calibri, 'Carlito', sans-serif", None),
    "Times New Roman": ("Times New Roman", "'Times New Roman', 'Liberation Serif', serif", None),
    "Cambria": ("Cambria", "Cambria, 'Caladea', serif", None),
    "Georgia": ("Georgia", "Georgia, 'DejaVu Serif', serif", None),
}

DEFAULT = {
    "company": "",
    "logo": None,
    "colors": {"primary": "#0f4876", "secondary": "#0a2238", "accent": "#e2211c",
               "background": "#ffffff", "text": "#1d2330", "muted": "#5b6b7c"},
    "fonts": {"heading": {"source": "system", "family": "Inter", "file": None},
              "body": {"source": "system", "family": "Inter", "file": None}},
    "layout": {"page": "A4", "cover": True, "doczin": True, "footer": "", "frames_per_row": 3,
               "show": {"metadata": True, "summary": True, "transcript": False, "frames": True}},
    "writing": {"language": "pt-BR", "tone": "neutro", "detail": "medio",
                "sections": {"resumo": True, "topicos": True, "decisoes": True, "termos": True},
                "instructions": "", "vocabulary": ""},
}

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
LOGO_EXT = {".png", ".jpg", ".jpeg", ".svg", ".webp"}
FONT_EXT = {".ttf", ".otf", ".woff", ".woff2"}
MAX_LOGO = 5 * 1024 * 1024
MAX_FONT = 15 * 1024 * 1024


class BrandError(ValueError):
    pass


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _merge(out[k], v)
        elif k in out:
            out[k] = v
    return out


def clean(raw: dict) -> dict:
    """Valida e normaliza um perfil vindo do navegador."""
    b = _merge(DEFAULT, raw if isinstance(raw, dict) else {})
    b["company"] = str(b["company"] or "")[:120].strip()
    for k, v in b["colors"].items():
        if not isinstance(v, str) or not HEX.match(v):
            b["colors"][k] = DEFAULT["colors"][k]
        else:
            b["colors"][k] = v.lower()
    for slot in ("heading", "body"):
        f = b["fonts"][slot]
        if f.get("source") == "upload" and f.get("file") and (BRAND_DIR / str(f["file"])).is_file():
            f["family"] = f.get("family") or "Fonte da empresa"
        else:
            f["source"], f["file"] = "system", None
            if f.get("family") not in FONT_CHOICES:
                f["family"] = "Inter"
    lay = b["layout"]
    lay["page"] = lay["page"] if lay["page"] in ("A4", "Letter") else "A4"
    lay["cover"], lay["doczin"] = bool(lay["cover"]), bool(lay["doczin"])
    lay["footer"] = str(lay["footer"] or "")[:200].replace("\n", " ").strip()
    try:
        lay["frames_per_row"] = max(2, min(4, int(lay["frames_per_row"])))
    except (TypeError, ValueError):
        lay["frames_per_row"] = 3
    lay["show"] = {k: bool(lay["show"].get(k, True)) for k in DEFAULT["layout"]["show"]}
    w = b["writing"]
    w["language"] = w["language"] if w["language"] in ("pt-BR", "en", "es") else "pt-BR"
    w["tone"] = w["tone"] if w["tone"] in ("formal", "neutro", "descontraido") else "neutro"
    w["detail"] = w["detail"] if w["detail"] in ("curto", "medio", "detalhado") else "medio"
    w["sections"] = {k: bool(w["sections"].get(k, True)) for k in DEFAULT["writing"]["sections"]}
    if not any(w["sections"].values()):
        w["sections"]["resumo"] = True
    w["instructions"] = str(w["instructions"] or "")[:1500].strip()
    w["vocabulary"] = str(w.get("vocabulary") or "")[:600].strip()
    logo = b.get("logo")
    b["logo"] = logo if logo and (BRAND_DIR / str(logo)).is_file() else None
    return b


def load() -> dict:
    try:
        return clean(json.loads(BRAND_JSON.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return clean({})


def save(brand: dict) -> dict:
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    b = clean(brand)
    BRAND_JSON.write_text(json.dumps(b, ensure_ascii=False, indent=2), encoding="utf-8")
    return b


def _magic_ok(kind: str, ext: str, data: bytes) -> bool:
    if kind == "logo":
        if ext == ".png":
            return data[:8] == b"\x89PNG\r\n\x1a\n"
        if ext in (".jpg", ".jpeg"):
            return data[:3] == b"\xff\xd8\xff"
        if ext == ".webp":
            return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
        return b"<svg" in data[:2000].lower()
    return data[:4] in (b"wOFF", b"wOF2", b"\x00\x01\x00\x00", b"OTTO", b"true")


def save_asset(kind: str, filename: str, data: bytes, slot: str = "") -> dict:
    ext = Path(filename).suffix.lower()
    if kind == "logo":
        if ext not in LOGO_EXT:
            raise BrandError("Logo precisa ser PNG, JPG, SVG ou WEBP.")
        if len(data) > MAX_LOGO:
            raise BrandError("Logo grande demais (máximo 5 MB).")
    else:
        if ext not in FONT_EXT:
            raise BrandError("Fonte precisa ser .ttf, .otf, .woff ou .woff2.")
        if len(data) > MAX_FONT:
            raise BrandError("Arquivo de fonte grande demais (máximo 15 MB).")
    if not _magic_ok(kind, ext, data):
        raise BrandError("O conteúdo do arquivo não bate com a extensão.")
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    current = load()
    if kind == "logo":
        _remove(current.get("logo"))
        name = f"logo{ext}"
        (BRAND_DIR / name).write_bytes(data)
        current["logo"] = name
    else:
        _remove(current["fonts"][slot].get("file"))
        name = f"font-{slot}{ext}"
        (BRAND_DIR / name).write_bytes(data)
        current["fonts"][slot] = {"source": "upload", "family": Path(filename).stem[:60], "file": name}
    return save(current)


def remove_asset(kind: str, slot: str = "") -> dict:
    current = load()
    if kind == "logo":
        _remove(current.get("logo"))
        current["logo"] = None
    else:
        _remove(current["fonts"][slot].get("file"))
        current["fonts"][slot] = {"source": "system", "family": "Inter", "file": None}
    return save(current)


def _remove(name) -> None:
    if name:
        (BRAND_DIR / str(name)).unlink(missing_ok=True)

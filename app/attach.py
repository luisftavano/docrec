"""Arquivo anexado na conversa com o Doczin.

O servidor só lê o arquivo e devolve o texto (ou a imagem reduzida). Nada fica salvo:
o navegador guarda o anexo enquanto a conversa estiver aberta e manda junto a cada pergunta.
"""
import base64
import io
import re
import zipfile
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024        # 10 MB por arquivo
MAX_CHARS = 40000                   # texto que vai para a IA
IMAGE_SIDE = 1568                   # lado maior da imagem enviada

TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".log"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
ACCEPT = sorted(TEXT_EXT | IMAGE_EXT | {".pdf", ".docx"})


class AttachError(Exception):
    pass


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _pdf_text(raw: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as e:  # pragma: no cover
        raise AttachError("Este servidor ainda não lê PDF.") from e
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                raise AttachError("Este PDF tem senha. Mande uma cópia sem senha.")
        parts = []
        for i, page in enumerate(reader.pages):
            t = (page.extract_text() or "").strip()
            if t:
                parts.append(f"[página {i + 1}]\n{t}")
            if sum(len(p) for p in parts) > MAX_CHARS * 1.2:
                break
        return "\n\n".join(parts)
    except AttachError:
        raise
    except Exception as e:
        raise AttachError("Não consegui abrir este PDF.") from e


def _docx_text(raw: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError) as e:
        raise AttachError("Não consegui abrir este arquivo do Word. Salve como .docx e tente de novo.") from e
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    for a, b in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'")):
        text = text.replace(a, b)
    return re.sub(r"\n{3,}", "\n\n", text)


def _image(raw: bytes) -> dict:
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(raw))
        im = ImageOps.exif_transpose(im)
        im.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
        if im.mode not in ("RGB", "L"):
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
            im = bg
        out = io.BytesIO()
        im.convert("RGB").save(out, "JPEG", quality=85)
    except Exception as e:
        raise AttachError("Não consegui abrir esta imagem.") from e
    return {"kind": "image", "media_type": "image/jpeg", "data": base64.b64encode(out.getvalue()).decode()}


def read(name: str, raw: bytes) -> dict:
    """Lê o arquivo e devolve {name, kind, size, text | media_type+data, cut}."""
    name = Path(name or "arquivo").name[:120]
    ext = Path(name).suffix.lower()
    if not raw:
        raise AttachError("O arquivo está vazio.")
    if len(raw) > MAX_BYTES:
        raise AttachError("O arquivo passa de 10 MB. Mande um menor ou só a parte que importa.")
    base = {"name": name, "size": len(raw)}
    if ext in IMAGE_EXT:
        return {**base, **_image(raw), "cut": False}
    if ext == ".pdf":
        text = _pdf_text(raw)
        if not text.strip():
            raise AttachError("Este PDF não tem texto (parece digitalizado). Mande uma foto ou print da página.")
    elif ext == ".docx":
        text = _docx_text(raw)
    elif ext in TEXT_EXT:
        text = _decode(raw)
    elif ext == ".doc":
        raise AttachError("Arquivos .doc antigos não abrem aqui. Salve como .docx ou PDF.")
    else:
        raise AttachError("Esse tipo de arquivo não abre aqui. Use PDF, Word (.docx), texto ou imagem.")
    text = text.strip()
    if not text:
        raise AttachError("Não achei texto neste arquivo.")
    cut = len(text) > MAX_CHARS
    return {**base, "kind": "text", "text": text[:MAX_CHARS], "cut": cut}


def clean(file) -> dict | None:
    """Confere o anexo que volta do navegador junto com a pergunta."""
    if not isinstance(file, dict):
        return None
    name = Path(str(file.get("name") or "arquivo")).name[:120]
    if file.get("kind") == "text":
        text = str(file.get("text") or "")[:MAX_CHARS]
        return {"name": name, "kind": "text", "text": text, "cut": bool(file.get("cut"))} if text.strip() else None
    if file.get("kind") == "image":
        data = str(file.get("data") or "")
        if not data or len(data) > MAX_BYTES * 2 or not re.fullmatch(r"[A-Za-z0-9+/=]+", data):
            return None
        return {"name": name, "kind": "image", "media_type": "image/jpeg", "data": data}
    return None

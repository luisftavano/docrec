"""Gera o documento final (HTML e PDF) aplicando o estilo da empresa.
O mesmo código serve para a prévia da tela de Estilo e para os documentos reais."""
import base64
import html as htmllib
import json
import logging
import re
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

from . import brand as brandmod
from . import db, doczin, shots, typst_pdf
from .media import fmt_time

log = logging.getLogger("docrec.render")

PAGE_MM = {"A4": (210, 297), "Letter": (215.9, 279.4)}
UI = {
    "pt-BR": {"doc": "Documentação de vídeo", "meta": "Ficha técnica", "summary": "Visão geral", "transcript": "Transcrição",
              "frames": "Quadros", "duration": "Duração", "format": "Formato", "resolution": "Resolução",
              "fps": "Quadros por segundo", "language": "Idioma falado", "recorded": "Gravado em", "audio_only": "somente áudio",
              "page": "Página", "of": "de", "warnings": "Avisos", "generated": "Gerado em", "time": "Tempo", "text": "Fala",
              "origin": "Origem", "source": "Gravação", "key": "Pontos de atenção", "steps": "Passo a passo", "step": "Passo", "decisions": "Decisões", "actions": "Ações e pendências",
              "glossary": "Glossário", "goal": "Objetivo deste documento", "at": "no vídeo", "kinds": {
                  "geral": "Documentação de vídeo", "aula": "Documentação de aula", "reuniao": "Ata de reunião",
                  "treinamento": "Material de treinamento"}},
    "en": {"doc": "Video documentation", "meta": "Technical details", "summary": "Overview", "transcript": "Transcript",
           "frames": "Frames", "duration": "Duration", "format": "Format", "resolution": "Resolution",
           "fps": "Frames per second", "language": "Spoken language", "recorded": "Recorded on", "audio_only": "audio only",
           "page": "Page", "of": "of", "warnings": "Notices", "generated": "Generated on", "time": "Time", "text": "Speech",
           "origin": "Source", "source": "Recording", "key": "Points to note", "steps": "Step by step", "step": "Step", "decisions": "Decisions", "actions": "Actions and open items",
           "glossary": "Glossary", "goal": "Purpose of this document", "at": "in the video", "kinds": {
               "geral": "Video documentation", "aula": "Lesson notes", "reuniao": "Meeting minutes",
               "treinamento": "Training material"}},
    "es": {"doc": "Documentación de video", "meta": "Ficha técnica", "summary": "Visión general", "transcript": "Transcripción",
           "frames": "Cuadros", "duration": "Duración", "format": "Formato", "resolution": "Resolución",
           "fps": "Cuadros por segundo", "language": "Idioma hablado", "recorded": "Grabado el", "audio_only": "solo audio",
           "page": "Página", "of": "de", "warnings": "Avisos", "generated": "Generado el", "time": "Tiempo", "text": "Habla",
           "origin": "Origen", "source": "Grabación", "key": "Puntos de atención", "steps": "Paso a paso", "step": "Paso", "decisions": "Decisiones", "actions": "Acciones y pendientes",
           "glossary": "Glosario", "goal": "Objetivo de este documento", "at": "en el video", "kinds": {
               "geral": "Documentación de video", "aula": "Apuntes de clase", "reuniao": "Acta de reunión",
               "treinamento": "Material de capacitación"}},
}
MONTHS = {"pt-BR": ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"],
          "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
          "es": ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]}


def esc(s) -> str:
    return htmllib.escape(str(s if s is not None else ""), quote=True)


def css_str(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def md_to_html(text: str) -> str:
    out, in_list = [], False
    for raw in esc(text).split("\n"):
        line = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", raw)
        if re.match(r"^\s*[-*] ", line):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>" + re.sub(r"^\s*[-*] ", "", line) + "</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if re.match(r"^#{1,3} ", line):
            out.append("<h2>" + re.sub(r"^#{1,3} ", "", line) + "</h2>")
        elif line.strip():
            out.append("<p>" + line + "</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def _data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def _logo_uri(b: dict) -> str | None:
    if not b.get("logo"):
        return None
    p = brandmod.BRAND_DIR / b["logo"]
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
            ".svg": "image/svg+xml"}.get(p.suffix.lower(), "application/octet-stream")
    return _data_uri(p, mime) if p.is_file() else None


def _font_face(slot: str, b: dict) -> tuple[str, str]:
    """Retorna (css @font-face, pilha de fontes) para título/corpo."""
    f = b["fonts"][slot]
    if f["source"] == "upload" and f["file"]:
        p = brandmod.BRAND_DIR / f["file"]
        fmt = {".ttf": "truetype", ".otf": "opentype", ".woff": "woff", ".woff2": "woff2"}[p.suffix.lower()]
        mime = {"truetype": "font/ttf", "opentype": "font/otf", "woff": "font/woff", "woff2": "font/woff2"}[fmt]
        name = f"Brand{slot.capitalize()}"
        face = f'@font-face{{font-family:"{name}";src:url({_data_uri(p, mime)}) format("{fmt}");}}'
        return face, f'"{name}", Arial, sans-serif'
    return "", brandmod.FONT_CHOICES[f["family"]][1]


def _google_link(b: dict) -> str:
    fams = {brandmod.FONT_CHOICES[b["fonts"][s]["family"]][2] for s in ("heading", "body")
            if b["fonts"][s]["source"] == "system"} - {None}
    if not fams:
        return ""
    q = "&".join(f"family={quote_plus(f)}:wght@400;600;700" for f in sorted(fams))
    return f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?{q}&display=swap">'


def _pretty_date(lang: str, dt: datetime) -> str:
    m = MONTHS[lang][dt.month - 1]
    return f"{dt.day} de {m} de {dt.year}" if lang == "pt-BR" else (f"{dt.day} de {m} de {dt.year}" if lang == "es" else f"{m} {dt.day}, {dt.year}")


def build_html(doc: dict, b: dict, *, for_pdf: bool = False, preview: bool = False) -> str:
    c, lay = b["colors"], b["layout"]
    lang = b["writing"]["language"]
    t = UI[lang]
    w_mm, h_mm = PAGE_MM[lay["page"]]
    face_h, stack_h = _font_face("heading", b)
    face_b, stack_b = _font_face("body", b)
    logo = _logo_uri(b)
    company = b["company"]
    now = doc.get("generated") or datetime.now()
    meta = doc["meta"]
    fps_row = lay["frames_per_row"]
    frame_w = f"{(100 - 2 * (fps_row - 1)) / fps_row - 0.1:.2f}%"

    css = f"""
{face_h}{face_b}
:root{{--primary:{c['primary']};--secondary:{c['secondary']};--accent:{c['accent']};--bg:{c['background']};--text:{c['text']};--muted:{c['muted']};}}
*{{box-sizing:border-box}}
html{{background:{('#e9ebf0' if preview else 'var(--bg)')}}}
body{{margin:0;font-family:{stack_b};color:var(--text);font-size:10.5pt;line-height:1.55;background:var(--bg)}}
h1,h2,h3{{font-family:{stack_h};color:var(--secondary);line-height:1.25}}
h2{{color:var(--primary);font-size:15pt;margin:22pt 0 9pt;padding-bottom:4pt;border-bottom:2pt solid var(--accent)}}
h3{{font-size:11.5pt;margin:12pt 0 4pt;color:var(--secondary)}}
p{{margin:5pt 0}} ul{{margin:5pt 0;padding-left:16pt}} li{{margin:2pt 0}}
table{{border-collapse:collapse;width:100%}}
.meta td{{padding:4pt 8pt;border-bottom:.5pt solid {c['muted']}55;vertical-align:top}}
.meta td:first-child{{width:34%;color:var(--muted)}}
.tr td{{padding:3.5pt 6pt;vertical-align:top;border-bottom:.5pt solid {c['muted']}33}}
.tr td:first-child{{width:62pt;font-family:'DejaVu Sans Mono','Liberation Mono',monospace;font-size:8.5pt;color:var(--primary);white-space:nowrap}}
.frames{{font-size:0}}
.frames figure{{display:inline-block;width:{frame_w};margin:0 2% 10pt 0;vertical-align:top;break-inside:avoid}}
.frames figure:nth-child({fps_row}n){{margin-right:0}}
.frames img{{width:100%;display:block;border-radius:3pt;border:.5pt solid {c['muted']}55}}
.frames figcaption{{font-size:8pt;color:var(--muted);text-align:center;margin-top:2pt;font-family:'DejaVu Sans Mono','Liberation Mono',monospace}}
.at{{font-size:8.5pt;font-weight:400;color:var(--muted);margin-left:8pt;font-family:'DejaVu Sans Mono','Liberation Mono',monospace;white-space:nowrap}}
.goal{{border:.6pt solid {c['muted']}66;border-left:3pt solid var(--primary);border-radius:3pt;padding:7pt 11pt;margin:10pt 0 4pt;font-size:10pt}}
.goal b{{color:var(--primary)}}
.key{{background:{c['primary']}12;border-radius:4pt;padding:8pt 10pt 8pt 26pt;margin:6pt 0}}
.sec ol{{margin:5pt 0;padding-left:18pt}}
.sec h3{{margin:9pt 0 3pt}}
.shot{{margin:8pt 0 10pt;break-inside:avoid;text-align:center}}
.shot img{{max-width:100%;max-height:78mm;border-radius:3pt;border:.5pt solid {c['muted']}55}}
.steps{{margin:6pt 0}}
.step{{margin:0 0 9pt;break-inside:avoid}}
.step .tx{{display:flex;gap:8pt;align-items:baseline}}
.step .n{{flex:none;background:var(--primary);color:#fff;border-radius:3pt;padding:1pt 6pt;font-size:8.5pt;font-weight:700;font-family:{stack_h};white-space:nowrap}}
.step .shot{{margin:5pt 0 2pt}}
.step .shot img{{max-height:70mm}}
.shot figcaption{{font-size:8pt;color:var(--muted);margin-top:2pt;font-family:'DejaVu Sans Mono','Liberation Mono',monospace}}
dl.gl dt{{font-weight:700;color:var(--secondary);margin-top:5pt}} dl.gl dd{{margin:0 0 0 12pt}}
.notice{{background:{c['accent']}22;border-left:3pt solid var(--accent);padding:6pt 10pt;margin:10pt 0;font-size:9.5pt}}
.cover{{position:relative;overflow:hidden;background:var(--bg)}}
.cover .band{{background:var(--primary);color:#fff;height:15mm;padding:0 20mm;display:flex;align-items:center;font-family:{stack_h};font-weight:600;letter-spacing:.08em;text-transform:uppercase;font-size:9pt}}
.cover .inner{{padding:0 20mm}}
.cover .logo{{display:block;max-height:22mm;max-width:70mm;margin:22mm 0 0}}
.cover .kicker{{color:var(--primary);font-family:{stack_h};font-weight:600;letter-spacing:.06em;text-transform:uppercase;font-size:10pt;margin:{'18mm' if logo else '40mm'} 0 4mm}}
.cover h1{{font-size:30pt;margin:0 0 8mm;max-width:150mm;word-break:break-word}}
.cover .sub{{color:var(--muted);font-size:11pt}}
.cover .accent{{width:34mm;height:2.2mm;background:var(--accent);margin:10mm 0}}
.cover .mascot{{position:absolute;right:20mm;bottom:20mm}}
.cover .mascot svg{{width:28mm;height:28mm;display:block}}
.cover .foot{{position:absolute;left:20mm;bottom:20mm;color:var(--muted);font-size:9pt}}
.head{{display:flex;align-items:center;gap:12pt;border-bottom:3pt solid var(--primary);padding-bottom:10pt;margin-bottom:6pt}}
.head img{{max-height:14mm;max-width:48mm}}
.head h1{{font-size:19pt;margin:0}}
.doc-foot{{margin-top:26pt;padding-top:8pt;border-top:.5pt solid {c['muted']}66;color:var(--muted);font-size:8.5pt}}
"""

    if for_pdf:
        foot = lay["footer"] or company
        css += f"""
@page{{size:{lay['page']};margin:20mm 16mm 22mm 16mm;
  @bottom-left{{content:{css_str(foot)};font:8pt {stack_b};color:{c['muted']}}}
  @bottom-right{{content:{css_str(t['page'] + ' ')} counter(page) {css_str(' ' + t['of'] + ' ')} counter(pages);font:8pt {stack_b};color:{c['muted']}}}
  @top-right{{content:{css_str(company)};font:8pt {stack_b};color:{c['muted']}}}
}}
@page cover{{margin:0;@bottom-left{{content:none}}@bottom-right{{content:none}}@top-right{{content:none}}}}
.cover{{page:cover;height:{h_mm - 1:.1f}mm;page-break-after:always}}
body{{background:var(--bg)}}
h2{{break-after:avoid}} tr,figure{{break-inside:avoid}}
.doc-foot{{display:none}}
"""
    elif preview:
        # Prévia: folhas no tamanho real da página; um script mínimo (sem acesso ao app) só reduz o zoom para caber na tela.
        css += f"""
body{{padding:14px 0;background:#e9ebf0}}
.cover{{width:{w_mm}mm;height:{h_mm}mm;margin:0 auto 18px;box-shadow:0 4px 18px rgba(0,0,0,.2)}}
.page{{width:{w_mm}mm;min-height:{h_mm}mm;margin:0 auto 18px;padding:20mm 16mm;background:var(--bg);box-shadow:0 4px 18px rgba(0,0,0,.2)}}
"""
    else:
        css += """
.doc{max-width:820px;margin:0 auto;padding:24px}
.cover{min-height:70vh;margin-bottom:36px;border-bottom:1px solid #0001}
"""

    # ----------------------------------------------------------- partes
    report = doc.get("report")
    kicker = t["kinds"].get((report or {}).get("tipo", "geral"), t["doc"]) if report else t["doc"]
    title = (report or {}).get("titulo") or doc["name"]
    cover_html = ""
    if lay["cover"]:
        mascot = ""
        if lay["doczin"]:
            mascot = f'<div class="mascot">{doczin.svg("happy", body=c["primary"], face=c["background"], size=None, animate=False)}</div>'
        cover_html = f"""
<section class="cover">
  <div class="band">{esc(company) or 'DocRec'}</div>
  <div class="inner">
    {f'<img class="logo" src="{logo}" alt="">' if logo else ''}
    <div class="kicker">{esc(kicker)}</div>
    <h1>{esc(title)}</h1>
    <div class="accent"></div>
    <div class="sub">{esc(fmt_time(meta['duration']))} · {esc(_pretty_date(lang, now))}</div>
  </div>
  {mascot}
  <div class="foot">{esc(lay['footer'] or '')}</div>
</section>"""

    head_html = ""
    if not lay["cover"]:
        head_html = f"""<div class="head">{f'<img src="{logo}" alt="">' if logo else ''}<div><h1>{esc(title)}</h1>
<div style="color:var(--muted);font-size:9.5pt">{esc(company)}{' · ' if company else ''}{esc(_pretty_date(lang, now))}</div></div></div>"""

    sections = []
    if doc.get("warnings"):
        sections.append(f'<div class="notice"><strong>{esc(t["warnings"])}:</strong> {esc(" ".join(doc["warnings"]))}</div>')

    def meta_table() -> str:
        # Com o documento da IA, só o que serve de referência (de onde veio o conteúdo), sem dados técnicos do arquivo.
        if report:
            rows = [(t["source"], doc.get("name") or ""), (t["duration"], fmt_time(meta["duration"]))]
        else:
            res = f"{meta['width']}×{meta['height']}" if meta.get("has_video") else t["audio_only"]
            rows = [(t["duration"], fmt_time(meta["duration"])), (t["format"], meta.get("container", "")), (t["resolution"], res)]
            if meta.get("has_video") and meta.get("fps"):
                rows.append((t["fps"], meta["fps"]))
            if doc.get("language"):
                rows.append((t["language"], doc["language"]))
        if meta.get("creation_time"):
            rows.append((t["recorded"], meta["creation_time"]))
        return f'<h2>{esc(t["origin"] if report else t["meta"])}</h2><table class="meta">' + "".join(
            f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in rows) + "</table>"

    def transcript_table() -> str:
        return f'<h2>{esc(t["transcript"])}</h2><table class="tr">' + "".join(
            f"<tr><td>{fmt_time(s['start'])}</td><td>{esc(s['text'])}</td></tr>" for s in doc["segments"]) + "</table>"

    if report and lay["show"]["summary"]:
        if report.get("resumo"):
            sections.append(f'<h2>{esc(t["summary"])}</h2>' + "".join(f"<p>{esc(p)}</p>" for p in report["resumo"].split("\n") if p.strip()))
        if report.get("pontos_chave"):
            sections.append(f'<h2>{esc(t["key"])}</h2><ul class="key">' + "".join(f"<li>{esc(p)}</li>" for p in report["pontos_chave"]) + "</ul>")
        for sec in report.get("secoes", []):
            h = f'<div class="sec"><h2>{esc(sec["titulo"])}<span class="at">▶ {fmt_time(sec["inicio"])}</span></h2>'
            if sec.get("pontos"):
                h += "<ul>" + "".join(f"<li>{esc(p)}</li>" for p in sec["pontos"]) + "</ul>"
            if sec.get("passos"):
                h += f'<h3>{esc(t["steps"])}</h3><div class="steps">'
                for n, p in enumerate(sec["passos"], 1):
                    text = p.get("texto", "") if isinstance(p, dict) else str(p)
                    h += f'<div class="step"><div class="tx"><span class="n">{esc(t["step"])} {n}</span><span>{esc(text)}</span></div>'
                    if isinstance(p, dict) and p.get("_src") and lay["show"]["frames"]:
                        h += f'<figure class="shot"><img src="{p["_src"]}" alt=""><figcaption>{fmt_time(p.get("img_t") or 0)}</figcaption></figure>'
                    h += "</div>"
                h += "</div>"
            if lay["show"]["frames"]:
                for im in sec.get("_imgs", []):
                    h += f'<figure class="shot"><img src="{im["src"]}" alt=""><figcaption>{fmt_time(im["t"])}</figcaption></figure>'
            if sec.get("observacoes"):
                h += (f'<div class="notice"><strong>{esc(typst_pdf.LABELS.get(lang, typst_pdf.LABELS["pt-BR"])["notes"])}:</strong> '
                      + " ".join(esc(o) for o in sec["observacoes"]) + "</div>")
            sections.append(h + "</div>")
        for key, label in (("decisoes", "decisions"), ("acoes", "actions")):
            if report.get(key):
                sections.append(f'<h2>{esc(t[label])}</h2><ul>' + "".join(f"<li>{esc(p)}</li>" for p in report[key]) + "</ul>")
        if lay["show"]["metadata"]:
            sections.append(meta_table())
        if lay["show"]["transcript"] and doc.get("segments"):
            sections.append(transcript_table())
    else:
        # Sem relatório da IA (resumo desligado ou falhou): ficha técnica, resumo em texto, transcrição e galeria.
        if lay["show"]["metadata"]:
            sections.append(meta_table())
        if lay["show"]["summary"] and doc.get("summary"):
            sections.append(md_to_html(doc["summary"]))  # os "##" do resumo viram os títulos de seção
        if lay["show"]["transcript"] and doc.get("segments"):
            sections.append(transcript_table())
        if lay["show"]["frames"] and doc.get("frames"):
            sections.append(f'<h2>{esc(t["frames"])}</h2><div class="frames">' + "".join(
                f'<figure><img src="{f["src"]}" alt=""><figcaption>{fmt_time(f["t"])}</figcaption></figure>' for f in doc["frames"]) + "</div>")

    foot = ""
    if not for_pdf:
        foot = f'<div class="doc-foot">{esc(lay["footer"] or company)}{" · " if (lay["footer"] or company) else ""}{esc(t["generated"])} {esc(_pretty_date(lang, now))}</div>'

    if preview and not for_pdf:
        content = f'{cover_html}<div class="page">{head_html}{"".join(sections)}{foot}</div>'
    else:
        content = f'{cover_html}<div class="doc">{head_html}{"".join(sections)}{foot}</div>' if not for_pdf else f'{cover_html}{head_html}{"".join(sections)}'

    google = "" if for_pdf else _google_link(b)
    zoom = ("<script>function z(){var k=Math.min(1,(innerWidth-8)/%d);document.body.style.zoom=k}z();addEventListener('resize',z)</script>"
            % round(w_mm * 96 / 25.4)) if preview and not for_pdf else ""
    return f'<!doctype html><html lang="{lang[:2]}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(doc["name"])}</title>{google}<style>{css}</style></head><body>{content}{zoom}</body></html>'


# ---------------------------------------------------------------- documentos reais

def frames_for_doc(vdir: Path, frames: list[dict]) -> list[dict]:
    out = []
    for f in frames:
        p = vdir / f["file"]
        if p.is_file():
            out.append({"t": f["t"], "src": _data_uri(p, "image/jpeg")})
    return out


def _thumb(p: Path) -> list[int] | None:
    try:
        from PIL import Image
        with Image.open(p) as im:
            return list(im.convert("L").resize((32, 18)).getdata())
    except Exception:  # noqa: BLE001
        return None


def distinct_frames(vdir: Path, frames: list[dict], threshold: float = 6.0) -> list[dict]:
    """Descarta quadros quase iguais ao anterior (mesma tela/slide), para não repetir imagem no documento."""
    kept, last = [], None
    for f in frames:
        th = _thumb(vdir / f["file"])
        if th is None:
            continue
        if last is not None and sum(abs(a - b) for a, b in zip(th, last)) / len(th) < threshold:
            continue
        kept.append(f)
        last = th
    return kept


def _screen_pool(vdir: Path, frames: list[dict]) -> list[dict]:
    """Quadros distintos que mostram uma tela (não o quadro escuro de quem está falando)."""
    from PIL import Image
    out = []
    for f in distinct_frames(vdir, frames):
        try:
            with Image.open(vdir / f["file"]) as im:
                if shots.is_screen(im):
                    out.append(f)
        except OSError:
            continue
    return out


def _shot_uri(p: Path) -> str:
    """Print recortado (sem a faixa dos participantes), como data URI."""
    import base64
    import io
    from PIL import Image
    with Image.open(p) as im:
        im = shots.tidy(im.convert("RGB"))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def attach_frames(vdir: Path, report: dict, frames: list[dict], max_total: int = 40) -> None:
    """Coloca os prints: o de cada passo (guardado em steps/) e, nas seções sem passos, quadros da tela
    do trecho em que a seção é explicada (guarda em sec['_imgs'] e passo['_src'])."""
    used = 0
    for sec in report.get("secoes", []):
        for p in sec.get("passos", []):
            if isinstance(p, dict) and p.get("img") and (vdir / p["img"]).is_file():
                p["_src"] = _data_uri(vdir / p["img"], "image/jpeg")
    pool = _screen_pool(vdir, frames)
    for sec in report.get("secoes", []):
        sec["_imgs"] = []
        if any(isinstance(p, dict) and p.get("_src") for p in sec.get("passos", [])):
            continue
        span = sec["fim"] - sec["inicio"]
        want = 1 + (span >= 600) + (span >= 1500)
        cand = [f for f in pool if sec["inicio"] <= f["t"] < sec["fim"]]
        if not cand or used >= max_total:
            continue
        picks = []
        for j in range(min(want, len(cand))):
            pos = int((j + 0.35) * len(cand) / min(want, len(cand)))
            picks.append(cand[min(pos, len(cand) - 1)])
        for f in dict((f["file"], f) for f in picks).values():
            p = vdir / f["file"]
            if p.is_file() and used < max_total:
                sec["_imgs"].append({"t": f["t"], "src": _shot_uri(p), "file": f["file"]})
                used += 1


def build_documents(vdir: Path, name: str, meta: dict, language: str, segments: list[dict],
                    frames: list[dict], summary: str, warnings: list[str], b: dict | None = None,
                    report: dict | None = None) -> list[str]:
    """Escreve documento.html e documento.pdf. Devolve avisos (por exemplo, se o PDF falhar)."""
    b = b or brandmod.load()
    if report:
        attach_frames(vdir, report, frames)
    doc = {"name": name, "meta": meta, "language": language, "segments": segments, "summary": summary,
           "warnings": warnings, "frames": [] if report else frames_for_doc(vdir, frames),
           "report": report, "generated": datetime.now()}
    (vdir / "documento.html").write_text(build_html(doc, b, for_pdf=False), encoding="utf-8")
    # Manual em Typst quando há o relatório da IA; se o Typst faltar ou falhar, o WeasyPrint gera o PDF como antes.
    if report and typst_pdf.available():
        try:
            lang = b["writing"]["language"]
            pdf = typst_pdf.build(vdir, doc, b, UI[lang], _pretty_date(lang, doc["generated"]))
            (vdir / "documento.pdf").write_bytes(pdf)
            return []
        except Exception as e:  # noqa: BLE001
            log.warning("Typst falhou em %s, usando o WeasyPrint: %s", vdir.name, e)
    try:
        import weasyprint
        weasyprint.HTML(string=build_html(doc, b, for_pdf=True)).write_pdf(str(vdir / "documento.pdf"))
    except ImportError:
        (vdir / "documento.pdf").unlink(missing_ok=True)
        return ["PDF não gerado: WeasyPrint não está instalado neste servidor."]
    except Exception as e:  # noqa: BLE001
        (vdir / "documento.pdf").unlink(missing_ok=True)
        return [f"PDF não gerado: {type(e).__name__}: {str(e)[:160]}"]
    return []


def rebuild_for_video(video_id: str, b: dict | None = None) -> list[str]:
    from . import pipeline  # evita import circular
    row = db.one("SELECT * FROM videos WHERE id=?", (video_id,))
    vdir = pipeline.video_dir(video_id)
    if not row or row["status"] != "done" or not (vdir / "meta.json").exists():
        return []
    meta = json.loads((vdir / "meta.json").read_text(encoding="utf-8"))
    tj = json.loads((vdir / "transcript.json").read_text(encoding="utf-8")) if (vdir / "transcript.json").exists() else {}
    frames = json.loads((vdir / "frames.json").read_text(encoding="utf-8")) if (vdir / "frames.json").exists() else []
    rp = vdir / "report.json"
    report = json.loads(rp.read_text(encoding="utf-8")) if rp.exists() else None
    return build_documents(vdir, row["name"], meta, row["language"], tj.get("segments", []), frames,
                           row["summary"], [row["warning"]] if row["warning"] else [], b, report=report)


# ---------------------------------------------------------------- prévia

def _sample_frame(c: dict, n: int) -> str:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360"><defs><linearGradient id="g{n}" x1="0" y1="0" x2="1" y2="1">'
           f'<stop offset="0" stop-color="{c["primary"]}"/><stop offset="1" stop-color="{c["secondary"]}"/></linearGradient></defs>'
           f'<rect width="640" height="360" fill="url(#g{n})"/><circle cx="{120 + n * 150}" cy="{190 - n * 20}" r="60" fill="{c["accent"]}" opacity=".85"/>'
           f'<path d="M290 140 L290 220 L360 180 Z" fill="#fff" opacity=".9"/></svg>')
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


def preview_html(b: dict) -> str:
    lang = b["writing"]["language"]
    pt = lang == "pt-BR"
    fr = lambda n, t: {"t": t, "src": _sample_frame(b["colors"], n)}  # noqa: E731
    if pt:
        rep = {"tipo": "treinamento", "titulo": "Como usar o novo sistema de contratos",
               "contexto": "Treinamento sobre a nova ferramenta. Este documento ensina os usuários da empresa, como no manual que já fizemos.",
               "resumo": "O consultor apresentou o novo sistema de contratos, mostrou o cadastro e a consulta de contratos e explicou as regras de aprovação.",
               "pontos_chave": ["Todo contrato novo nasce como rascunho e só vale depois da aprovação.",
                                "A busca aceita número, cliente ou período.", "Alterações ficam registradas no histórico."],
               "secoes": [{"titulo": "Cadastro de contratos", "inicio": 60, "fim": 600,
                           "pontos": ["O botão Novo contrato abre o formulário com os campos obrigatórios marcados com asterisco.",
                                      "Os anexos aceitam PDF de até 10 MB."],
                           "passos": ["Clique em Novo contrato.", "Preencha cliente, valor e vigência.", "Anexe o PDF e clique em Salvar rascunho."],
                           "_imgs": [fr(0, 95)]},
                          {"titulo": "Aprovação e histórico", "inicio": 600, "fim": 1500,
                           "pontos": ["O gestor recebe um aviso e aprova ou devolve com comentário.", "Cada mudança aparece na aba Histórico."],
                           "passos": [], "_imgs": [fr(1, 640)]}],
               "decisoes": ["Usar o novo sistema a partir do mês que vem."], "acoes": ["Time de dados envia o relatório na sexta."],
               "glossario": [{"termo": "Rascunho", "definicao": "Contrato salvo que ainda não foi aprovado."}]}
        name = "Treinamento do sistema de contratos.mp4"
    else:
        rep = {"tipo": "treinamento", "titulo": "How to use the new contracts system",
               "contexto": "Training on the new tool. This document teaches the company's users, like the manual we already made.",
               "resumo": "The consultant presented the new contracts system, showed how to register and search contracts and explained approval rules.",
               "pontos_chave": ["Every new contract starts as a draft and is valid only after approval.",
                                "Search accepts number, customer or period.", "Changes are logged in the history."],
               "secoes": [{"titulo": "Registering contracts", "inicio": 60, "fim": 600,
                           "pontos": ["The New contract button opens the form with required fields marked with an asterisk.",
                                      "Attachments accept PDFs up to 10 MB."],
                           "passos": ["Click New contract.", "Fill in customer, amount and term.", "Attach the PDF and click Save draft."],
                           "_imgs": [fr(0, 95)]},
                          {"titulo": "Approval and history", "inicio": 600, "fim": 1500,
                           "pontos": ["The manager gets a notice and approves or returns it with a comment.", "Each change shows in the History tab."],
                           "passos": [], "_imgs": [fr(1, 640)]}],
               "decisoes": ["Use the new system starting next month."], "acoes": ["Data team sends the report on Friday."],
               "glossario": [{"termo": "Draft", "definicao": "A saved contract that is not yet approved."}]}
        name = "Contracts system training.mp4"
    doc = {"name": name,
           "meta": {"duration": 4350, "container": "MP4", "width": 1920, "height": 1080, "fps": 30, "has_video": True,
                    "creation_time": ""},
           "language": "pt" if pt else "en", "segments": [], "summary": "", "warnings": [], "frames": [],
           "report": rep, "generated": datetime.now()}
    if typst_pdf.available():
        try:
            return _typst_preview(doc, b)
        except Exception as e:  # noqa: BLE001 - se o Typst falhar, mostra a prévia antiga
            log.warning("prévia em Typst falhou: %s", e)
    return build_html(doc, b, for_pdf=False, preview=True)


def _sample_png(c: dict, n: int, dest: Path) -> None:
    """Um print de exemplo (tela falsa nas cores da marca) para a prévia."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1280, 720), c["background"])
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 1280, 56], fill=c["primary"])
    d.rectangle([0, 56, 230, 720], fill=c["secondary"])
    for i in range(6):
        d.rounded_rectangle([24, 90 + i * 52, 206, 122 + i * 52], 6, fill=c["background"])
    d.rounded_rectangle([280, 100, 1220, 300], 12, outline=c["secondary"], width=3)
    d.rounded_rectangle([280, 340, 720, 400], 10, fill=c["accent"] if n % 2 == 0 else c["primary"])
    for i in range(4):
        d.rounded_rectangle([300, 130 + i * 40, 900 - i * 90, 150 + i * 40], 5, fill=c["secondary"])
    im.save(dest, "PNG")


def _typst_preview(doc: dict, b: dict) -> str:
    """Prévia igual ao PDF de verdade: monta o manual no Typst com dados de exemplo e mostra as páginas como imagens."""
    lang = b["writing"]["language"]
    with tempfile.TemporaryDirectory(prefix="docrec-preview-") as tmp:
        vdir = Path(tmp)
        rep = json.loads(json.dumps(doc["report"]))
        k = 0
        for sec in rep["secoes"]:
            sec.pop("_imgs", None)
            passos = []
            for p in sec.get("passos", []):
                _sample_png(b["colors"], k, vdir / f"ex{k}.png")
                passos.append({"texto": p, "inicio": sec["inicio"] + 30 * k, "img": f"ex{k}.png", "img_t": sec["inicio"] + 30 * k})
                k += 1
            sec["passos"] = passos
        pages = typst_pdf.build(vdir, {**doc, "report": rep}, b, UI[lang], _pretty_date(lang, doc["generated"]),
                                fmt="png", ppi=110)
    if isinstance(pages, (bytes, bytearray)):
        pages = [pages]
    imgs = "".join(f'<img alt="" src="data:image/png;base64,{base64.b64encode(p).decode()}">' for p in pages)
    return ('<!doctype html><html><head><meta charset="utf-8"><style>'
            'html,body{margin:0;background:#e9ebf1}body{padding:14px;display:flex;flex-direction:column;gap:14px;align-items:center}'
            'img{width:100%;max-width:820px;height:auto;background:#fff;box-shadow:0 2px 10px rgba(15,23,42,.18);border-radius:2px}'
            '</style></head><body>' + imgs + '</body></html>')

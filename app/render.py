"""Gera o documento final (HTML e PDF) aplicando o estilo da empresa.
O mesmo código serve para a prévia da tela de Estilo e para os documentos reais."""
import base64
import html as htmllib
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

from . import brand as brandmod
from . import db, doczin
from .media import fmt_time

PAGE_MM = {"A4": (210, 297), "Letter": (215.9, 279.4)}
UI = {
    "pt-BR": {"doc": "Documentação de vídeo", "meta": "Ficha técnica", "summary": "Resumo", "transcript": "Transcrição",
              "frames": "Quadros", "duration": "Duração", "format": "Formato", "resolution": "Resolução",
              "fps": "Quadros por segundo", "language": "Idioma falado", "recorded": "Gravado em", "audio_only": "somente áudio",
              "page": "Página", "of": "de", "warnings": "Avisos", "generated": "Gerado em", "time": "Tempo", "text": "Fala"},
    "en": {"doc": "Video documentation", "meta": "Technical details", "summary": "Summary", "transcript": "Transcript",
           "frames": "Frames", "duration": "Duration", "format": "Format", "resolution": "Resolution",
           "fps": "Frames per second", "language": "Spoken language", "recorded": "Recorded on", "audio_only": "audio only",
           "page": "Page", "of": "of", "warnings": "Notices", "generated": "Generated on", "time": "Time", "text": "Speech"},
    "es": {"doc": "Documentación de video", "meta": "Ficha técnica", "summary": "Resumen", "transcript": "Transcripción",
           "frames": "Cuadros", "duration": "Duración", "format": "Formato", "resolution": "Resolución",
           "fps": "Cuadros por segundo", "language": "Idioma hablado", "recorded": "Grabado el", "audio_only": "solo audio",
           "page": "Página", "of": "de", "warnings": "Avisos", "generated": "Generado el", "time": "Tiempo", "text": "Habla"},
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
    <div class="kicker">{esc(t['doc'])}</div>
    <h1>{esc(doc['name'])}</h1>
    <div class="accent"></div>
    <div class="sub">{esc(fmt_time(meta['duration']))} · {esc(_pretty_date(lang, now))}</div>
  </div>
  {mascot}
  <div class="foot">{esc(lay['footer'] or '')}</div>
</section>"""

    head_html = ""
    if not lay["cover"]:
        head_html = f"""<div class="head">{f'<img src="{logo}" alt="">' if logo else ''}<div><h1>{esc(doc['name'])}</h1>
<div style="color:var(--muted);font-size:9.5pt">{esc(company)}{' · ' if company else ''}{esc(_pretty_date(lang, now))}</div></div></div>"""

    sections = []
    if doc.get("warnings"):
        sections.append(f'<div class="notice"><strong>{esc(t["warnings"])}:</strong> {esc(" ".join(doc["warnings"]))}</div>')
    if lay["show"]["metadata"]:
        res = f"{meta['width']}×{meta['height']}" if meta.get("has_video") else t["audio_only"]
        rows = [(t["duration"], fmt_time(meta["duration"])), (t["format"], meta.get("container", "")), (t["resolution"], res)]
        if meta.get("has_video") and meta.get("fps"):
            rows.append((t["fps"], meta["fps"]))
        if doc.get("language"):
            rows.append((t["language"], doc["language"]))
        if meta.get("creation_time"):
            rows.append((t["recorded"], meta["creation_time"]))
        sections.append(f'<h2>{esc(t["meta"])}</h2><table class="meta">' + "".join(
            f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in rows) + "</table>")
    if lay["show"]["summary"] and doc.get("summary"):
        sections.append(md_to_html(doc["summary"]))  # os "##" do resumo viram os títulos de seção
    if lay["show"]["transcript"] and doc.get("segments"):
        sections.append(f'<h2>{esc(t["transcript"])}</h2><table class="tr">' + "".join(
            f"<tr><td>{fmt_time(s['start'])}</td><td>{esc(s['text'])}</td></tr>" for s in doc["segments"]) + "</table>")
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


def build_documents(vdir: Path, name: str, meta: dict, language: str, segments: list[dict],
                    frames: list[dict], summary: str, warnings: list[str], b: dict | None = None) -> list[str]:
    """Escreve documento.html e documento.pdf. Devolve avisos (por exemplo, se o PDF falhar)."""
    b = b or brandmod.load()
    doc = {"name": name, "meta": meta, "language": language, "segments": segments, "summary": summary,
           "warnings": warnings, "frames": frames_for_doc(vdir, frames), "generated": datetime.now()}
    (vdir / "documento.html").write_text(build_html(doc, b, for_pdf=False), encoding="utf-8")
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
    return build_documents(vdir, row["name"], meta, row["language"], tj.get("segments", []), frames,
                           row["summary"], [row["warning"]] if row["warning"] else [], b)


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
    segs = [
        (0, "Bom dia, pessoal. Vamos começar pela migração do sistema legado." if pt else "Good morning, everyone. Let's start with the legacy migration."),
        (24, "O prazo previsto para a primeira etapa é o fim do mês." if pt else "The expected deadline for the first stage is the end of the month."),
        (61, "Precisamos validar os dados de contratos antes da virada." if pt else "We need to validate the contract data before cutover."),
        (118, "Fica combinado: o time de dados envia o relatório na sexta." if pt else "Agreed: the data team sends the report on Friday."),
    ]
    summary = ("## Resumo\nReunião de alinhamento sobre a migração do sistema legado, com definição de prazos e responsáveis.\n\n"
               "## Tópicos\n- [00:00:00] Abertura e contexto da migração\n- [00:01:01] Validação dos dados de contratos\n\n"
               "## Decisões e pendências\n- Relatório do time de dados na sexta-feira.") if pt else (
               "## Summary\nAlignment meeting about the legacy system migration, with deadlines and owners defined.\n\n"
               "## Topics\n- [00:00:00] Opening and migration context\n- [00:01:01] Contract data validation\n\n"
               "## Decisions and open items\n- Data team report on Friday.")
    doc = {"name": "Reunião de alinhamento.mp4" if pt else "Alignment meeting.mp4",
           "meta": {"duration": 4350, "container": "MP4", "width": 1920, "height": 1080, "fps": 30, "has_video": True,
                    "creation_time": ""},
           "language": "pt" if pt else "en", "segments": [{"start": s, "end": s + 5, "text": x} for s, x in segs],
           "summary": summary, "warnings": [],
           "frames": [{"t": 0, "src": _sample_frame(b["colors"], 0)}, {"t": 60, "src": _sample_frame(b["colors"], 1)},
                      {"t": 120, "src": _sample_frame(b["colors"], 2)}],
           "generated": datetime.now()}
    return build_html(doc, b, for_pdf=False, preview=True)

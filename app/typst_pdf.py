"""PDF em formato de manual (capa, sumário, seções numeradas, passos com print, observações e rodapé),
montado com o Typst. Os textos vão num JSON que o modelo lê, então nada do conteúdo vira código Typst.
Se o Typst não estiver instalado ou falhar, quem chama cai no WeasyPrint."""
import json
import logging
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from . import brand as brandmod
from . import doczin, shots
from .media import fmt_time

log = logging.getLogger("docrec.pdf")

# Nome das fontes como o Typst as enxerga (as mesmas instaladas na imagem Docker).
TYPST_FONTS = {
    "Inter": ["Inter", "Liberation Sans"],
    "Roboto": ["Roboto", "Liberation Sans"],
    "Open Sans": ["Open Sans", "Liberation Sans"],
    "Montserrat": ["Montserrat", "Liberation Sans"],
    "Lato": ["Lato", "Liberation Sans"],
    "Arial": ["Liberation Sans", "Arial"],
    "Calibri": ["Carlito", "Calibri", "Liberation Sans"],
    "Times New Roman": ["Liberation Serif", "Times New Roman"],
    "Cambria": ["Caladea", "Cambria", "Liberation Serif"],
    "Georgia": ["DejaVu Serif", "Georgia"],
}

LABELS = {
    "pt-BR": {"contents": "Sumário", "from": "No vídeo a partir de", "screen": "Tela no vídeo em", "notes": "Observações",
              "unclear_step": "Passo {n}: parte da explicação não ficou clara no vídeo. Confira a gravação em {t}.",
              "unclear_point": "Um dos pontos desta seção não ficou claro no vídeo. Confira a gravação a partir de {t}.",
              "recorded": "Gravação", "duration": "Duração", "date": "Data"},
    "en": {"contents": "Contents", "from": "In the video from", "screen": "Screen in the video at", "notes": "Notes",
           "unclear_step": "Step {n}: part of the explanation was not clear in the video. Check the recording at {t}.",
           "unclear_point": "One of the points in this section was not clear in the video. Check the recording from {t}.",
           "recorded": "Recording", "duration": "Duration", "date": "Date"},
    "es": {"contents": "Índice", "from": "En el video desde", "screen": "Pantalla en el video en", "notes": "Observaciones",
           "unclear_step": "Paso {n}: parte de la explicación no quedó clara en el video. Revise la grabación en {t}.",
           "unclear_point": "Uno de los puntos de esta sección no quedó claro en el video. Revise la grabación desde {t}.",
           "recorded": "Grabación", "duration": "Duración", "date": "Fecha"},
}
UNCLEAR = ("não ficou claro", "not clear", "no quedó claro")

CONTENT_W_MM = {"A4": 210 - 44, "Letter": 215.9 - 44}
MAX_SHOT_H_MM = 92

TEMPLATE = r"""
#let d = json("data.json")
#let t = d.labels
#let primary = rgb(d.colors.primary)
#let secondary = rgb(d.colors.secondary)
#let accent = rgb(d.colors.accent)
#let ink = rgb(d.colors.text)
#let muted = rgb(d.colors.muted)
#let paper = rgb(d.colors.background)
#let hair = muted.transparentize(60%)

#set document(title: d.title, author: d.company)
#set text(font: d.font_body, size: 10.5pt, fill: ink, lang: d.lang, region: d.region, hyphenate: false)
#set par(leading: 0.68em, spacing: 0.95em)
#set list(marker: text(fill: primary)[•], indent: 2pt, body-indent: 7pt, spacing: 0.75em)
#set enum(indent: 2pt, body-indent: 7pt)
#set page(paper: d.paper, fill: paper, margin: (x: 22mm, top: 24mm, bottom: 22mm))

#show heading: set text(font: d.font_head, fill: secondary)
#show heading.where(level: 1): it => block(above: 20pt, below: 9pt, sticky: true, {
  set text(size: 15pt, weight: 700)
  if it.numbering != none {
    text(fill: primary, counter(heading).display(it.numbering))
    h(9pt)
  }
  it.body
  v(-3pt)
  line(length: 100%, stroke: 0.6pt + hair)
})
#show heading.where(level: 2): it => block(above: 14pt, below: 8pt, sticky: true,
  text(size: 11.5pt, weight: 700, fill: secondary, it.body))

#let shot(s) = block(breakable: false, above: 8pt, below: 4pt, {
  block(stroke: 0.5pt + hair, radius: 2pt, clip: true, image(s.path, width: s.w_mm * 1mm))
  v(-2pt)
  text(size: 8pt, fill: muted, t.screen + " " + s.t)
})

#let note-box(title, items, color) = block(width: 100%, above: 12pt, below: 10pt, breakable: false,
  fill: color.transparentize(90%), stroke: (left: 2.5pt + color), inset: (x: 11pt, y: 9pt), radius: (right: 3pt), {
  text(weight: 700, fill: secondary, title)
  v(-2pt)
  for i in items { block(above: 6pt, below: 0pt, text(size: 9.5pt, i)) }
})

// ------------------------------------------------------------- capa
#if d.cover {
  page(margin: (x: 24mm, top: 26mm, bottom: 24mm), header: none, footer: none, {
    if d.logo != none {
      if d.logo_wide { image(d.logo, width: 62mm) } else { image(d.logo, height: 20mm) }
    } else if d.company != "" {
      text(font: d.font_head, size: 12pt, weight: 700, fill: secondary, d.company)
    }
    v(1fr)
    text(font: d.font_head, size: 9.5pt, weight: 600, fill: primary, tracking: 0.08em, upper(d.kind))
    v(5mm)
    block(width: 100%, text(font: d.font_head, size: 27pt, weight: 700, fill: secondary, par(leading: 0.45em, d.title)))
    v(7mm)
    line(length: 30mm, stroke: 2pt + accent)
    v(7mm)
    grid(columns: (auto, 1fr), column-gutter: 12pt, row-gutter: 7pt,
      ..d.cover_rows.map(r => (text(size: 9.5pt, fill: muted, r.at(0)), text(size: 9.5pt, r.at(1)))).flatten())
    v(1.6fr)
    grid(columns: (1fr, auto), align: (left + bottom, right + bottom),
      text(size: 8.5pt, fill: muted, d.cover_foot),
      if d.doczin != none { image(d.doczin, width: 15mm) })
  })
}

#counter(page).update(1)
#set page(
  header: context {
    set text(size: 8pt, fill: muted)
    grid(columns: (1fr, auto), column-gutter: 12pt, d.company, d.short_title)
    v(-2pt)
    line(length: 100%, stroke: 0.4pt + hair)
  },
  footer: context {
    set text(size: 8pt, fill: muted)
    grid(columns: (1fr, auto), d.footer,
      t.page + " " + counter(page).display() + " " + t.of + " " + str(counter(page).final().first()))
  },
)

// ------------------------------------------------------------- sumário
#if d.toc {
  block(below: 14pt, text(font: d.font_head, size: 15pt, weight: 700, fill: secondary, t.contents))
  show outline.entry.where(level: 1): set block(above: 10pt)
  outline(title: none, depth: 1, indent: 0pt)
  pagebreak()
}

// ------------------------------------------------------------- conteúdo
#if d.warnings.len() > 0 { note-box(t.warnings, d.warnings, accent) }

#if d.summary != none or d.key.len() > 0 {
  heading(level: 1, numbering: none, t.summary)
  if d.summary != none { for p in d.summary { par(p) } }
  if d.key.len() > 0 {
    block(width: 100%, above: 12pt, fill: primary.transparentize(93%), inset: (x: 12pt, y: 10pt), radius: 3pt, {
      text(weight: 700, fill: primary, t.key)
      v(-2pt)
      list(..d.key)
    })
  }
}

#counter(heading).update(0)
#for sec in d.sections {
  heading(level: 1, numbering: "1", sec.title)
  block(above: 0pt, below: 10pt, sticky: true, text(size: 8.5pt, fill: muted, t.from + " " + sec.at))
  if sec.points.len() > 0 { list(..sec.points) }
  if sec.steps.len() > 0 {
    heading(level: 2, outlined: false, t.steps)
    for st in sec.steps {
      block(breakable: false, above: 11pt, below: 11pt, {
        par(hanging-indent: 24pt, {
          box(width: 24pt, box(fill: primary, inset: (x: 4pt, y: 2.5pt), radius: 2pt,
            text(size: 8.5pt, weight: 700, fill: paper, str(st.n))))
          st.text
        })
        if st.shot != none { pad(left: 24pt, shot(st.shot)) }
      })
    }
  }
  for s in sec.shots { shot(s) }
  if sec.notes.len() > 0 { note-box(t.notes, sec.notes, accent) }
}

#if d.decisions.len() > 0 {
  heading(level: 1, numbering: none, t.decisions)
  list(..d.decisions)
}
#if d.actions.len() > 0 {
  heading(level: 1, numbering: none, t.actions)
  list(..d.actions)
}
#if d.origin.len() > 0 {
  heading(level: 1, numbering: none, t.origin)
  grid(columns: (34%, 1fr), column-gutter: 10pt, row-gutter: 7pt,
    ..d.origin.map(r => (text(fill: muted, r.at(0)), r.at(1))).flatten())
}
#if d.transcript.len() > 0 {
  heading(level: 1, numbering: none, t.transcript)
  set text(size: 9pt)
  table(columns: (48pt, 1fr), stroke: (x, y) => (bottom: 0.4pt + hair), inset: (x: 4pt, y: 5pt),
    ..d.transcript.map(r => (text(fill: primary, r.at(0)), r.at(1))).flatten())
}
"""


def available() -> bool:
    try:
        import typst  # noqa: F401
        return True
    except ImportError:
        return False


def _font_list(slot: str, b: dict, root: Path) -> list[str]:
    f = b["fonts"][slot]
    base = TYPST_FONTS.get(f.get("family") or "Inter", ["Inter", "Liberation Sans"])
    if f.get("source") == "upload" and f.get("file"):
        p = brandmod.BRAND_DIR / f["file"]
        if p.suffix.lower() in (".ttf", ".otf") and p.is_file():
            try:
                from PIL import ImageFont
                fam = ImageFont.truetype(str(p), 12).getname()[0]
                (root / "fonts").mkdir(exist_ok=True)
                shutil.copy(p, root / "fonts" / p.name)
                return [fam] + base + ["DejaVu Sans"]
            except Exception as e:  # noqa: BLE001 - fonte ilegível: segue com a do sistema
                log.warning("fonte enviada ilegível (%s): %s", p.name, e)
    return base + ["DejaVu Sans"]


def _logo(b: dict, root: Path) -> tuple[str | None, bool]:
    if not b.get("logo"):
        return None, False
    p = brandmod.BRAND_DIR / b["logo"]
    if not p.is_file():
        return None, False
    ext = p.suffix.lower()
    if ext == ".svg":
        shutil.copy(p, root / "logo.svg")
        return "logo.svg", True
    from PIL import Image
    with Image.open(p) as im:
        w, h = im.size
        if ext == ".webp":
            im.save(root / "logo.png", "PNG")
            name = "logo.png"
        else:
            name = "logo" + ext
            shutil.copy(p, root / name)
    return name, (w / max(h, 1)) > 62 / 20


def _shot(src: Path, dest: Path, t: float, avail_mm: float, tidy: bool) -> dict | None:
    """Copia o print para a pasta do Typst e calcula a largura: a linha toda, ou menos se a imagem ficar alta demais."""
    from PIL import Image
    try:
        with Image.open(src) as im:
            im = im.convert("RGB")
            if tidy:
                im = shots.tidy(im)
            im.save(dest, "JPEG", quality=85)
            w, h = im.size
    except OSError:
        return None
    width = avail_mm
    if width * h / max(w, 1) > MAX_SHOT_H_MM:
        width = MAX_SHOT_H_MM * w / max(h, 1)
    return {"path": dest.name, "t": fmt_time(t), "w_mm": round(width, 1)}


def build(vdir: Path, doc: dict, b: dict, ui: dict, pretty_date: str,
          fmt: str = "pdf", ppi: float | None = None):
    """Monta o PDF de um documento com relatório da IA (ou as páginas em PNG, para a prévia). Lança exceção se algo falhar."""
    import typst

    report = doc["report"]
    lay, c = b["layout"], b["colors"]
    lang = b["writing"]["language"]
    lab = LABELS.get(lang, LABELS["pt-BR"])
    page = lay["page"] if lay["page"] in CONTENT_W_MM else "A4"
    title = report.get("titulo") or doc["name"]
    show_frames = lay["show"]["frames"]

    with tempfile.TemporaryDirectory(prefix="docrec-typst-") as tmp:
        root = Path(tmp)
        logo, logo_wide = _logo(b, root)
        dz = None
        if lay["cover"] and lay["doczin"]:
            (root / "doczin.svg").write_text(
                doczin.svg("happy", body=c["primary"], face=c["background"], size=None, animate=False), encoding="utf-8")
            dz = "doczin.svg"

        sections = []
        for i, sec in enumerate(report.get("secoes", []), 1):
            steps, notes = [], list(sec.get("observacoes") or [])
            for n, p in enumerate(sec.get("passos", []), 1):
                text = (p.get("texto", "") if isinstance(p, dict) else str(p)).strip()
                sh = None
                if show_frames and isinstance(p, dict) and p.get("img") and (vdir / p["img"]).is_file():
                    sh = _shot(vdir / p["img"], root / f"s{i}_{n}.jpg", p.get("img_t") or p.get("inicio") or 0,
                               CONTENT_W_MM[page] - 9, tidy=False)
                steps.append({"n": n, "text": text, "shot": sh})
                if any(u in text.lower() for u in UNCLEAR):
                    when = p.get("inicio") if isinstance(p, dict) else None
                    notes.append(lab["unclear_step"].format(n=n, t=fmt_time(when if when is not None else sec["inicio"])))
            if any(any(u in str(pt).lower() for u in UNCLEAR) for pt in sec.get("pontos", [])):
                notes.append(lab["unclear_point"].format(t=fmt_time(sec["inicio"])))
            extra = []
            if show_frames and not any(s["shot"] for s in steps):
                for j, im in enumerate(sec.get("_imgs", [])):
                    if im.get("file") and (vdir / im["file"]).is_file():
                        sh = _shot(vdir / im["file"], root / f"f{i}_{j}.jpg", im["t"], CONTENT_W_MM[page], tidy=True)
                        if sh:
                            extra.append(sh)
            sections.append({"title": sec["titulo"], "at": fmt_time(sec["inicio"]),
                             "points": [str(x) for x in sec.get("pontos", [])], "steps": steps,
                             "shots": extra, "notes": notes})

        meta = doc["meta"]
        show = lay["show"]
        origin = []
        if show["metadata"]:
            origin = [[ui["source"], doc.get("name") or ""], [ui["duration"], fmt_time(meta["duration"])]]
            if meta.get("creation_time"):
                origin.append([ui["recorded"], str(meta["creation_time"])])
        summary = None
        if show["summary"] and report.get("resumo"):
            summary = [p.strip() for p in report["resumo"].split("\n") if p.strip()]
        short = title if len(title) <= 70 else title[:67].rstrip() + "…"
        data = {
            "title": title, "short_title": short, "company": b["company"] or "",
            "kind": ui["kinds"].get(report.get("tipo", "geral"), ui["doc"]),
            "lang": lang[:2], "region": (lang[3:5].lower() if len(lang) > 3 else None),
            "paper": "us-letter" if page == "Letter" else "a4",
            "colors": c, "font_body": _font_list("body", b, root), "font_head": _font_list("heading", b, root),
            "logo": logo, "logo_wide": logo_wide, "doczin": dz, "cover": bool(lay["cover"]),
            "cover_rows": [[lab["recorded"], doc.get("name") or ""], [lab["duration"], fmt_time(meta["duration"])],
                           [lab["date"], pretty_date]],
            "cover_foot": lay["footer"] or b["company"] or "",
            "footer": lay["footer"] or b["company"] or "",
            "toc": len(sections) >= 2,
            "warnings": [w for w in doc.get("warnings") or [] if w],
            "summary": summary, "key": [str(x) for x in report.get("pontos_chave", [])] if show["summary"] else [],
            "sections": sections,
            "decisions": [str(x) for x in report.get("decisoes", [])],
            "actions": [str(x) for x in report.get("acoes", [])],
            "origin": origin,
            "transcript": ([[fmt_time(s["start"]), s["text"]] for s in doc.get("segments") or []]
                           if show["transcript"] else []),
            "labels": {**lab, "page": ui["page"], "of": ui["of"], "summary": ui["summary"], "key": ui["key"],
                       "steps": ui["steps"], "decisions": ui["decisions"], "actions": ui["actions"],
                       "origin": ui["origin"], "transcript": ui["transcript"], "warnings": ui["warnings"]},
        }
        (root / "data.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        (root / "main.typ").write_text(TEMPLATE, encoding="utf-8")
        fonts = [str(root / "fonts")] if (root / "fonts").is_dir() else []
        return typst.compile(str(root / "main.typ"), root=str(root), font_paths=fonts, format=fmt, ppi=ppi,
                             timestamp=int(doc.get("generated", datetime.now()).timestamp()))

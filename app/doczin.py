"""Doczin, o mascote do DocRec: uma folha de papel com dois pontos de olho. Um único desenho, em vários estados."""
import re

STATES = ("happy", "working", "sad", "sleep", "wow")

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _shade(hex_color: str, factor: float) -> str:
    """Escurece (factor<1) ou clareia (>1) uma cor #rrggbb."""
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    if factor <= 1:
        r, g, b = (int(c * factor) for c in (r, g, b))
    else:
        r, g, b = (int(c + (255 - c) * (factor - 1)) for c in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


def svg(state: str = "happy", body: str = "#4f46e5", face: str = "#ffffff", size: int | None = 96,
        animate: bool = True) -> str:
    state = state if state in STATES else "happy"
    body = body if _HEX.match(body) else "#4f46e5"
    face = face if _HEX.match(face) else "#ffffff"
    fold = _shade(body, 0.72)
    dims = f' width="{size}" height="{size}"' if size else ""

    eyes = f'<circle class="dz-eye" cx="46" cy="64" r="5.5" fill="{face}"/><circle class="dz-eye" cx="74" cy="64" r="5.5" fill="{face}"/>'
    stroke = f'fill="none" stroke="{face}" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"'
    extra = ""
    if state == "happy":
        mouth = f'<path d="M51 80 Q60 89 69 80" {stroke}/>'
    elif state == "working":
        mouth = f'<path d="M53 82 H67" {stroke}/>'
        extra = (f'<g fill="{face}"><circle class="dz-d1" cx="48" cy="96" r="2.6"/>'
                 f'<circle class="dz-d2" cx="60" cy="96" r="2.6"/><circle class="dz-d3" cx="72" cy="96" r="2.6"/></g>')
    elif state == "sad":
        mouth = f'<path d="M51 88 Q60 79 69 88" {stroke}/>'
    elif state == "wow":
        mouth = f'<ellipse cx="60" cy="83" rx="4.2" ry="5" fill="{face}"/>'
    else:  # sleep
        eyes = (f'<path d="M40 65 Q46 70 52 65" {stroke}/><path d="M68 65 Q74 70 80 65" {stroke}/>')
        mouth = f'<path d="M55 82 H65" {stroke}/>'
        extra = (f'<g fill="{body}" font-family="Inter,Arial,sans-serif" font-weight="700">'
                 f'<text class="dz-z1" x="96" y="26" font-size="13">z</text><text class="dz-z2" x="106" y="14" font-size="10">z</text></g>')

    css = ""
    if animate:
        css = (
            "<style>"
            ".dz-eye{transform-box:fill-box;transform-origin:center;animation:dz-blink 4.2s infinite}"
            "@keyframes dz-blink{0%,92%,100%{transform:scaleY(1)}95%{transform:scaleY(.1)}}"
            ".dz-d1,.dz-d2,.dz-d3{animation:dz-dot 1.2s infinite}.dz-d2{animation-delay:.2s}.dz-d3{animation-delay:.4s}"
            "@keyframes dz-dot{0%,80%,100%{opacity:.25}40%{opacity:1}}"
            ".dz-z1,.dz-z2{animation:dz-z 2.4s infinite}.dz-z2{animation-delay:.8s}"
            "@keyframes dz-z{0%{opacity:0}40%{opacity:1}100%{opacity:0}}"
            "</style>"
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"{dims} role="img" aria-label="Doczin">{css}'
        f'<ellipse cx="59" cy="112" rx="28" ry="3.5" fill="#000" opacity=".12"/>'
        f'<path d="M30 10 H74 L100 36 V96 A12 12 0 0 1 88 108 H30 A12 12 0 0 1 18 96 V22 A12 12 0 0 1 30 10 Z" fill="{body}"/>'
        f'<path d="M74 10 V28 A8 8 0 0 0 82 36 H100 Z" fill="{fold}"/>'
        f"{eyes}{mouth}{extra}</svg>"
    )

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
    ring = _shade(body, 1.55)
    dims = f' width="{size}" height="{size}"' if size else ""

    eyes = f'<circle class="dz-eye" cx="46" cy="64" r="5.5" fill="{face}"/><circle class="dz-eye" cx="74" cy="64" r="5.5" fill="{face}"/>'
    stroke = f'fill="none" stroke="{face}" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round"'
    extra = ""
    if state == "happy":
        mouth = f'<path d="M51 80 Q60 89 69 80" {stroke}/>'
    elif state == "working":
        mouth = f'<path d="M53 82 H67" {stroke}/>'
        extra = (f'<g fill="{face}"><circle class="dz-d1" cx="46" cy="97" r="3.4"/>'
                 f'<circle class="dz-d2" cx="60" cy="97" r="3.4"/><circle class="dz-d3" cx="74" cy="97" r="3.4"/></g>'
                 f'<circle class="dz-spin" cx="104" cy="20" r="9" fill="none" stroke="{ring}" stroke-width="4" '
                 f'stroke-linecap="round" stroke-dasharray="28 60"/>'
                 f'<circle cx="104" cy="20" r="9" fill="none" stroke="{ring}" stroke-width="4" opacity=".18"/>')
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
        # Movimento: flutua sempre; no estado "working" balança rápido, olha de um lado ao outro,
        # os pontinhos pulam e um girador de carregamento roda no canto.
        busy = state == "working"
        css = (
            "<style>"
            ".dz-all{transform-box:fill-box;transform-origin:50% 100%;"
            + ("animation:dz-work .9s ease-in-out infinite}" if busy else
               "animation:dz-float 3.2s ease-in-out infinite}" if state != "sleep" else
               "animation:dz-breathe 4s ease-in-out infinite}")
            + ".dz-shadow{transform-box:fill-box;transform-origin:center;animation:dz-shadow "
            + ("0.9s" if busy else "3.2s") + " ease-in-out infinite}"
            "@keyframes dz-float{0%,100%{transform:translateY(0) rotate(0)}25%{transform:translateY(-5px) rotate(-2.5deg)}"
            "50%{transform:translateY(-8px) rotate(0)}75%{transform:translateY(-4px) rotate(2.5deg)}}"
            "@keyframes dz-work{0%,100%{transform:translateY(0) rotate(-3deg)}50%{transform:translateY(-7px) rotate(3deg)}}"
            "@keyframes dz-breathe{0%,100%{transform:scale(1)}50%{transform:scale(1.025,.98)}}"
            "@keyframes dz-shadow{0%,100%{transform:scaleX(1);opacity:.14}50%{transform:scaleX(.7);opacity:.07}}"
            ".dz-eye{transform-box:fill-box;transform-origin:center;animation:dz-blink 3.6s infinite}"
            "@keyframes dz-blink{0%,92%,100%{transform:scaleY(1)}95%{transform:scaleY(.1)}}"
            + (".dz-eyes{animation:dz-look 1.8s ease-in-out infinite}"
               "@keyframes dz-look{0%,100%{transform:translateX(-4px)}50%{transform:translateX(4px)}}"
               ".dz-d1,.dz-d2,.dz-d3{transform-box:fill-box;transform-origin:center;animation:dz-dot .9s ease-in-out infinite}"
               ".dz-d2{animation-delay:.15s}.dz-d3{animation-delay:.3s}"
               "@keyframes dz-dot{0%,100%{transform:translateY(0);opacity:.35}40%{transform:translateY(-6px);opacity:1}}"
               ".dz-spin{transform-box:fill-box;transform-origin:center;animation:dz-rot .8s linear infinite}"
               "@keyframes dz-rot{to{transform:rotate(360deg)}}" if busy else "")
            + ".dz-z1,.dz-z2{animation:dz-z 2.4s infinite}.dz-z2{animation-delay:.8s}"
            "@keyframes dz-z{0%{opacity:0}40%{opacity:1}100%{opacity:0}}"
            "@media (prefers-reduced-motion:reduce){.dz-all,.dz-shadow,.dz-eyes,.dz-spin,.dz-d1,.dz-d2,.dz-d3{animation:none}}"
            "</style>"
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"{dims} role="img" aria-label="Doczin">{css}'
        f'<ellipse class="dz-shadow" cx="59" cy="112" rx="28" ry="3.5" fill="#000" opacity=".12"/>'
        f'<g class="dz-all">'
        f'<path d="M30 10 H74 L100 36 V96 A12 12 0 0 1 88 108 H30 A12 12 0 0 1 18 96 V22 A12 12 0 0 1 30 10 Z" fill="{body}"/>'
        f'<path d="M74 10 V28 A8 8 0 0 0 82 36 H100 Z" fill="{fold}"/>'
        f'<g class="dz-eyes">{eyes}</g>{mouth}{extra}</g></svg>'
    )

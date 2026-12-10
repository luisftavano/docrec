"""Resumo por IA (Claude) a partir da transcrição. Opcional. O jeito de escrever vem do estilo da empresa."""
import base64
from pathlib import Path

from . import config
from .media import fmt_time

LANGS = {"pt-BR": "português do Brasil", "en": "inglês", "es": "espanhol"}
TONES = {"formal": "tom formal e técnico", "neutro": "tom neutro e claro",
         "descontraido": "tom leve e direto, sem gírias"}
DETAILS = {"curto": "resumo de 2 a 3 frases e no máximo 5 tópicos",
           "medio": "resumo de 3 a 6 frases e os tópicos principais",
           "detalhado": "resumo de 6 a 10 frases e tópicos detalhados"}
SECTIONS = {
    "resumo": ("Resumo", "(o resumo do conteúdo)"),
    "topicos": ("Tópicos", "(lista com o horário [hh:mm:ss] em que cada assunto começa)"),
    "decisoes": ("Decisões e pendências", "(só se houver; senão escreva que nada foi identificado)"),
    "termos": ("Nomes e termos citados", "(pessoas, empresas, sistemas, números importantes)"),
}

LONG_LIMIT = 60_000
CHUNK_CHARS = 30_000


def build_prompt(name: str, duration: float, writing: dict | None) -> str:
    w = writing or {}
    wanted = w.get("sections") or {k: True for k in SECTIONS}
    chosen = [k for k in SECTIONS if wanted.get(k)] or ["resumo"]
    parts = [
        "Você documenta vídeos para que alguém ache o que precisa sem assistir.",
        f"Escreva em {LANGS.get(w.get('language'), LANGS['pt-BR'])}, em markdown, "
        f"com {TONES.get(w.get('tone'), TONES['neutro'])}.",
        f"Nível de detalhe: {DETAILS.get(w.get('detail'), DETAILS['medio'])}.",
        "Use exatamente estas seções, nesta ordem, cada uma com título de nível 2 (##), "
        "escrito no idioma escolhido:",
    ]
    parts += [f"## {SECTIONS[k][0]}\n{SECTIONS[k][1]}" for k in chosen]
    parts.append("Regras: use só o que está na transcrição ou nas imagens; se algo não consta, não invente.")
    if w.get("instructions"):
        parts.append("Instruções adicionais da empresa (siga, desde que não contradigam as regras acima):\n"
                     + w["instructions"])
    parts.append(f"Nome do arquivo: {name}\nDuração: {fmt_time(duration)}")
    return "\n\n".join(parts) + "\n"


def available() -> bool:
    return bool(config.ANTHROPIC_API_KEY)


def _client():
    import anthropic
    return anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, max_retries=3, timeout=300.0)


def _ask(client, content: list[dict], max_tokens: int = 2000) -> str:
    msg = client.messages.create(
        model=config.ANTHROPIC_MODEL, max_tokens=max_tokens,
        messages=[{"role": "user", "content": content}],
    )
    return "".join(b.text for b in msg.content if b.type == "text").strip()


def _chunks(lines: list[str]) -> list[str]:
    out, cur, size = [], [], 0
    for line in lines:
        if size + len(line) > CHUNK_CHARS and cur:
            out.append("\n".join(cur))
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        out.append("\n".join(cur))
    return out


def summarize(name: str, duration: float, segments: list[dict], frame_paths: list[Path],
              writing: dict | None = None) -> str:
    client = _client()
    header = build_prompt(name, duration, writing)
    lines = [f"[{fmt_time(s['start'])}] {s['text']}" for s in segments]
    text = "\n".join(lines)

    if len(text) > LONG_LIMIT:
        partials = []
        for i, part in enumerate(_chunks(lines), 1):
            partials.append(f"### Parte {i}\n" + _ask(client, [{"type": "text", "text":
                "Resuma em tópicos, mantendo os horários [hh:mm:ss] de cada assunto, esta parte da "
                f"transcrição de um vídeo:\n\n{part}"}], max_tokens=1500))
        text = "Notas das partes da transcrição (já resumidas):\n\n" + "\n\n".join(partials)

    content: list[dict] = []
    for p in frame_paths:
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg",
            "data": base64.b64encode(p.read_bytes()).decode()}})
    body = header + ("\nTranscrição:\n" + text if text else "\n(Sem fala transcrita.)")
    if frame_paths:
        body += "\n\nAs imagens anexas são quadros do vídeo em intervalos regulares; use-as para descrever o que aparece."
    content.append({"type": "text", "text": body})
    return _ask(client, content)

"""Documento estruturado por IA: resumo, pontos-chave e seções com o horário de cada assunto.

A transcrição é lida por partes (anotações) e depois condensada num relatório em JSON:
  {titulo, resumo, pontos_chave[], secoes[{titulo, inicio(s), fim(s), pontos[], passos[]}],
   decisoes[], acoes[]}  (sem glossário: o usuário achou enfeite)
Os prints do vídeo são encaixados em cada seção pelo render, usando o horário de início/fim.
"""
import json
import logging
import re
import time

import httpx

from . import config
from .media import fmt_time

log = logging.getLogger("docrec.summarize")

LANGS = {"pt-BR": "português do Brasil", "en": "inglês", "es": "espanhol"}
TONES = {"formal": "tom formal e técnico", "neutro": "tom neutro e claro",
         "descontraido": "tom leve e direto, sem gírias"}
DETAILS = {
    "curto": "Seja enxuto: 3 a 6 seções, 2 a 4 pontos por seção.",
    "medio": "Nível médio: 5 a 10 seções, 3 a 6 pontos por seção.",
    "detalhado": "Seja detalhado: 8 a 16 seções, 4 a 8 pontos por seção explicando bem cada assunto.",
}
DOC_TYPES = {
    "geral": ("um vídeo", "Documente o conteúdo: o que foi apresentado e explicado, em ordem."),
    "aula": ("uma aula", "Documente como material de estudo: conceitos, definições, exemplos, fórmulas e o raciocínio do "
             "professor. Os pontos-chave são o que o aluno precisa lembrar."),
    "reuniao": ("uma reunião", "Documente como ata: contexto, assuntos discutidos e o que foi dito sobre cada um. "
                "Registre as decisões e as ações (quem faz o quê e prazos) quando mencionados."),
    "treinamento": ("um treinamento ou demonstração de ferramenta", "Documente para ensinar usuários: o que a ferramenta faz, "
                    "como usá-la passo a passo (em 'passos', na ordem), onde clicar, regras e cuidados, erros comuns."),
}
LONG_LIMIT = {"anthropic": 90_000, "openai": 14_000}
CHUNK_CHARS = {"anthropic": 40_000, "openai": 9_000}
# Tamanho máximo das anotações no passo final. Na Groq grátis o limite por minuto conta
# entrada + max_tokens, então o pedido final precisa caber em ~10 mil tokens.
FINAL_CHARS = {"anthropic": 60_000, "openai": 13_000}
FINAL_TOKENS = {"anthropic": 5000, "openai": 3000}
# Modelo de texto padrão na Groq (o llama-3.3-70b-versatile foi desligado em 2026).
GROQ_FALLBACK_MODEL = "openai/gpt-oss-120b"
_model_override: str | None = None


class LLMError(Exception):
    pass


# ----------------------------------------------------------------- provedor

def provider() -> str | None:
    p = config.LLM_PROVIDER
    if p == "none":
        return None
    if p in ("auto", "anthropic") and config.ANTHROPIC_API_KEY:
        return "anthropic"
    if p in ("auto", "openai") and _openai_settings()[1]:
        return "openai"
    return None


def _openai_settings() -> tuple[str, str, str]:
    """(base_url, api_key, model). Reaproveita a chave da Groq da transcrição quando for o caso."""
    groq = "groq.com" in config.TRANSCRIBE_BASE_URL
    base = config.LLM_BASE_URL or (config.TRANSCRIBE_BASE_URL if groq else "https://api.openai.com/v1")
    key = config.LLM_API_KEY or (config.TRANSCRIBE_API_KEY if (groq and not config.LLM_BASE_URL) else "")
    model = config.LLM_MODEL or (GROQ_FALLBACK_MODEL if "groq.com" in base else "gpt-4o-mini")
    return base, key, model


def available() -> bool:
    return provider() is not None


def describe() -> str:
    p = provider()
    if p == "anthropic":
        return f"Claude ({config.ANTHROPIC_MODEL}; chat: {config.ANTHROPIC_CHAT_MODEL})"
    if p == "openai":
        base, _, model = _openai_settings()
        return f"{model} ({'Groq' if 'groq.com' in base else base})"
    return ""


_anthropic_client = None


def _anthropic():
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic
        _anthropic_client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, max_retries=4, timeout=600.0)
    return _anthropic_client


def _ask_anthropic(prompt: str, max_tokens: int, system: str | None = None, messages: list | None = None,
                   chat: bool = False) -> str:
    """Pede ao Claude. O raciocínio conta no limite de tokens, por isso a folga e o streaming.
    chat=True usa o modelo barato do chat (Haiku); o resto usa o modelo dos documentos (ANTHROPIC_MODEL)."""
    import anthropic
    model = config.ANTHROPIC_CHAT_MODEL if chat else config.ANTHROPIC_MODEL
    effort = config.ANTHROPIC_CHAT_EFFORT if chat else config.ANTHROPIC_EFFORT
    kwargs = dict(model=model, max_tokens=max(16000, max_tokens * 4),
                  messages=messages or [{"role": "user", "content": prompt}],
                  output_config={"effort": effort})
    if system:
        kwargs["system"] = system
    if model in FALLBACK_MODELS:
        kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    try:
        with _anthropic().beta.messages.stream(**kwargs) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise LLMError("A chave da Anthropic foi recusada. Confira ANTHROPIC_API_KEY no Railway.") from e
    except anthropic.PermissionDeniedError as e:
        raise LLMError(f"A Anthropic negou o pedido: {e.message[:200]}") from e
    except anthropic.RateLimitError as e:
        raise LLMError("A Anthropic pediu para esperar (limite de uso). Tente de novo em alguns minutos.") from e
    except anthropic.BadRequestError as e:
        raise LLMError(f"A Anthropic recusou o pedido: {e.message[:200]}") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"A Anthropic respondeu com erro ({e.status_code}). Tente de novo mais tarde.") from e
    except anthropic.APIConnectionError as e:
        raise LLMError("Não consegui falar com a Anthropic (rede). Tente de novo.") from e
    if msg.stop_reason == "refusal":
        raise LLMError("O Claude recusou este pedido.")
    text = "".join(b.text for b in msg.content if b.type == "text").strip()
    if msg.stop_reason == "max_tokens" and not text:
        raise LLMError("A resposta do Claude ficou grande demais e foi cortada.")
    return text


# modelos que aceitam o desvio automático para outro modelo quando um pedido é recusado
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2", "claude-sonnet-5-5"}


def _model_gone(r) -> bool:
    if r.status_code not in (400, 404):
        return False
    t = r.text.lower()
    return "model" in t and any(w in t for w in ("decommission", "not found", "does not exist", "not_found", "deprecat"))


def _ask_openai(prompt: str, max_tokens: int) -> str:
    global _model_override
    base, key, model = _openai_settings()
    model = _model_override or model
    last = ""
    for attempt in range(8):
        body = {"model": model, "temperature": 0.2, "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}]}
        if model.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"
        try:
            r = httpx.post(f"{base}/chat/completions", json=body, timeout=300.0,
                           headers={"Authorization": f"Bearer {key}"})
        except httpx.HTTPError as e:
            last = str(e)
            time.sleep(min(5 * (attempt + 1), 30))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            last = f"HTTP {r.status_code}"
            try:
                wait = float(r.headers.get("retry-after", "") or 0)
            except ValueError:
                wait = 0
            time.sleep(min(max(wait, 4 * (attempt + 1)), 65))
            continue
        if _model_gone(r) and "groq.com" in base and model != GROQ_FALLBACK_MODEL and not config.LLM_MODEL:
            log.warning("modelo %s indisponível na Groq; usando %s", model, GROQ_FALLBACK_MODEL)
            model = _model_override = GROQ_FALLBACK_MODEL
            continue
        if r.status_code >= 400:
            raise LLMError(f"A API de texto recusou o pedido ({r.status_code}): {r.text[:200]}")
        return (r.json()["choices"][0]["message"]["content"] or "").strip()
    raise LLMError(f"A API de texto não respondeu após várias tentativas ({last}). Pode ser o limite diário do plano grátis.")


def _ask_json(prompt: str, max_tokens: int = 3500) -> dict:
    ask = _ask_anthropic if provider() == "anthropic" else _ask_openai
    last_err = ""
    for _ in range(2):
        text = ask(prompt + ("\n\nIMPORTANTE: sua resposta anterior não era JSON válido. Responda só o JSON." if last_err else ""),
                   max_tokens)
        try:
            return _parse_json(text)
        except ValueError as e:
            last_err = str(e)
    raise LLMError(f"A IA não devolveu um JSON válido ({last_err}).")


def _parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("sem chaves")
    try:
        data = json.loads(text[a:b + 1])
    except json.JSONDecodeError as e:
        raise ValueError(str(e)) from e
    if not isinstance(data, dict):
        raise ValueError("não é objeto")
    return data


# ----------------------------------------------------------------- prompts

def _style(writing: dict | None) -> str:
    w = writing or {}
    parts = [f"Escreva em {LANGS.get(w.get('language'), LANGS['pt-BR'])}, com {TONES.get(w.get('tone'), TONES['neutro'])}.",
             DETAILS.get(w.get("detail"), DETAILS["medio"])]
    sec = w.get("sections") or {}
    if sec.get("decisoes") is False:
        parts.append('Deixe "decisoes" e "acoes" como listas vazias.')
    vocab = [t.strip() for t in re.split(r"[,;\n]+", w.get("vocabulary") or "") if t.strip()]
    if vocab:
        parts.append("Grafia correta de nomes e termos da empresa (use exatamente assim): " + ", ".join(vocab) + ".")
    if w.get("instructions"):
        parts.append("Instruções adicionais da empresa (siga, desde que não contradigam as regras): " + w["instructions"])
    return "\n".join(parts)


def _intro(doc_type: str, context: str) -> str:
    label, how = DOC_TYPES.get(doc_type, DOC_TYPES["geral"])
    out = f"Você transforma a transcrição de {label} em documentação útil para quem não assistiu.\n{how}\n"
    if context.strip():
        out += ("\nCONTEXTO E OBJETIVO informados pelo usuário (use para decidir o que enfatizar e como escrever; "
                f"não os repita literalmente):\n{context.strip()}\n")
    return out


TRANSCRIPT_NOTE = """A transcrição é automática e tem erros de reconhecimento: palavras trocadas por outras de som parecido,
nomes de sistemas e telas escritos errado (ex.: "TOTS" ou "TOC" no lugar de "TOTVS"). Corrija pelo contexto e escreva
os nomes do jeito certo. Quando um nome de tela, campo ou valor que importa não der para entender, escreva
"(não ficou claro no vídeo)" no lugar dele, em vez de adivinhar."""

WRITING_RULES = """Como escrever: o documento deve parecer escrito por um analista da empresa, num padrão sóbrio de manual
interno. Frases diretas e impessoais. Sem adjetivos de propaganda ("poderoso", "essencial", "fundamental"), sem frases de
enchimento ("Neste documento veremos", "É importante destacar", "Em resumo"), sem exclamações e sem emojis.
Escreva só o que foi dito ou mostrado no vídeo. Não complete com o que você sabe sobre o sistema por fora, não suponha
valores, nomes ou motivos. Se o vídeo deixou algo em aberto, diga isso em uma frase em vez de preencher."""

STEP_RULES = """Quando o vídeo mostra como usar um sistema ou ferramenta (telas, menus, botões, campos, filtros), registre
CADA ação em "passos", na ordem em que é feita, com o horário [hh:mm:ss] em que aparece na fala. Escreva cada passo como
uma ordem curta e concreta que a pessoa consiga seguir sozinha, com o nome do menu, botão ou campo, por exemplo:
"Abra Back Office > Estoque > Produtos/Serviços", "Clique no botão + para incluir um item",
"No campo Código, use a máscara 0001". Nada de passos vagos ("acesse o sistema", "veja a tela")."""

MAP_RULES = """Cada tópico é um assunto distinto. "pontos" registra O QUE FOI EXPLICADO, de forma concreta e autossuficiente
(conceitos, regras, exemplos, números, nomes de telas/campos/ferramentas), em frases completas escritas por você, não
trechos soltos da fala. Ignore cumprimentos, conversa paralela (quem compartilha a tela, links por WhatsApp, áudio
falhando) e falhas técnicas. Não invente nada que não esteja na transcrição.\n""" + STEP_RULES + "\n" + TRANSCRIPT_NOTE + "\n" + WRITING_RULES


def _map_prompt(doc_type: str, context: str, part: str) -> str:
    return (_intro(doc_type, context) +
            "\nVocê recebe UMA PARTE da transcrição, com o horário [hh:mm:ss] de cada fala. Extraia anotações. "
            "Responda SOMENTE um JSON neste formato:\n"
            '{"topicos":[{"titulo":"...","inicio":"hh:mm:ss","pontos":["..."],'
            '"passos":[{"texto":"...","inicio":"hh:mm:ss"}]}],'
            '"decisoes":["..."],"acoes":["..."]}\n'
            '("passos" só quando alguém mostra como fazer algo; senão lista vazia.)\n' + MAP_RULES +
            f"\n\nTRANSCRIÇÃO (parte):\n{part}")


FINAL_SCHEMA = ('{"titulo":"título curto e claro do documento","resumo":"um parágrafo de 2 a 4 frases: o que o vídeo ensina ou trata",'
                '"pontos_chave":["..."],'
                '"secoes":[{"titulo":"...","inicio":"hh:mm:ss","pontos":["explicação concreta..."],'
                '"passos":[{"texto":"...","inicio":"hh:mm:ss"}],"observacoes":["..."]}],'
                '"decisoes":["..."],"acoes":["..."]}')
# Partindo das anotações, os passos já vêm prontos (com horário) e são encaixados nas seções pelo horário;
# o modelo só organiza as seções, o que cabe no limite de tokens da Groq grátis.
FINAL_SCHEMA_NOTES = ('{"titulo":"título curto e claro do documento","resumo":"um parágrafo de 2 a 4 frases: o que o vídeo ensina ou trata",'
                      '"pontos_chave":["..."],'
                      '"secoes":[{"titulo":"...","inicio":"hh:mm:ss","pontos":["..."],"observacoes":["..."]}],'
                      '"decisoes":["..."],"acoes":["..."]}')


def _final_prompt(doc_type: str, context: str, writing: dict | None, name: str, duration: float,
                  material: str, from_notes: bool) -> str:
    what = ("ANOTAÇÕES extraídas de cada parte da transcrição (com horários)" if from_notes
            else "TRANSCRIÇÃO (com o horário [hh:mm:ss] de cada fala)")
    if from_notes:
        steps = ('- Os passos de cada procedimento já estão nas anotações e entram sozinhos no documento, pelo horário. '
                 'Por isso, quando uma seção é um procedimento, "pontos" traz só 1 a 3 regras ou cuidados importantes, '
                 'sem repetir os passos. Comece cada seção no horário do primeiro passo dela.\n')
    else:
        steps = ('- "passos": quando a seção mostra como usar um sistema, liste cada ação na ordem, com o horário. '
                 'Nesse caso "pontos" traz só 1 a 3 regras ou cuidados importantes, sem repetir os passos. '
                 'Sem procedimento, lista vazia.\n' + STEP_RULES + "\n")
    return (_intro(doc_type, context) + "\n" + _style(writing) +
            "\n\nMonte o documento final. Responda SOMENTE um JSON neste formato:\n" +
            (FINAL_SCHEMA_NOTES if from_notes else FINAL_SCHEMA) +
            '\n\nRegras:\n- "secoes" em ordem cronológica; cada uma com o "inicio" (hh:mm:ss) em que o assunto começa; '
            "junte tópicos parecidos em vez de repetir. Deixe de fora conversa paralela (quem compartilha a tela, "
            "envio de links, problemas de áudio).\n"
            '- Títulos de seção dizem a tarefa ou o assunto, ex.: "Cadastrar um equipamento no grupo certo".\n'
            '- "pontos" explica o que foi dito naquela seção, de modo que o leitor aprenda sem ver o vídeo.\n' + steps +
            '- "observacoes": o que o vídeo deixa em aberto naquela seção (um valor ou campo que não aparece, uma tela '
            'cortada, uma fala que não dá para entender, uma etapa pulada), uma frase curta cada, para o leitor saber '
            'onde conferir. Se nada ficou em aberto, lista vazia.\n'
            '- "pontos_chave": no máximo 5 regras ou cuidados que valem para o vídeo inteiro e foram ditos com clareza. '
            'Não repita o resumo nem os títulos. Se não houver, lista vazia.\n'
            '- "decisoes" e "acoes": só o que foi decidido ou combinado de forma explícita (quem faz o quê). Num '
            'treinamento isso costuma não existir; então as listas ficam vazias.\n'
            "- Use só o que consta no material; se algo não foi dito, não invente. Listas sem conteúdo ficam vazias.\n"
            "- " + WRITING_RULES.replace("\n", " ") + "\n"
            "- " + TRANSCRIPT_NOTE.replace("\n", " ") + "\n"
            f"\nArquivo: {name}\nDuração: {fmt_time(duration)}\n\n{what}:\n{material}")


# ----------------------------------------------------------------- tratamento do resultado

def to_seconds(v) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    if not isinstance(v, str):
        return None
    m = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", v)
    if not m:
        try:
            return float(v)
        except ValueError:
            return None
    a, b, c = int(m.group(1)), int(m.group(2)), m.group(3)
    return a * 3600 + b * 60 + int(c) if c is not None else a * 60 + b


def _strs(v) -> list[str]:
    if isinstance(v, str):
        v = [v]
    return [re.sub(r"\s+", " ", x).strip() for x in (v or []) if isinstance(x, (str, int, float)) and str(x).strip()]


def _steps(v) -> list[dict]:
    """Passos como [{"texto", "inicio"}]; aceita também a forma antiga (lista de textos)."""
    out = []
    for x in v or []:
        if isinstance(x, dict):
            text, t = x.get("texto") or x.get("text") or x.get("passo") or "", to_seconds(x.get("inicio"))
        else:
            text, t = x, None
        text = re.sub(r"\s+", " ", str(text)).strip()
        if text and (not out or out[-1]["texto"].lower() != text.lower()):
            step = {"texto": text, "inicio": t}
            for k in ("img", "img_t"):
                if isinstance(x, dict) and x.get(k) is not None:
                    step[k] = x[k]
            out.append(step)
    return out


def step_text(p) -> str:
    return p.get("texto", "") if isinstance(p, dict) else str(p)


def _terms(v) -> list[dict]:
    out = []
    for t in v or []:
        if isinstance(t, dict) and str(t.get("termo", "")).strip():
            out.append({"termo": str(t["termo"]).strip(), "definicao": str(t.get("definicao", "")).strip()})
    return out


def normalize(raw: dict, duration: float, name: str) -> dict:
    secs = []
    for s in raw.get("secoes") or raw.get("topicos") or []:
        if not isinstance(s, dict) or not str(s.get("titulo", "")).strip():
            continue
        t = to_seconds(s.get("inicio"))
        secs.append({"titulo": str(s["titulo"]).strip(), "inicio": max(0.0, min(t or 0.0, duration or 1e9)),
                     "pontos": _strs(s.get("pontos")), "passos": _steps(s.get("passos")),
                     "observacoes": _strs(s.get("observacoes"))})
    secs.sort(key=lambda s: s["inicio"])
    for i, s in enumerate(secs):
        s["fim"] = secs[i + 1]["inicio"] if i + 1 < len(secs) else max(duration, s["inicio"] + 1)
    return {"titulo": str(raw.get("titulo") or "").strip() or name,
            "resumo": str(raw.get("resumo") or "").strip(),
            "pontos_chave": _strs(raw.get("pontos_chave")),
            "secoes": secs, "decisoes": _strs(raw.get("decisoes")), "acoes": _strs(raw.get("acoes")),
            "glossario": []}


def _from_notes(notes: dict, duration: float, name: str) -> dict:
    """Se o passo final falhar, o documento sai direto das anotações (menos polido, mas completo)."""
    first = [p for t in notes["topicos"][:3] for p in t.get("pontos", [])[:1]]
    raw = {"titulo": name, "resumo": " ".join(first[:3]),
           "pontos_chave": [t["titulo"] for t in notes["topicos"][:8]],
           "secoes": notes["topicos"], "decisoes": notes["decisoes"], "acoes": notes["acoes"],
           "glossario": []}
    return normalize(raw, duration, name)


def _place_steps(rep: dict, notes: dict) -> None:
    """Coloca os passos das anotações na seção do documento que cobre o horário de cada um."""
    secs = rep["secoes"]
    if not secs:
        return
    for s in secs:
        s["passos"] = list(s.get("passos") or [])
    for t in notes["topicos"]:
        base = to_seconds(t.get("inicio")) or 0.0
        for p in t["passos"]:
            at = p["inicio"] if p.get("inicio") is not None else base
            p = dict(p, inicio=at)
            target = secs[0]
            for s in secs:
                if s["inicio"] <= at + 1:
                    target = s
            target["passos"].append(p)
    for s in secs:
        s["passos"] = _steps(sorted(s["passos"], key=lambda p: p.get("inicio") or 0))


def _chunks(lines: list[str], limit: int) -> list[str]:
    out, cur, size = [], [], 0
    for line in lines:
        if size + len(line) > limit and cur:
            out.append("\n".join(cur))
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        out.append("\n".join(cur))
    return out


def _notes_material(notes: dict, per_topic: int | None) -> str:
    compact = []
    for t in notes["topicos"]:
        pts = t["pontos"] if per_topic is None else t["pontos"][:per_topic]
        compact.append(f"[{fmt_time(to_seconds(t.get('inicio')) or 0)}] {t['titulo']}" +
                       "".join(f"\n  - {p}" for p in pts) +
                       (f"\n  ({len(t['passos'])} passos de procedimento)" if t["passos"] else ""))
    extra = ""
    n = 40 if per_topic is None else 15
    if notes["decisoes"]:
        extra += "\nDecisões citadas:\n" + "\n".join(f"- {x}" for x in notes["decisoes"][:n])
    if notes["acoes"]:
        extra += "\nAções citadas:\n" + "\n".join(f"- {x}" for x in notes["acoes"][:n])
    return "\n\n".join(compact) + extra


def generate(name: str, duration: float, segments: list[dict], context: str = "", doc_type: str = "geral",
             writing: dict | None = None, on_progress=None) -> dict:
    """Devolve o relatório estruturado. Levanta LLMError se a IA falhar."""
    prov = provider()
    if prov is None:
        raise LLMError("Nenhuma IA de texto configurada no servidor.")
    doc_type = doc_type if doc_type in DOC_TYPES else "geral"
    lines = [f"[{fmt_time(s['start'])}] {s['text']}" for s in segments]
    text = "\n".join(lines)
    report_kwargs = dict(doc_type=doc_type, context=context, writing=writing, name=name, duration=duration)

    if len(text) <= LONG_LIMIT[prov]:
        raw = _ask_json(_final_prompt(material=text, from_notes=False, **report_kwargs), 4500)
        rep = normalize(raw, duration, name)
    else:
        parts = _chunks(lines, CHUNK_CHARS[prov])
        notes = {"topicos": [], "decisoes": [], "acoes": [], "termos": []}
        for i, part in enumerate(parts, 1):
            got = _ask_json(_map_prompt(doc_type, context, part), 3000)
            for t in got.get("topicos") or []:
                if isinstance(t, dict) and str(t.get("titulo", "")).strip():
                    notes["topicos"].append({"titulo": t["titulo"], "inicio": t.get("inicio"),
                                             "pontos": _strs(t.get("pontos")), "passos": _steps(t.get("passos"))})
            notes["decisoes"] += _strs(got.get("decisoes"))
            notes["acoes"] += _strs(got.get("acoes"))
            notes["termos"] += _terms(got.get("termos"))
            if on_progress:
                on_progress(i / (len(parts) + 1))
        limit = FINAL_CHARS[prov]
        material = ""
        # Encaixa as anotações no limite sem cortar o fim do vídeo: reduz os pontos por tópico.
        for per_topic in (None, 3, 2, 1, 0):
            material = _notes_material(notes, per_topic)
            if len(material) <= limit:
                break
        material = material[:limit]
        try:
            raw = _ask_json(_final_prompt(material=material, from_notes=True, **report_kwargs), FINAL_TOKENS[prov])
            rep = normalize(raw, duration, name)
            if not rep["secoes"]:
                raise LLMError("sem seções")
            _place_steps(rep, notes)
        except LLMError as e:
            log.warning("passo final do resumo falhou (%s); usando as anotações", e)
            rep = _from_notes(notes, duration, name)
    if not rep["secoes"] and not rep["resumo"]:
        raise LLMError("A IA não identificou conteúdo para documentar.")
    rep["tipo"], rep["contexto"] = doc_type, context.strip()
    return rep


def to_markdown(rep: dict) -> str:
    out = []
    if rep.get("resumo"):
        out += ["## Resumo", rep["resumo"], ""]
    if rep.get("pontos_chave"):
        out += ["## Pontos-chave"] + [f"- {p}" for p in rep["pontos_chave"]] + [""]
    for s in rep.get("secoes", []):
        out += [f"## {s['titulo']} ({fmt_time(s['inicio'])})"] + [f"- {p}" for p in s["pontos"]]
        if s.get("passos"):
            out += ["", "**Passo a passo:**"] + [f"{i}. {step_text(p)}" for i, p in enumerate(s["passos"], 1)]
        if s.get("observacoes"):
            out += ["", "**Observações:**"] + [f"- {o}" for o in s["observacoes"]]
        out.append("")
    if rep.get("decisoes"):
        out += ["## Decisões"] + [f"- {p}" for p in rep["decisoes"]] + [""]
    if rep.get("acoes"):
        out += ["## Ações e pendências"] + [f"- {p}" for p in rep["acoes"]] + [""]
    return "\n".join(out).strip() + "\n"

"""Configuração via variáveis de ambiente (veja .env.example)."""
import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data")).resolve()
VIDEOS_DIR = DATA_DIR / "videos"
MODELS_DIR = DATA_DIR / "models"
DB_PATH = DATA_DIR / "docrec.db"

# Senha única do app (HTTP Basic, qualquer usuário). Vazio = sem senha.
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")

# Transcrição: "local" (faster-whisper no servidor), "openai" (API compatível com
# OpenAI: OpenAI, Groq...) ou "none".
TRANSCRIBE_PROVIDER = os.environ.get("TRANSCRIBE_PROVIDER", "local").lower()
TRANSCRIBE_BASE_URL = os.environ.get("TRANSCRIBE_BASE_URL", "https://api.openai.com/v1").rstrip("/")
TRANSCRIBE_API_KEY = os.environ.get("TRANSCRIBE_API_KEY", "")
TRANSCRIBE_MODEL = os.environ.get("TRANSCRIBE_MODEL", "whisper-1")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")  # tiny, base, small, medium

# Documento com resumo e pontos-chave (IA). Dois jeitos:
#  - Anthropic (Claude): defina ANTHROPIC_API_KEY. Melhor qualidade, pago por uso.
#  - API compatível com OpenAI (Groq grátis, OpenAI...): LLM_BASE_URL + LLM_API_KEY + LLM_MODEL.
#    Se a transcrição já usa a Groq, a mesma chave serve (LLM_API_KEY vazio).
# LLM_PROVIDER: auto (padrão) | anthropic | openai | none
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
# documentos (gerar, refazer seção, encurtar): Haiku, o mais barato (troque por claude-sonnet-5-5 se quiser mais qualidade)
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")
# chat do Doczin: Haiku, o mais barato
ANTHROPIC_CHAT_MODEL = os.environ.get("ANTHROPIC_CHAT_MODEL", "claude-haiku-5-5")
# esforço do raciocínio do Claude: low | medium | high | xhigh | max
ANTHROPIC_EFFORT = os.environ.get("ANTHROPIC_EFFORT", "medium")
ANTHROPIC_CHAT_EFFORT = os.environ.get("ANTHROPIC_CHAT_EFFORT", "low")
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "auto").lower()
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "").rstrip("/")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "")

CHUNK_SIZE = 8 * 1024 * 1024  # upload em pedaços de 8 MB
WORKERS = max(1, int(os.environ.get("WORKERS", "1")))
MIN_FREE_BYTES = 1 * 1024**3  # recusa upload se sobrar menos de 1 GB

BROWSER_PLAYABLE = {".mp4", ".m4v", ".webm", ".mov", ".mp3", ".m4a", ".ogg", ".wav"}


def ensure_dirs() -> None:
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

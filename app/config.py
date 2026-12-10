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

# Resumo por IA (opcional).
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")

CHUNK_SIZE = 8 * 1024 * 1024  # upload em pedaços de 8 MB
WORKERS = max(1, int(os.environ.get("WORKERS", "1")))
MIN_FREE_BYTES = 1 * 1024**3  # recusa upload se sobrar menos de 1 GB

BROWSER_PLAYABLE = {".mp4", ".m4v", ".webm", ".mov", ".mp3", ".m4a", ".ogg", ".wav"}


def ensure_dirs() -> None:
    VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

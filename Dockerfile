FROM python:3.12-slim

# ffmpeg cuida de áudio/vídeo; pango + fontes cuidam do PDF no estilo da empresa.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fontconfig libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    fonts-liberation fonts-dejavu-core \
 && for pkg in fonts-inter fonts-roboto fonts-open-sans fonts-montserrat fonts-lato fonts-crosextra-carlito fonts-crosextra-caladea; do \
      apt-get install -y --no-install-recommends "$pkg" || echo "aviso: fonte $pkg indisponível"; \
    done \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt requirements-local.txt ./
# INSTALL_LOCAL_WHISPER=0 gera uma imagem bem menor, para quem só usa transcrição por API.
ARG INSTALL_LOCAL_WHISPER=1
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$INSTALL_LOCAL_WHISPER" = "1" ]; then pip install --no-cache-dir -r requirements-local.txt; fi

COPY app ./app
COPY static ./static

ENV DATA_DIR=/data PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8000

# Um único processo: a fila de processamento roda dentro dele.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]

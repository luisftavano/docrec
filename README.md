# DocRec

App web com o **Doczin**, um mascote em forma de folha de papel, para **documentar vídeos em massa**: você arrasta os
arquivos (qualquer formato e tamanho) e ele gera, para cada um, metadados, transcrição com horários, legendas (.srt),
quadros-chave, versão mp4 comprimida, resumo com tópicos (opcional) e um **documento em PDF e HTML no estilo da sua empresa**.
Tudo fica numa biblioteca com **busca dentro das transcrições**.

## Estilo da documentação
Na aba **Estilo da documentação** você define uma vez como os documentos devem ficar, com prévia ao vivo:
- **Identidade:** nome da empresa e logo.
- **Paleta:** seis cores (primária, secundária, destaque, fundo, texto, texto secundário), com modelos prontos.
- **Fontes:** uma lista de fontes que saem certas no PDF, ou o arquivo da fonte da empresa (.ttf, .otf, .woff, .woff2).
- **Layout:** A4 ou Carta, capa, Doczin na capa (nas cores da empresa), rodapé, quadros por linha e quais seções entram.
- **Escrita:** idioma, tom, nível de detalhe, seções do resumo e instruções extras para a IA.

O visual (cores, fontes, logo, layout) pode ser aplicado aos documentos antigos sem custo (botão “Aplicar o estilo salvo a todos”).
O jeito de escrever só vale para os próximos resumos; refazer um resumo existente exige reprocessar o vídeo e gasta tokens.

## Por que isso economiza tokens
Converter para mp4 sozinho só economiza disco. O ganho de tokens vem de trabalhar com **texto**:
em vez de mandar um vídeo (ou muitos quadros) para uma IA, você manda a transcrição, o resumo ou
só os quadros relevantes. O app produz esses textos uma vez e você reutiliza.

## Como funciona
- Upload em pedaços de 8 MB com nova tentativa automática e retomada: arquivos grandes não falham por queda de conexão.
- Fila de processamento no servidor: pode fechar a aba; ao voltar, o andamento está lá.
- Pipeline por vídeo: leitura (ffprobe) → áudio → transcrição → quadros → conversão mp4 → resumo → documento (md, html e pdf).
- Transcrição **local** (faster-whisper, grátis e privada) ou por **API** compatível com OpenAI (OpenAI, Groq).
- Resumo com Claude é opcional e só roda se houver `ANTHROPIC_API_KEY`.

## Rodar no seu computador
Precisa de Python 3.11+ e ffmpeg instalados.
```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-local.txt   # o PDF usa WeasyPrint: no Windows/macOS veja weasyprint.org (precisa do Pango)
DATA_DIR=./data uvicorn app.main:app --port 8000          # Windows (PowerShell): $env:DATA_DIR="./data"; uvicorn app.main:app --port 8000
```
Abra http://localhost:8000. Com Docker: `docker build -t docrec . && docker run -p 8000:8000 -v $PWD/data:/data docrec`.

## Publicar no Railway
1. Suba esta pasta para um repositório no GitHub.
2. No Railway: **New Project → Deploy from GitHub repo** e escolha o repositório (ele usa o `Dockerfile`).
3. Em **Settings → Volumes**, crie um volume montado em `/data`. Sem isso, tudo some a cada deploy.
4. Em **Variables**, defina pelo menos `APP_PASSWORD` e `DATA_DIR=/data` (veja `.env.example`).
5. Em **Settings → Networking**, gere um domínio público.

Observações:
- **Netlify não serve para o backend** (funções com limite de tempo e sem ffmpeg). Só serviria para a tela, e a tela sozinha não faz nada.
- Mantenha **uma única instância** (o app guarda a fila em SQLite no volume).
- CPU compartilhada transcreve devagar. Para muito volume, use `TRANSCRIBE_PROVIDER=openai` com Groq/OpenAI, ou rode o app no seu PC com Docker.
- O disco do volume é cobrado: ative “Apagar o original depois” junto com a conversão para mp4 quando fizer sentido.

## Limites e cuidados
- Sem `APP_PASSWORD`, qualquer pessoa com o link vê e envia vídeos. Sempre defina a senha em servidor público.
- Com transcrição ou resumo por API, o conteúdo (áudio, texto, quadros) sai do seu servidor para esse provedor. Se os vídeos forem confidenciais, use `TRANSCRIBE_PROVIDER=local` e deixe o resumo desligado.
- O PDF é gerado com as fontes instaladas no servidor (a imagem Docker já traz Inter, Roboto, Open Sans, Montserrat, Lato, Arial/Times/Calibri/Cambria equivalentes). Para outra fonte, envie o arquivo dela na aba de estilo.
- Os quadros são tirados em intervalos regulares (no máximo o número que você definir), não por detecção de cena.
- A busca é por palavras (acentos são ignorados), não por significado.

## Doczin
O mascote do DocRec é uma folha de papel com dois pontos de olho. Ele muda de expressão conforme o app trabalha
(feliz, trabalhando, surpreso ao arrastar arquivos, dormindo quando a biblioteca está vazia, triste em erros).
Os desenhos em SVG estão em `static/assets/` e o app também serve `/doczin.svg?state=happy&color=4f46e5` para qualquer cor.

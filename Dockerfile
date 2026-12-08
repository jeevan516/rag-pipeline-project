# Northstar RAG: API + web UI in one small CPU-only container.
# python:3.13-slim, pinned by digest (refresh: docker buildx imagetools inspect python:3.13-slim)
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

COPY --from=ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 /uv /usr/local/bin/

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    HF_HOME=/opt/hf \
    OMP_NUM_THREADS=2

# Dependencies first (cached layer). uv.lock pins the CPU-only torch wheel for Linux, so no CUDA libraries come along.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# Bake the pinned embedding model into the image, so the container runs offline on a read-only filesystem.
COPY src/config.py /tmp/config.py
RUN python - <<'PY'
import re
text = open("/tmp/config.py", encoding="utf-8").read()
name = re.search(r'DEFAULT_EMBEDDING_MODEL = "([^"]+)"', text).group(1)
revision = re.search(r'DEFAULT_EMBEDDING_REVISION = "([^"]+)"', text).group(1)
from sentence_transformers import SentenceTransformer
SentenceTransformer(name, revision=revision, device="cpu")
print("model cached:", name, revision)
PY
RUN rm /tmp/config.py

# Bake the pinned NLI model for the live-answer entailment check (lazy-loaded, only when a live answer is produced).
RUN python -c "from huggingface_hub import snapshot_download as s; s('cross-encoder/nli-deberta-v3-xsmall', revision='a150876415327c80daeff35ca6f68f5ed8cf5c24', allow_patterns=['*.json','model.safetensors','*.model','*.txt'])"

COPY src ./src
COPY web ./web
COPY data ./data
COPY reports ./reports
RUN uv sync --frozen --no-dev

# A normal user; only /state (a volume or tmpfs) is writable at run time.
RUN useradd --create-home --uid 10001 northstar && mkdir -p /state && chown northstar /state && chmod -R a+rX /opt/hf
USER northstar

ENV HOST=0.0.0.0 PORT=8823 STATE_DIR=/state HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
EXPOSE 8823
# Plain bash probe (no Python start-up), like the other stacks: stays green on a busy Docker VM.
HEALTHCHECK --interval=30s --timeout=30s --start-period=90s --retries=5 \
  CMD ["bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/8823 && printf 'GET /healthz HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n' >&3 && head -c 12 <&3 | grep -q ' 200'"]
CMD ["python", "-m", "src", "serve"]

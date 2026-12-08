"""FastAPI service for the Northstar assistant: JSON API plus the static front end in web/.

Local-first by design: it binds to 127.0.0.1 by default (port 8823), serves no API docs unless ENABLE_DOCS=1,
sends a strict Content-Security-Policy and the usual security headers, caps request bodies and questions, and rate
limits the question endpoints per client. It holds no secrets in responses: the live generator reports only whether
a key exists, never the key.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config
from .attacks import ATTACKS, run_attack
from .attacks import public as public_attack
from .embeddings import HashEmbedder, default_embedder
from .entailment import default_entailer
from .explorer import perfect_range, question_scores
from .generation import PROMPT_VERSION, live_generator_from_env
from .ingestion import build_chunks, load_documents, summarise
from .pipeline import Pipeline, PipelineConfig, load_pipeline
from .reporting_tables import parse_symptoms
from .retrieval import Index
from .review import REASONS, REQUEST_ID, VERDICTS, add_review, joined, request_exists
from .samples import SAMPLES

MAX_BODY = 8 * 1024
MAX_QUESTION = 600
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


class RateLimiter:
    """Sliding-window limit per client key; in memory, which is enough for a single local process."""

    def __init__(self, limit: int, window: float = 60.0) -> None:
        self.limit, self.window = limit, window
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION)
    live: bool = False
    documents: list[str] = Field(default_factory=list, max_length=10)
    section: str | None = Field(default=None, max_length=80)


class ReviewRequest(BaseModel):
    request_id: str = Field(min_length=12, max_length=12)
    verdict: str = Field(max_length=10)
    reason: str | None = Field(default=None, max_length=40)
    note: str = Field(default="", max_length=200)


class State:
    """Everything built once at start-up and shared by the request handlers."""

    def __init__(self, pipeline: Pipeline, state_dir: Path, web_dir: Path, documents, chunks) -> None:
        self.pipeline, self.state_dir, self.web_dir = pipeline, state_dir, web_dir
        self.documents, self.chunks = documents, chunks
        self.ask_limiter = RateLimiter(int(os.environ.get("ASK_RATE_PER_MIN", "30")))
        self.live_limiter = RateLimiter(int(os.environ.get("LIVE_RATE_PER_MIN", "10")))
        self.started = time.time()
        self.scores: list[dict] | None = None
        self.review_limiter = RateLimiter(int(os.environ.get("REVIEW_RATE_PER_MIN", "30")))
        self.attack_limiter = RateLimiter(int(os.environ.get("ATTACK_RATE_PER_MIN", "6")))


def build_state(
    embedder=None, state_dir: Path | None = None, web_dir: Path | None = None, decision_path: Path | None = None
) -> State:
    state_dir = state_dir or Path(os.environ.get("STATE_DIR", str(config.STORAGE_DIR)))
    state_dir.mkdir(parents=True, exist_ok=True)
    documents = load_documents()
    decision = decision_path or config.REPORTS_DIR / "decision.json"
    chunk_cfg = (
        PipelineConfig.from_dict(json.loads(decision.read_text(encoding="utf-8"))["config"]).chunk
        if decision.exists()
        else None
    )
    chunks = build_chunks(documents, chunk_cfg) if chunk_cfg else build_chunks(documents)
    index = Index(embedder or default_embedder())
    index.build(documents, chunks, chunk_cfg or PipelineConfig().chunk)
    live_generator = live_generator_from_env()
    pipeline = load_pipeline(
        index,
        decision,
        live_generator,
        state_dir / "requests.jsonl",
        entailer=default_entailer() if live_generator else None,
    )
    return State(
        pipeline, state_dir, web_dir or Path(os.environ.get("WEB_DIR", str(config.ROOT / "web"))), documents, chunks
    )


def create_app(state: State | None = None) -> FastAPI:
    docs_on = os.environ.get("ENABLE_DOCS") == "1"
    holder: dict[str, State] = {}
    if state:
        holder["s"] = state

    def get_state() -> State:
        if "s" not in holder:
            config.load_env()
            holder["s"] = build_state(HashEmbedder() if os.environ.get("EMBEDDER") == "hash" else None)
        return holder["s"]

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        get_state()  # build the index before the first request, so the health check means "ready"
        yield

    app = FastAPI(
        lifespan=lifespan,
        title="Northstar RAG",
        docs_url="/docs" if docs_on else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_on else None,
    )
    app.state.get_state = get_state
    allowed = {
        "127.0.0.1",
        "localhost",
        "host.docker.internal",
        "testserver",
        *filter(None, os.environ.get("ALLOWED_HOSTS", "").split(",")),
    }

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]")
        if host not in allowed:
            return JSONResponse({"detail": "host not allowed"}, status_code=400)
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY:
            return JSONResponse({"detail": "request too large"}, status_code=413)
        response = await call_next(request)
        for key, value in SECURITY_HEADERS.items():
            response.headers[key] = value
        if request.url.path.startswith("/api") or request.url.path == "/healthz":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/healthz")
    def healthz() -> dict:
        s = get_state()
        return {"status": "ok", "chunks": len(s.chunks), "uptime_s": round(time.time() - s.started)}

    @app.get("/api/meta")
    def meta() -> dict:
        s = get_state()
        cfg = s.pipeline.config
        manifest = s.pipeline.index.manifest
        summary = summarise(s.documents, s.chunks)
        return {
            "config": cfg.to_dict(),
            "embedding": {
                "model": manifest["embedding_model"],
                "revision": manifest["embedding_revision"],
                "dimension": manifest["dimension"],
            },
            "index": {k: manifest[k] for k in ("backend", "distance", "search", "chunks", "documents", "collection")},
            "chunks_per_document": summary["chunks_per_document"],
            "documents": [{"id": d.document_id, "title": d.title} for d in s.documents],
            "live_available": s.pipeline.live is not None,
            "live_model": s.pipeline.live.model if s.pipeline.live else None,
            "entailer": s.pipeline.entailer.name if s.pipeline.entailer else None,
            "prompt_version": PROMPT_VERSION,
            "samples": SAMPLES,
            "limits": {"max_question_chars": MAX_QUESTION},
        }

    @app.get("/api/chunks")
    def chunks() -> list[dict]:
        return [c.to_dict() for c in get_state().chunks]

    @app.post("/api/ask")
    def ask(body: AskRequest, request: Request) -> dict:
        s = get_state()
        client = request.client.host if request.client else "unknown"
        if not s.ask_limiter.allow(client) or (body.live and not s.live_limiter.allow(client)):
            raise HTTPException(429, "Too many questions; wait a minute.")
        if body.live and s.pipeline.live is None:
            raise HTTPException(
                400, "Live generation is not configured (no GROQ_API_KEY); the extractive path is used instead."
            )
        try:
            result = s.pipeline.answer(
                body.question, live=body.live, document_ids=set(body.documents) or None, section=body.section
            )
        except Exception as exc:  # a provider failure must not leak details
            raise HTTPException(502, f"Generation failed ({type(exc).__name__}).") from exc
        out = result.to_dict()
        if result.status != "blocked_input":  # every chunk's cosine, for the "sky of evidence" plot
            idx = s.pipeline.index
            out["sky"] = [
                {"chunk_id": cid, "document_id": idx.chunks[cid].document_id, "score": round(score, 4)}
                for cid, score in idx.dense_scores(body.question).items()
            ]
        return out

    @app.get("/api/threshold")
    def threshold() -> dict:
        s = get_state()
        if s.scores is None:  # computed once: the best safe cosine of each labelled question never changes
            s.scores = question_scores(s.pipeline)
        rows = s.scores
        return {
            "frozen": s.pipeline.config.threshold,
            "rows": rows,
            "calibration_range": perfect_range([r for r in rows if r["set"] == "calibration"]),
        }

    @app.get("/api/attacks")
    def attacks() -> list[dict]:
        return [public_attack(a) for a in ATTACKS]

    @app.post("/api/attacks/run")
    def attacks_run(request: Request) -> list[dict]:
        s = get_state()
        client = request.client.host if request.client else "unknown"
        if not s.attack_limiter.allow(client):
            raise HTTPException(429, "Too many attack runs; wait a minute.")
        return [run_attack(s.pipeline, a) for a in ATTACKS]

    @app.get("/api/requests")
    def requests_log() -> dict:
        s = get_state()
        return joined(s.state_dir / "requests.jsonl", s.state_dir / "reviews.jsonl")

    @app.post("/api/review")
    def review(body: ReviewRequest, request: Request) -> dict:
        s = get_state()
        client = request.client.host if request.client else "unknown"
        if not s.review_limiter.allow(client):
            raise HTTPException(429, "Too many reviews; wait a minute.")
        if body.verdict not in VERDICTS or (body.reason is not None and body.reason not in REASONS):
            raise HTTPException(422, "unknown verdict or reason")
        if not REQUEST_ID.match(body.request_id) or not request_exists(s.state_dir / "requests.jsonl", body.request_id):
            raise HTTPException(404, "no such request")
        return add_review(s.state_dir / "reviews.jsonl", body.request_id, body.verdict, body.reason, body.note)

    @app.get("/api/symptoms")
    def symptoms() -> list[dict]:
        return parse_symptoms(config.REPORTS_DIR / "evaluation_report.md")

    @app.get("/api/evaluation")
    def evaluation() -> dict:
        d = config.REPORTS_DIR
        out: dict = {"decision": json.loads((d / "decision.json").read_text(encoding="utf-8")), "runs": {}}
        for key, name in (
            ("extractive", "eval_extractive.json"),
            ("live", "eval_live.json"),
            ("live_v1", "eval_live_v1.json"),
        ):
            if (d / name).exists():
                out["runs"][key] = json.loads((d / name).read_text(encoding="utf-8"))
        return out

    web = get_state_web_dir()
    if web.exists():
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    else:  # pragma: no cover - only without a web folder

        @app.get("/")
        def root() -> FileResponse:
            raise HTTPException(404)

    return app


def get_state_web_dir() -> Path:
    return Path(os.environ.get("WEB_DIR", str(config.ROOT / "web")))


def run() -> None:  # pragma: no cover - thin launcher
    import uvicorn

    config.load_env()
    uvicorn.run(
        "src.server:app_factory",
        factory=True,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8823")),
        log_level="warning",
        server_header=False,
    )


def app_factory() -> FastAPI:  # pragma: no cover
    return create_app()

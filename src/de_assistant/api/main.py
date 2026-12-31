import logging

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from de_assistant.api.auth import require_token
from de_assistant.config import settings
from de_assistant.llm.factory import get_llm_client
from de_assistant.rag import RAGService, ServiceUnavailableError
from de_assistant.retrieval.retriever import Retriever

logger = logging.getLogger(__name__)

if settings.app_mode == "cloudflare":
    raise RuntimeError(
        "APP_MODE=cloudflare is served by the Worker in cloudflare/ (see cloudflare/README.md). "
        "Use APP_MODE=local or hybrid to run this API."
    )

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Personal Data Engineering Assistant",
)


# ---------------------------------------------------------------------------
# RAG service
# ---------------------------------------------------------------------------

retriever = Retriever(
    limit=settings.retrieval_limit,
)

# The factory falls back to the provider's own model/base_url settings.
llm = get_llm_client(settings.llm_provider)

rag = RAGService(
    retriever=retriever,
    llm=llm,
)


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class AskRequest(BaseModel):
    question: str


class SourceResponse(BaseModel):
    title: str
    heading: str | None
    source: str
    score: float
    chunk_id: str | None
    excerpt: str


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceResponse]


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
    }


# ---------------------------------------------------------------------------
# RAG
# ---------------------------------------------------------------------------


@app.post("/ask", response_model=AskResponse, dependencies=[Depends(require_token)])
def ask(request: AskRequest) -> AskResponse:
    try:
        response = rag.ask(
            request.question,
        )
    except ServiceUnavailableError as exc:
        logger.error("Could not answer a question: %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    sources = [
        SourceResponse(
            title=source.title,
            heading=source.heading,
            source=source.source,
            score=source.score,
            chunk_id=source.chunk_id,
            excerpt=source.content,
        )
        for source in response.sources
    ]

    return AskResponse(
        answer=response.answer,
        sources=sources,
    )

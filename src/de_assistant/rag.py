from dataclasses import dataclass

from de_assistant.config import settings
from de_assistant.grounding import citation_accounted_answer, grounded_answer
from de_assistant.llm.client import LLMClient
from de_assistant.llm.prompts import (
    EXTRACTIVE_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    build_user_prompt,
)
from de_assistant.retrieval.context import (
    Context,
    build_context,
)
from de_assistant.retrieval.retriever import (
    RetrievedChunk,
    Retriever,
)

NO_EVIDENCE_ANSWER = (
    "Kho kiến thức không có đủ bằng chứng trực tiếp để trả lời câu hỏi này.\n"
    "The knowledge base has insufficient direct evidence to answer this question."
)


class ServiceUnavailableError(RuntimeError):
    """
    Retrieval or the LLM failed. The message is safe to show to API clients; the
    original error, which can quote a provider's response, is only the cause.
    """


@dataclass
class RAGResponse:
    answer: str
    sources: list[RetrievedChunk]


class RAGService:
    def __init__(
        self,
        retriever: Retriever,
        llm: LLMClient,
    ) -> None:
        self.retriever = retriever
        self.llm = llm

    def ask(
        self,
        question: str,
    ) -> RAGResponse:
        """
        Answer from the knowledge base, or fail without trying another provider.

        Another provider could be a hosted one, and the prompt holds the user's
        documents, so changing it stays a decision for the settings.
        """
        try:
            chunks = self.retriever.retrieve(question)
        except Exception as exc:
            raise ServiceUnavailableError(
                "Knowledge search is unavailable. With APP_MODE=local, check that the index is "
                "built: stop the API, run scripts/build_index.py and start the API again. With "
                "APP_MODE=hybrid, check the Cloudflare settings and the connection."
            ) from exc

        if not chunks:
            return RAGResponse(answer=NO_EVIDENCE_ANSWER, sources=[])

        context: Context = build_context(chunks)
        if not context.sources:
            return RAGResponse(answer=NO_EVIDENCE_ANSWER, sources=[])

        prompt = build_user_prompt(
            question=question,
            context=context.text,
        )

        try:
            answer = self.llm.generate(
                prompt=prompt,
                system=EXTRACTIVE_SYSTEM_PROMPT
                if settings.grounding_mode == "strict"
                else SYSTEM_PROMPT,
            )
        except Exception as exc:
            raise ServiceUnavailableError(
                "The language model is unavailable. Check that the configured LLM provider is "
                "running and that the model name is correct."
            ) from exc

        if not isinstance(answer, str) or not answer.strip():
            raise ServiceUnavailableError(
                "The language model returned an empty answer. A reasoning model can use up its "
                "output token limit before it answers; raise the limit (OLLAMA_NUM_PREDICT for "
                "Ollama) or use another model."
            )

        if settings.grounding_mode == "strict":
            grounded = grounded_answer(question, answer, context)
        else:
            grounded = citation_accounted_answer(answer, context)
        if grounded is None:
            return RAGResponse(answer=NO_EVIDENCE_ANSWER, sources=[])
        text, sources = grounded
        return RAGResponse(answer=text, sources=sources)

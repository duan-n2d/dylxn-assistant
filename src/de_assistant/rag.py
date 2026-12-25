from dataclasses import dataclass

from de_assistant.llm.client import LLMClient
from de_assistant.llm.prompts import (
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
    "Kho kiến thức không có nội dung nào liên quan đến câu hỏi này.\n"
    "The knowledge base has nothing related to this question."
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
                "Knowledge search is unavailable. If the index has not been built yet, stop the "
                "API, run scripts/build_index.py and start the API again."
            ) from exc

        if not chunks:
            return RAGResponse(answer=NO_EVIDENCE_ANSWER, sources=[])

        context: Context = build_context(chunks)

        prompt = build_user_prompt(
            question=question,
            context=context.text,
        )

        try:
            answer = self.llm.generate(
                prompt=prompt,
                system=SYSTEM_PROMPT,
            )
        except Exception as exc:
            raise ServiceUnavailableError(
                "The language model is unavailable. Check that the configured LLM provider is "
                "running and that the model name is correct."
            ) from exc

        return RAGResponse(
            answer=answer,
            sources=context.sources,
        )

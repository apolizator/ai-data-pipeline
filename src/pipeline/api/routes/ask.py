from dataclasses import asdict

from fastapi import APIRouter

from pipeline.api.deps import StateDep
from pipeline.api.schemas import AnswerOut, AskIn
from pipeline.rag.answer import answer_question

router = APIRouter(tags=["documents"])


@router.post("/ask", response_model=AnswerOut)
def ask(body: AskIn, state: StateDep) -> AnswerOut:
    """Answer from the handbook PDFs, with sources, or say the documents don't cover it."""
    answer = answer_question(body.question, state.retriever_client(), state.llm_client())
    return AnswerOut(
        answer=answer.answer,
        mode=answer.mode,
        sources=[asdict(source) for source in answer.sources],
    )

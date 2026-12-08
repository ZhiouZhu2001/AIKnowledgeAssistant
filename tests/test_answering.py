import pytest

from ai_knowledge_assistant.answering import AnswerDraft, resolve_answer, InvalidCitationError
from ai_knowledge_assistant.storage import SearchHit

def test_resolve_answer_uses_retrieved_sources() -> None:
    hits = [
        SearchHit(
            chunk_id=101,
            document_id=1,
            filename="test-sample.pdf",
            page_number=1,
            content="The hotel allwance is 500 euros per night.",
            score=0.8,
        ),
        SearchHit(
            chunk_id=202,
            document_id=2,
            filename="receipts-sample.pdf",
            page_number=2,
            content="Submit itemized hotel receipts within 14 days of checkout.",
            score=0.7,
        ),
    ]
    draft = AnswerDraft(
        status='answered',
        answer = "The allowance is 500 euros per night. Submit receipts within 14 days.",
        cited_chunk_ids=[101,202],
    )

    result = resolve_answer(draft, hits)

    assert result.answer == draft.answer
    assert [(c.chunk_id, c.filename, c.page_number) for c in result.citations] == [
        (101, "test-sample.pdf",1),
        (202, "receipts-sample.pdf", 2),
    ]


@pytest.mark.parametrize(
    ("chunk_ids","message"),
    [
        ([101,999], "Unknown citation chunk ID: 999"),
        ([], "Answer has no citations")
    ],
)
def test_resolve_answer_rejects_invalid_citaions(chunk_ids, message) -> None:
    hit = SearchHit(
        chunk_id=101,
        document_id=1,
        filename="test-sample.pdf",
        page_number=1,
        content="The hotel alowance is 500 euros per night.",
        score=0.8,
    )
    draft = AnswerDraft(status='answered',answer="Fixed test answer", cited_chunk_ids=chunk_ids)

    with pytest.raises(InvalidCitationError, match=message):
        resolve_answer(draft, [hit])
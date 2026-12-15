"""Page coverage measured during a single keyword search."""

from .storage import IndexedDocument

GAP_LABELS = {
    "ocr_disabled": "OCR disabled",
    "no_text": "No text",
    "extraction_failed": "Extraction failed",
}


def percentage(count: int, total: int | None) -> str:
    if total is None:
        return "unknown"
    if not total:
        return "not applicable"
    return f"{100 * count / total:.2f}".rstrip("0").rstrip(".") + "%"


def summary(original: int | None, indexed: int, searched: int) -> list[str]:
    missing = original - indexed if original is not None else "unknown"
    return [
        f"Original: {original if original is not None else 'unknown'} | Indexed: {indexed} "
        f"| Searched: {searched} | Unindexed: {missing}",
        f"Index coverage: {percentage(indexed, original)} | Search coverage: {percentage(searched, indexed)}",
    ]


def coverage_lines(documents: list[IndexedDocument], searched: dict[int, set[int]]) -> list[str]:
    totals = [doc.coverage.total_pages for doc in documents if doc.coverage.total_pages is not None]
    original = sum(totals) if len(totals) == len(documents) else None
    indexed = sum(doc.coverage.indexed_pages for doc in documents)
    scanned = sum(len(searched[doc.document_id]) for doc in documents)
    lines = [
        "## Retrieval coverage",
        "Page counts show how much was indexed and searched. Neither percentage measures relevance recall.",
        "### All PDFs", *summary(original, indexed, scanned),
    ]
    for doc in documents:
        data = doc.coverage
        count = len(searched[doc.document_id])
        lines.append(f"### PDF #{doc.document_id}")
        lines.extend(summary(data.total_pages, data.indexed_pages, count))
        if data.total_pages is None:
            lines.append("The original page count was not recorded. Reindex this PDF to measure index coverage.")
        skipped = data.indexed_pages - count
        if skipped:
            lines.append(f"Indexed but not searched: {skipped}. No searchable text was available for these pages.")
        for key, label in GAP_LABELS.items():
            if data.pages.get(key):
                lines.append(f"{label}: {len(data.pages[key])}")
    return lines

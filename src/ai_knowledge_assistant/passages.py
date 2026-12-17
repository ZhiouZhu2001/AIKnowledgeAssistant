"""Match scoped PDF chunks in source order and consolidate their evidence."""
import re


# Queries are literal strings. Only these fixed patterns are regular expressions.
PRICE_TERMS = (
    "price", "prices", "pricing", "cost", "costs", "fee", "fees", "fare", "fares",
    "precio", "precios", "coste", "costes", "costo", "costos", "tarifa", "tarifas",
)
PRICING = r"\b(" + "|".join(PRICE_TERMS) + r")\b"
AMOUNT = (
    r"(?:[$€£]|\b(?:eur|usd|gbp))\s*[0-9]"
    r"|[0-9]\s*(?:[$€£]|(?:eur|usd|gbp|euros?|dollars?|dólares?|libras? esterlinas?)\b)"
)


def price_context(keyword: str) -> str | None:
    """Return the required subject, an empty string for all prices, or None for literal only."""
    words = keyword.casefold().split()
    if words[-1] in PRICE_TERMS:
        return " ".join(words[:-1])
    if words[0] in PRICE_TERMS:
        rest = words[1:]
        if rest and rest[0] in {"of", "for", "del", "de"}:
            rest = rest[1:]
            if rest and rest[0] in {"la", "el", "los", "las"}:
                rest = rest[1:]
        return " ".join(rest) or None
    return None


def match_terms(content, queries):
    text = " ".join(content.casefold().split())
    matches = {}
    for label, term, subject in queries:
        if term in text:
            matches[label] = {"Literal match"}
        elif subject is not None and subject in text:
            if re.search(AMOUNT, text):
                matches[label] = {"Related amount"}
            elif re.search(PRICING, text):
                matches[label] = {"Related pricing term"}
    return matches


def overlap(left, right):
    """Return characters shared by consecutive chunks on the same page."""
    if left["page_number"] != right["page_number"]:
        return 0
    a, b = left["content"], right["content"]
    if left["start_char"] is not None and right["start_char"] is not None:
        offset = right["start_char"] - left["start_char"]
        if 0 <= offset < len(a):
            size = min(len(a) - offset, len(b))
            if a[offset:offset + size] == b[:size]:
                return size
        return 0

    # Legacy splitters shared up to 100 characters. Never collapse identical
    # whole chunks without positions, or infer overlap from a single word.
    if a == b:
        return 0
    for size in range(min(100, len(a) - 1, len(b) - 1), 0, -1):
        if (a[-size - 1].isspace() and b[size].isspace()
                and a.endswith(b[:size]) and len(b[:size].split()) >= 2):
            return size
    return 0


def boundary_terms(left, right, shared, queries):
    # A phrase must actually cross the join. A match on either side alone
    # doesn't justify attaching the neighboring page to its citation.
    a = " ".join(left["content"].casefold().split())
    b = " ".join(right["content"].casefold().split())
    tail = right["content"][shared:]
    separator = "" if shared else " "
    joined = " ".join((a + separator + tail.casefold()).split())
    return {
        (label, reason) for label, term, reason in queries
        if term in joined and term not in a and term not in b
    }


def passages(chunks, labels, variants):
    queries = [(label, label.casefold(), price_context(label)) for label in labels]
    boundaries = {(label, term, "Literal match") for label, term, _ in queries}
    boundaries.update(
        (v["label"], v["phrase"].casefold(), "Translated or expanded")
        for v in variants if v["phrase"].casefold() != v["label"].casefold()
    )
    hits = []
    previous = None
    active = None
    for chunk in chunks:
        matches = match_terms(chunk["content"], queries)
        for label in chunk["lexical"] or ():
            matches.setdefault(label, set()).add("Translated or expanded")
        for label in chunk["semantic"] or ():
            matches.setdefault(label, set()).add("Semantic match")
        adjacent = (previous is not None and previous["document_id"] == chunk["document_id"]
                    and chunk["chunk_index"] == previous["chunk_index"] + 1
                    and chunk["page_number"] - previous["page_number"] in (0, 1))
        shared = overlap(previous, chunk) if adjacent else 0
        bridge = boundary_terms(previous, chunk, shared, boundaries) if adjacent else set()
        if bridge and active is None:
            active = finding(previous)
            hits.append(active)
        if active and (bridge or (shared and matches)):
            active["spans"].append(span(chunk, shared))
            active["content"] += ("" if shared else "\n") + chunk["content"][shared:]
            active["pages"].add(chunk["page_number"])
            if chunk["source"] == "ocr":
                active["ocr"].add(chunk["page_number"])
        elif matches:
            active = finding(chunk)
            hits.append(active)
        else:
            active = None
        if active:
            for label, reasons in matches.items():
                active["matches"].setdefault(label, set()).update(reasons)
            for label, reason in bridge:
                active["matches"].setdefault(label, set()).add(reason)
        previous = chunk
    hits.sort(key=lambda hit: not any("Literal match" in reasons for reasons in hit["matches"].values()))
    return hits


def span(chunk, shared=0):
    start = chunk["start_char"]
    return {"page": chunk["page_number"], "source": chunk["source"],
            "chunk_index": chunk["chunk_index"],
            "start": start + shared if start is not None else None,
            "end": start + len(chunk["content"]) if start is not None else None}


def finding(chunk):
    page = chunk["page_number"]
    return {
        "document_id": chunk["document_id"], "content": chunk["content"],
        "spans": [span(chunk)], "pages": {page}, "ocr": {page} if chunk["source"] == "ocr" else set(), "matches": {},
    }

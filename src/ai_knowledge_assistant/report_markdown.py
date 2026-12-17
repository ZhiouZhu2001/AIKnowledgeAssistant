"""Only application-owned labels and internal links are active Markdown."""
from datetime import datetime, timezone

from .hybrid import SEMANTIC_MIN
from .keywords import terms
from .synthesis import cite


# Only translate application-generated metadata, never evidence or user input.
SPANISH = {
    "Retrieval coverage": "Cobertura de búsqueda",
    "Page counts show how much was indexed and searched. Neither percentage measures relevance recall.":
        "Los porcentajes indican páginas indexadas y consultadas, sin medir la relevancia.",
    "All PDFs": "Todos los PDF", "Original:": "Originales:", "Indexed:": "Indexadas:",
    "Searched:": "Consultadas:", "Unindexed:": "Sin indexar:", "unknown": "desconocido",
    "Index coverage": "Cobertura del índice", "Search coverage": "Cobertura de búsqueda",
    "not applicable": "no aplicable", "No text": "Sin texto", "OCR disabled": "OCR desactivado",
    "Extraction failed": "Error de extracción", "Indexed but not searched": "Indexadas sin consultar",
    "No searchable text was available for these pages.": "Estas páginas no tenían texto disponible.",
    "The original page count was not recorded. Reindex this PDF to measure index coverage.":
        "Se desconoce el total de páginas. Vuelve a indexar el PDF para medir la cobertura.",
    "Literal match": "Coincidencia literal", "Semantic match": "Coincidencia semántica",
    "Translated or expanded": "Traducción o ampliación", "Related amount": "Importe relacionado",
    "Related pricing term": "Precio relacionado", "Finding ": "Hallazgo ", "Page ": "Página ",
    "Pages ": "Páginas ", "OCR on ": "OCR en ", "Strict": "Estricto", "Balanced": "Equilibrado",
    "Broad": "Amplio", " mode.": ".", "Minimum cosine similarity": "Similitud mínima del coseno",
    "Minimum relevance": "Relevancia mínima", "Direct matches are preserved.":
        "Se conservan las coincidencias directas.", "Search phrases": "Términos de búsqueda",
    "exception": "excepción", "support": "apoyo", "contradiction": "contradicción",
    "unrelated": "sin relación",
}


def localize(label, es):
    if es:
        for key, value in SPANISH.items():
            label = label.replace(key, value)
    return label


def quoted(text: str) -> str:
    # Indented Markdown code blocks keep PDF content and filenames inert.
    return "\n".join("    " + line for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"))


def search_details(job, queries, es=False):
    settings = job["thresholds"]
    description = (f"{job['mode'].title()} mode. Minimum cosine similarity {settings['similarity']}. "
                   f"Minimum relevance {settings['relevance']}. Direct matches are preserved."
                   if settings else f"Minimum cosine similarity {SEMANTIC_MIN}.")
    lines = [
        localize("## Search phrases", es),
        localize(description, es),
    ]
    for label in dict.fromkeys(q["label"] for q in queries):
        phrases = [q["phrase"] for q in queries if q["label"] == label]
        lines.append(quoted(label + " -> " + " / ".join(dict.fromkeys(phrases))))
    return lines


def render(job, hits, coverage, queries, accepted, language):
    es = language == "es"

    def label(text):
        return localize(text, es)

    names = {doc["document_id"]: doc["filename"] for doc in job["scope"]}
    now = datetime.now(timezone.utc).isoformat()
    if job.get("manifest"):
        job["manifest"].update(generated_at=now, resolved_language=language, expansions=queries)
        job["evidence"] = []
    lines = [
        "# Investigación por palabras clave" if es else "# Keyword research", quoted(job["keyword"]),
        ("Creado " if es else "Created ") + job["created_at"].isoformat(),
        f"Generado {now} / Idioma: español" if es else f"Generated {now} / Language: English",
    ]
    if language:
        lines.append("## Resumen ejecutivo" if es else "## Executive summary")
        highlights = sorted(accepted, key=lambda n: -accepted[n].priority)[:5]
        lines.extend(cite(i, accepted[i], es) for i in highlights)
        if not highlights:
            lines.append("Sin afirmaciones verificadas." if es else "No verified claims.")
    lines.extend([
        "## PDF confirmados" if es else "## Confirmed PDFs",
        quoted("\n".join(f"#{key}  {name}" for key, name in names.items())),
        *(label(line) for line in coverage),
        "## Índice de palabras clave" if es else "## Keyword index",
    ])
    for index, term in enumerate(terms(job["keyword"]), 1):
        lines.extend([f"### Palabra clave {index}" if es else f"### Keyword {index}", quoted(term)])
        refs = [label(f"Finding {i} · {', '.join(sorted(hit['matches'][term]))}")
                for i, hit in enumerate(hits, 1) if term in hit["matches"]]
        lines.extend(refs or ["Sin coincidencias." if es else "No matches in the searched pages."])
    lines.extend(search_details(job, queries, es))
    lines.append(f"## Fragmentos encontrados ({len(hits)})" if es else f"## Matching excerpts ({len(hits)})")
    if any(reason.startswith("Related ") for hit in hits
           for reasons in hit["matches"].values() for reason in reasons):
        lines.append("Comprueba si el importe es una dieta, un límite o un precio." if es else
                     "Related results may include allowances or spending limits. Check the original wording.")
    references = ["## Referencias" if es else "## References"]
    for number, hit in enumerate(hits, 1):
        pages = ", ".join(map(str, sorted(hit["pages"])))
        location = ("Page " if len(hit["pages"]) == 1 else "Pages ") + pages
        origin = " · OCR" if hit["ocr"] else ""
        if hit["ocr"] and len(hit["pages"]) > 1:
            origin += " on " + ", ".join(map(str, sorted(hit["ocr"])))
        match = ", ".join(sorted(set().union(*hit["matches"].values())))
        filename = names[hit["document_id"]]
        link = label(f"Finding {number} · PDF #{hit['document_id']} · {location}{origin}")
        lines.append(f"### {link} · {label(match)}")
        lines.append(quoted("\n".join(f"{term}: {label(', '.join(sorted(types)))}"
                                      for term, types in hit["matches"].items())))
        excerpt = hit["content"][:300]
        if number in accepted:
            lines.append(cite(number, accepted[number], es))
            excerpt = accepted[number].quote
        elif language:
            lines.append("Sin afirmación verificada." if es else "No verified claim.")
        if job.get("manifest"):
            job["evidence"].append({
                "reference": number, "document_id": hit["document_id"], "pages": hit["pages"],
                "spans": hit["spans"], "matches": hit["matches"], "excerpt": excerpt,
                "excerpt_start": hit["content"].index(excerpt),
            })
        lines.append(quoted(filename + "\n" + excerpt))
        for entry in hit.get("review", []):
            lines.append(quoted(f"{entry['term']} / {label(entry['relation'])} ({entry['score']:.2f})"))
        references.extend([f"### Referencia {number}" if es else f"### Reference {number}",
                           quoted(filename), link])
    lines.append("## Lagunas pendientes" if es else "## Unresolved gaps")
    missing = len(hits) - len(accepted)
    lines.append(f"Fragmentos sin verificar: {missing}. Consulta la cobertura." if es else
                 f"Passages without verified claims: {missing}. See retrieval coverage for indexing gaps.")
    return "\n\n".join(lines + references)

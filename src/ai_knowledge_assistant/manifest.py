"""Record the inputs to a run separately from its generated results."""
import json
from hashlib import sha256

from .answering import CHAT_MODEL
from .embeddings import EMBEDDING_MODEL
from .keywords import terms
from .relevance import THRESHOLDS

# Bump the relevant revision when changing a prompt or processing rule.
PROMPTS = {"expansion": "1", "relevance": "1", "summary": "1", "citation": "1"}
RULES = {"retrieval": "1", "deduplication": "1", "language": "1", "summarization": "1"}


def normalized_terms(keyword):
    return sorted(label.casefold() for label in terms(keyword))


def configuration(keyword, language, mode, scope):
    return {
        "terms": normalized_terms(keyword),
        "scope": sorted(scope, key=lambda doc: doc["document_id"]),
        "language": language, "mode": mode, "thresholds": THRESHOLDS[mode],
        "models": {
            "chat": {"name": CHAT_MODEL, "revision": "unavailable"},
            "embedding": {"name": EMBEDDING_MODEL, "revision": "unavailable"},
        },
        "prompts": PROMPTS, "rules": RULES,
    }


def fingerprint(config):
    encoded = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    return sha256(encoded).hexdigest()

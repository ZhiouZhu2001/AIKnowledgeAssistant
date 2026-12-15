"""Keyword parsing shared by report submission and background jobs."""
import re


def terms(value: str) -> list[str]:
    labels = {}
    for part in re.split(r"[,\r\n]", value):
        label = " ".join(part.split())
        if label:
            labels.setdefault(label.casefold(), label)
    return list(labels.values())

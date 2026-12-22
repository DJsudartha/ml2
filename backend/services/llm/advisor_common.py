"""Code the ban and pick local advisors share.

Only identical logic lives here. Each advisor keeps its own recommendation types, query text,
reason tables, ``SentenceTransformer`` binding, cached backend and ``build_*_advice`` function, so
the intentional differences (notably the ban advisor reporting a retrieval failure as ``error`` while
the pick advisor lets it propagate) stay visible in the advisor modules.
"""
from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from typing import Any, Protocol, TypedDict, cast

DEFAULT_LOCAL_BACKEND = "tfidf"
DEFAULT_LOCAL_EMBEDDINGS_MODEL = "all-MiniLM-L6-v2"
DEFAULT_TOP_PRINCIPLES = 3  # starting values each advisor module imports and may be patched on
SUPPLEMENTAL_LABEL_THRESHOLD = 0.30


class RetrievedPrinciple(TypedDict):
    id: str
    title: str
    text: str
    score: float


class EmbeddingEncoder(Protocol):
    def encode(self, sentences: list[str], convert_to_tensor: bool = False) -> object: ...


class QueryVectorizer(Protocol):
    def transform(self, raw_documents: list[str]) -> object: ...


# The defaults are parameters: each advisor passes its own module-level DEFAULT_* at call time, so
# patching a default on one advisor module changes that advisor only, as before the extraction.
def local_backend_preference(default: str) -> str:
    return os.getenv("LOCAL_DRAFT_ADVISOR_BACKEND", default).strip().lower()


def local_embeddings_model(default: str) -> str:
    return os.getenv("LOCAL_DRAFT_ADVISOR_EMBEDDINGS_MODEL", default).strip() or default


def local_top_principles(default: int) -> int:
    raw_value = os.getenv("LOCAL_DRAFT_ADVISOR_TOP_PRINCIPLES", str(default)).strip()
    try:
        return max(1, min(5, int(raw_value)))
    except ValueError:
        return default


def select_semantic_backend(
    preference: str,
    model_name: str,
    documents: list[str],
    sentence_transformer: Callable[[str], Any] | None,
    vectorizer_factory: Callable[..., Any],
) -> tuple[str, EmbeddingEncoder | QueryVectorizer, object]:
    """Embed ``documents`` with the optional model when asked for and available, else with TF-IDF.

    An explicit ``sentence-transformers`` preference re-raises a load or encode failure; ``auto``
    falls back to TF-IDF. ``sentence_transformer`` and ``vectorizer_factory`` (``TfidfVectorizer``) are
    the advisor module's own bindings, so substituting them on an advisor module keeps working.
    """
    if preference in {"auto", "sentence-transformers"} and sentence_transformer is not None:
        try:
            model = sentence_transformer(model_name)
            principle_embeddings = model.encode(documents, convert_to_tensor=False)
            return ("sentence-transformers", cast(EmbeddingEncoder, model), principle_embeddings)
        except Exception:
            if preference == "sentence-transformers":
                raise

    vectorizer = vectorizer_factory(ngram_range=(1, 2), stop_words="english")
    matrix = vectorizer.fit_transform(documents)
    return ("tfidf-cosine-v1", vectorizer, matrix)


def rank_principles(
    backend: tuple[str, EmbeddingEncoder | QueryVectorizer, object],
    query: str,
    principles: Sequence[dict[str, str]],
    limit: int,
    similarity: Callable[[Any, Any], Any],
) -> list[RetrievedPrinciple]:
    backend_name, model_or_vectorizer, document_matrix = backend

    if backend_name == "sentence-transformers":
        query_vector = cast(EmbeddingEncoder, model_or_vectorizer).encode(
            [query],
            convert_to_tensor=False,
        )
    else:
        query_vector = cast(QueryVectorizer, model_or_vectorizer).transform([query])
    similarity_scores = similarity(query_vector, document_matrix)[0]

    ranked_indices = sorted(
        range(len(principles)),
        key=lambda index: float(similarity_scores[index]),
        reverse=True,
    )[:limit]

    return [
        {
            "id": principles[index]["id"],
            "title": principles[index]["title"],
            "text": principles[index]["text"],
            "score": float(similarity_scores[index]),
        }
        for index in ranked_indices
    ]


def strong_labels(scored_labels: list[tuple[str, float]]) -> list[str]:
    return [
        label
        for label, score in sorted(scored_labels, key=lambda item: item[1], reverse=True)
        if score >= SUPPLEMENTAL_LABEL_THRESHOLD
    ]


def compact_reason_summary(
    item: Any,
    compact_reason: Callable[[str], str],
    supplemental_labels: Callable[[Any], list[str]],
) -> str:
    summary_parts = [compact_reason(reason) for reason in item["reasons"][:2]]
    for label in supplemental_labels(item):
        if label not in summary_parts:
            summary_parts.append(label)
        if len(summary_parts) >= 2:
            break

    if not summary_parts:
        return "best overall score"
    return "; ".join(summary_parts[:2])


def advice_text(
    verb: str,
    empty_message: str,
    recommendation: Any,
    retrieved_principles: list[RetrievedPrinciple],
    summarize: Callable[[Any], str],
) -> str:
    picks = recommendation.get("recommendations", [])
    if not picks:
        return empty_message

    best = picks[0]
    backups = picks[1:3]
    lines = [
        f"{verb} {best['hero']} now.",
        f"Why: {summarize(best)}.",
    ]
    if retrieved_principles:
        lines.append(f"Focus: {retrieved_principles[0]['title']}.")
    if backups:
        lines.append(
            "Next: "
            + "; ".join(
                f"{item['hero']} ({summarize(item)})"
                for item in backups
            )
            + "."
        )

    return "\n".join(lines)

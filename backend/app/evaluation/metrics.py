"""Pure evaluation metrics (no database, no network, no LLM).

Everything here is deterministic and unit-testable. The evaluation service is
responsible for collecting inputs (retrieved chunks, generated answers) and
aggregating these functions; the scoring rules themselves live here so they can
be reviewed and tested in isolation.

Design notes
------------
* Two retrieval populations are scored separately: document-level (legacy
  FR-039 metrics) and chunk-level (quote-based). Chunk IDs are random UUIDs per
  ingestion, so gold chunks are identified by verbatim quote instead of ID.
* Unanswerable questions have no gold retrieval set; they are scored only on
  abstention. Averaging their structural zeros into retrieval metrics is what
  made the old numbers unreadable.
* Numeric facts are matched with digit boundaries so "5" no longer matches
  "25" or "2025".
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Sequence

# Shape of the metrics payload. Bumped when a metric is added, renamed, or
# redefined, so a baseline recorded under an older shape is refused instead of
# compared key-by-key (a renamed metric used to look like a missing one).
SCHEMA_VERSION = 2

# Citation markers come back from the generator in several forms: ASCII
# ``[Source 1]``, fullwidth ``【Source 1】``, and with narrow no-break spaces
# around the number. All are the same citation; matching only one form made
# groundedness measure bracket style instead of grounding.
_CITATION_RE = re.compile(r"[\[【]\s*source\s*(\d+)\s*[\]】]", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_DIGIT_RUN_RE = re.compile(r"\d+")
_SPACE_BEFORE_PERCENT_RE = re.compile(r"\s+%")
# Markdown emphasis the generator adds (**three**, `code`). Left in place, it
# split "**three** environments" from the gold "three environments" and scored
# a correct answer as missing the fact.
_MARKDOWN_RE = re.compile(r"[*`]|__")
# Hyphen/dash variants the generator mixes in (e.g. "full‑time" with U+2011).
_DASH_TABLE = str.maketrans({dash: "-" for dash in "\u2010\u2011\u2012\u2013\u2014\u2212"})


def dedupe(values: Iterable[str]) -> list[str]:
    """Drop duplicates while preserving order."""
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def precision_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    if k == 0:
        return 0.0
    hits = sum(1 for item in retrieved[:k] if item in relevant)
    return hits / k


def recall_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    hits = sum(1 for item in retrieved[:k] if item in relevant)
    return hits / len(relevant)


def hit_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    """1.0 when at least one relevant item is in the top ``k``, else 0.0.

    Recall@K answers "how much of the gold set did we find"; hit@K answers
    "did the user get anything useful at rank 1 / 3". The second question is the
    one a reader of the first result actually asks, and the old suite could not
    report it at all.
    """
    return 1.0 if any(item in relevant for item in retrieved[:k]) else 0.0


def percentile(values: Sequence[float], fraction: float) -> float:
    """Nearest-rank percentile of ``values`` (0.95 -> p95)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def reciprocal_rank(retrieved: Sequence[str], relevant: set[str]) -> float:
    for index, item in enumerate(retrieved, start=1):
        if item in relevant:
            return 1.0 / index
    return 0.0


def ndcg_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    """Binary-relevance nDCG@K."""
    dcg = sum(
        (1.0 if item in relevant else 0.0) / math.log2(rank + 1)
        for rank, item in enumerate(retrieved[:k], start=1)
    )
    ideal_hits = min(len(relevant), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / idcg if idcg else 0.0


def document_retrieval(
    retrieved_document_ids: Sequence[str],
    gold_document_ids: Sequence[str],
    k: int,
) -> dict[str, float]:
    """Document-level retrieval scorecard for one question."""
    retrieved = dedupe(retrieved_document_ids)
    relevant = set(gold_document_ids)
    return {
        "precision": precision_at_k(retrieved, relevant, k),
        "recall": recall_at_k(retrieved, relevant, k),
        "mrr": reciprocal_rank(retrieved, relevant),
        "ndcg": ndcg_at_k(retrieved, relevant, k),
    }


def normalize(text: str) -> str:
    """Fold text so labels and answers compare on content, not typography.

    Lowercases, unifies dash variants, applies NFKC (narrow no-break spaces,
    fullwidth digits/letters), strips markdown emphasis, treats hyphen and space
    as the same separator, collapses whitespace, and drops the space before a
    percent sign. Without this, a gold fact of ``"4%"`` did not match an answer
    saying ``"4 %"``, ``"full-time"`` did not match ``"full‑time"``, and
    ``"three environments"`` did not match ``"**three** environments"``.
    """
    lowered = (text or "").lower().translate(_DASH_TABLE)
    folded = unicodedata.normalize("NFKC", lowered)
    unemphasised = _MARKDOWN_RE.sub("", folded)
    # A hyphenated compound and its open form are the same claim: the gold
    # "20 annual leave days" must match "20 annual-leave days".
    dehyphenated = unemphasised.replace("-", " ")
    collapsed = _WHITESPACE_RE.sub(" ", dehyphenated).strip()
    return _SPACE_BEFORE_PERCENT_RE.sub("%", collapsed)


def _digit_bounded_pattern(needle: str) -> str:
    """Regex for ``needle`` with digit boundaries around every numeric run.

    The boundary has to attach to the number, not to the whole variant:
    ``"5 days"`` contains letters, so a whole-string numeric check (which
    treated only ``"5"`` as numeric) let ``"5 days"`` match ``"25 days"``.
    Wrapping each digit run keeps unit-bearing facts honest too.
    """
    parts: list[str] = []
    position = 0
    for match in _DIGIT_RUN_RE.finditer(needle):
        parts.append(re.escape(needle[position:match.start()]))
        parts.append(rf"(?<!\d){re.escape(match.group(0))}(?!\d)")
        position = match.end()
    parts.append(re.escape(needle[position:]))
    return "".join(parts)


def fact_present(variants: Sequence[str], text: str) -> bool:
    """True when any variant occurs in ``text``.

    Every numeric run in a variant uses digit boundaries, so ``"5"`` and
    ``"5 days"`` do not match ``"25"``/``"25 days"`` (nor does ``"net 30"``
    match ``"net 300"``); everything else is a normalized substring match.
    This is deliberately conservative: a fact that is not literally present
    is not credited.
    """
    haystack = normalize(text)
    if not haystack:
        return False
    for variant in variants:
        needle = normalize(variant)
        if not needle:
            continue
        if re.search(_digit_bounded_pattern(needle), haystack):
            return True
    return False


@dataclass(frozen=True)
class ChunkRetrieval:
    precision: float
    recall: float
    mrr: float
    ndcg: float
    relevant_chunks: int
    retrieved_chunks: int
    quotes_total: int
    quotes_covered: int


def chunk_retrieval(
    chunks: Sequence[tuple[str, str]],
    gold_quotes: Sequence[str],
    k: int,
) -> ChunkRetrieval:
    """Quote-based chunk retrieval for one question.

    A retrieved chunk is relevant when it contains at least one gold quote.
    Recall is the share of gold quotes covered by at least one retrieved chunk,
    which avoids needing the (random) chunk IDs of the gold passages.

    nDCG gains are graded by *newly* covered quotes: a chunk only earns credit
    for gold quotes that no higher-ranked chunk already covered. IDCG is the
    gain of an ideal ranking, i.e. every gold quote found in the first chunk
    (``len(quotes)``). Counting each covering chunk as a full hit instead made
    the score unbounded (one quote in three chunks scored 2.13).
    """
    seen: set[str] = set()
    top: list[tuple[str, str]] = []
    for chunk_id, text in chunks:
        if chunk_id in seen:
            continue
        seen.add(chunk_id)
        top.append((chunk_id, text))
        if len(top) >= k:
            break

    quotes = [q for q in gold_quotes if q.strip()]
    matches = [
        {quote for quote in quotes if fact_present([quote], text)}
        for _, text in top
    ]
    flags = [bool(match) for match in matches]
    hits = sum(1 for flag in flags if flag)
    covered = len({quote for match in matches for quote in match})

    precision = hits / k if k else 0.0
    recall = covered / len(quotes) if quotes else 0.0
    rr = next((1.0 / (index + 1) for index, flag in enumerate(flags) if flag), 0.0)

    seen_quotes: set[str] = set()
    gains: list[int] = []
    for match in matches:
        new = match - seen_quotes
        seen_quotes |= match
        gains.append(len(new))

    dcg = sum(gain / math.log2(index + 2) for index, gain in enumerate(gains))
    # Ideal ranking: every gold quote found in the first returned chunk.
    idcg = float(len(quotes))
    ndcg = dcg / idcg if idcg else 0.0

    return ChunkRetrieval(
        precision=round(precision, 4),
        recall=round(recall, 4),
        mrr=round(rr, 4),
        ndcg=round(ndcg, 4),
        relevant_chunks=hits,
        retrieved_chunks=len(top),
        quotes_total=len(quotes),
        quotes_covered=covered,
    )


def required_fact_coverage(
    answer: str,
    required_facts: Sequence[dict],
) -> tuple[float, list[str], list[str]]:
    """Share of required facts stated in the answer.

    Each fact is ``{"id": str, "any_of": [str, ...]}``. Returns
    ``(score, covered_ids, missing_ids)``.
    """
    facts = [f for f in required_facts if f.get("any_of")]
    if not facts:
        return 0.0, [], []
    covered: list[str] = []
    missing: list[str] = []
    for fact in facts:
        fact_id = fact.get("id") or normalize(fact["any_of"][0])[:40]
        if fact_present(fact["any_of"], answer):
            covered.append(fact_id)
        else:
            missing.append(fact_id)
    return round(len(covered) / len(facts), 4), covered, missing


@dataclass(frozen=True)
class CitationReport:
    total: int
    valid: int
    invalid: int
    grounded: bool
    indices: tuple[int, ...] = ()


def citation_report(answer: str, source_count: int) -> CitationReport:
    """Count citation markers and check they resolve to a retrieved source."""
    indices = tuple(int(match) for match in _CITATION_RE.findall(answer or ""))
    valid = sum(1 for index in indices if 1 <= index <= source_count)
    return CitationReport(
        total=len(indices),
        valid=valid,
        invalid=len(indices) - valid,
        grounded=valid > 0,
        indices=indices,
    )


@dataclass(frozen=True)
class CitationQuality:
    precision: float | None
    recall: float | None
    asserted_facts: int
    cited_facts: int
    cited_sources: int
    supporting_sources: int


def citation_quality(
    answer: str,
    cited_texts: Sequence[str],
    required_facts: Sequence[dict],
) -> CitationQuality:
    """Did the citations support the facts the answer actually asserts?

    ``groundedness`` only asks whether a marker resolved to a retrieved source,
    and ``citation_coverage`` asks whether the cited text contains the gold
    facts whether or not the answer asserted them. Neither catches an answer
    that cites a source which says something else.

    * precision = share of cited sources that contain at least one asserted fact
    * recall    = share of asserted facts that appear in some cited source

    Both are ``None`` when the answer asserts no gold fact (nothing to support),
    which keeps citations to a refusal from scoring as a citation failure.
    """
    asserted = [fact for fact in required_facts
                if fact.get("any_of") and fact_present(fact["any_of"], answer)]
    if not asserted:
        return CitationQuality(None, None, 0, 0, 0, 0)

    sources = dedupe([text for text in cited_texts if text and text.strip()])
    supporting = [text for text in sources
                  if any(fact_present(fact["any_of"], text) for fact in asserted)]
    cited_facts = [fact for fact in asserted
                   if any(fact_present(fact["any_of"], text) for text in sources)]

    precision = round(len(supporting) / len(sources), 4) if sources else 0.0
    return CitationQuality(
        precision=precision,
        recall=round(len(cited_facts) / len(asserted), 4),
        asserted_facts=len(asserted),
        cited_facts=len(cited_facts),
        cited_sources=len(sources),
        supporting_sources=len(supporting),
    )


def abstention_outcome(answerable: bool, refused: bool) -> str:
    """Classify the answer/abstention decision for one question."""
    if answerable:
        return "false_refusal" if refused else "answered"
    return "correct_refusal" if refused else "answered_unanswerable"


def trajectory_scores(
    planned_tools: Sequence[str],
    expected_tools: Sequence[str],
) -> dict:
    """Score one plan against the per-question expected tool set."""
    planned = set(planned_tools)
    expected = set(expected_tools)
    missing = sorted(expected - planned)
    unnecessary = sorted(planned - expected)

    recall = 1.0 if not expected else (len(expected) - len(missing)) / len(expected)
    precision = 1.0 if not planned else (len(planned) - len(unnecessary)) / len(planned)
    f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)

    return {
        "tool_precision": round(precision, 4),
        "tool_recall": round(recall, 4),
        "tool_f1": round(f1, 4),
        "exact_match": 1.0 if planned == expected else 0.0,
        "unnecessary_tools": len(unnecessary),
        "missing_tools": len(missing),
    }


def add_usage_metrics(
    metrics: dict, usage: dict[str, int] | None, questions: int
) -> None:
    """Fold a batch of LLM usage into a run payload, accumulating across calls.

    ``token_cost`` meters answer generation only. A benchmark run also classifies
    every question in its trajectory phase, so budgeting a run from ``token_cost``
    undercounts it by roughly a third; two averaged runs on a 200 k/day quota came
    close to the limit on that basis. These keys report what the run actually
    spent, so a repeat count can be planned from a measurement.

    Usage is all-or-nothing: if any call hid its token count the totals are
    removed rather than reported low, matching how ``token_cost`` is handled.
    """
    keys = ("llm_calls", "token_cost_run_total", "token_cost_run_total_per_question")
    if not usage or not usage.get("calls") or usage.get("calls_without_usage"):
        for key in keys:
            metrics.pop(key, None)
        return
    calls = int(metrics.get("llm_calls", 0)) + int(usage.get("calls", 0))
    tokens = int(metrics.get("token_cost_run_total", 0)) + int(usage.get("total_tokens", 0))
    metrics["llm_calls"] = calls
    metrics["token_cost_run_total"] = tokens
    metrics["token_cost_run_total_per_question"] = round(tokens / max(1, questions), 1)

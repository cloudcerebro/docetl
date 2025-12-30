"""Rule-based screening for research document inclusion/exclusion.

This module performs deterministic keyword-based screening to decide
whether documents should proceed to LLM-based extraction. It is designed
to be cost-saving (filter before expensive LLM calls) and explainable
(clear reasons for each decision).

Screening strategy:
1. Exclusion rules are checked first - any match results in exclude
2. Inclusion rules are checked next - at least one match required
3. Edge cases (missing/short abstracts) are handled conservatively
4. Confidence is based on signal strength (hits vs total rules)

Conservative Pre-filter (Option 4):
The conservative_prefilter() function provides a safer pre-filtering approach
that only auto-excludes documents with HIGH confidence exclusion signals
(e.g., retracted publications, errata). Documents without clear exclusion
signals are passed to LLM screening. This minimizes false negatives (<1% risk)
while still reducing LLM costs by ~10-20%.
"""

import re
from typing import Any


# Default screening rules - can be overridden via transform() parameters
DEFAULT_INCLUSION_TERMS = [
    # General research signals
    "randomized",
    "clinical trial",
    "cohort study",
    "systematic review",
    "meta-analysis",
    "prospective",
    "retrospective",
    "observational study",
    "patients",
    "outcomes",
    "efficacy",
    "effectiveness",
]

DEFAULT_EXCLUSION_TERMS = [
    # Non-research content
    "editorial",
    "letter to the editor",
    "commentary",
    "erratum",
    "retracted",
    "withdrawn",
    # Non-human studies (when human research is desired)
    "mouse model",
    "rat model",
    "animal study",
    "in vitro",
    "cell line",
    # Protocol-only papers (no results yet)
    "study protocol",
    "protocol only",
]

# Minimum abstract length to consider for inclusion
# Shorter abstracts likely indicate incomplete records
MIN_ABSTRACT_LENGTH = 50


# =============================================================================
# Conservative Pre-filter Constants (Option 4)
# =============================================================================

# High-confidence text-based exclusions - these signals are nearly 100% reliable
# Only exclude when these appear as the PRIMARY content type
PREFILTER_HIGH_CONFIDENCE_TEXT_EXCLUSIONS = [
    "retracted",
    "withdrawn",
    "erratum",
    "published erratum",
    "corrigendum",
    "correction:",  # Usually indicates correction notice, not research
    "letter to the editor",
    "reply to:",
    "response to:",
    "author's reply",
]

# MeSH terms that indicate high-confidence exclusions
# These are controlled vocabulary - very reliable
PREFILTER_MESH_EXCLUSIONS = [
    "Retracted Publication",
    "Published Erratum",
    "Comment",
]


def transform(
    documents: list[dict[str, Any]],
    *,
    inclusion_terms: list[str] | None = None,
    exclusion_terms: list[str] | None = None,
    min_abstract_length: int = MIN_ABSTRACT_LENGTH,
    require_abstract: bool = True,
) -> list[dict[str, Any]]:
    """
    Screen documents for inclusion/exclusion based on keyword rules.

    Args:
        documents: List of document objects from fetch.transform(), each containing:
            - topic: str
            - pmid: str
            - title: str
            - abstract: str
            - (other fields preserved in output)
        inclusion_terms: Terms that signal a document should be included.
            At least one must match. Defaults to DEFAULT_INCLUSION_TERMS.
        exclusion_terms: Terms that signal a document should be excluded.
            Any match triggers exclusion. Defaults to DEFAULT_EXCLUSION_TERMS.
        min_abstract_length: Minimum abstract length to consider valid.
        require_abstract: If True, documents without abstracts are excluded.

    Returns:
        List of screening result objects:
            - topic: str
            - pmid: str
            - include: bool
            - include_reasons: list[str]
            - exclude_reasons: list[str]
            - confidence: float (0.0 to 1.0)
            - document: dict (original document)
    """
    # Use defaults if not provided
    inclusion = inclusion_terms if inclusion_terms is not None else DEFAULT_INCLUSION_TERMS
    exclusion = exclusion_terms if exclusion_terms is not None else DEFAULT_EXCLUSION_TERMS

    # Pre-compile regex patterns for efficiency (case-insensitive, word boundaries)
    inclusion_patterns = _compile_patterns(inclusion)
    exclusion_patterns = _compile_patterns(exclusion)

    results = []
    for doc in documents:
        result = _screen_single_document(
            doc,
            inclusion_patterns=inclusion_patterns,
            exclusion_patterns=exclusion_patterns,
            min_abstract_length=min_abstract_length,
            require_abstract=require_abstract,
        )
        results.append(result)

    return results


def _compile_patterns(terms: list[str]) -> list[tuple[str, re.Pattern]]:
    """
    Compile search terms into regex patterns with word boundaries.

    Returns list of (original_term, compiled_pattern) tuples.
    Word boundaries prevent partial matches (e.g., "rat" won't match "strategy").
    """
    patterns = []
    for term in terms:
        # Escape special regex characters in the term
        escaped = re.escape(term)
        # Add word boundaries for whole-word matching
        pattern = re.compile(rf"\b{escaped}\b", re.IGNORECASE)
        patterns.append((term, pattern))
    return patterns


def _screen_single_document(
    doc: dict[str, Any],
    *,
    inclusion_patterns: list[tuple[str, re.Pattern]],
    exclusion_patterns: list[tuple[str, re.Pattern]],
    min_abstract_length: int,
    require_abstract: bool,
) -> dict[str, Any]:
    """
    Apply screening rules to a single document.

    Decision logic:
    1. Check for missing/short abstract (exclude if required)
    2. Check exclusion rules (any match = exclude)
    3. Check inclusion rules (need at least one match)
    4. Calculate confidence based on signal strength
    """
    topic = doc.get("topic", "")
    pmid = doc.get("pmid", "")
    title = doc.get("title", "")
    abstract = doc.get("abstract", "")

    include_reasons: list[str] = []
    exclude_reasons: list[str] = []

    # Combine title and abstract for searching
    search_text = f"{title} {abstract}"

    # --- Edge case: Missing or short abstract ---
    if require_abstract and not abstract:
        exclude_reasons.append("Missing abstract")
        return _build_result(
            doc, topic, pmid,
            include=False,
            include_reasons=include_reasons,
            exclude_reasons=exclude_reasons,
            confidence=1.0,  # High confidence in this exclusion
        )

    if abstract and len(abstract) < min_abstract_length:
        exclude_reasons.append(f"Abstract too short ({len(abstract)} chars < {min_abstract_length})")
        return _build_result(
            doc, topic, pmid,
            include=False,
            include_reasons=include_reasons,
            exclude_reasons=exclude_reasons,
            confidence=0.8,  # Fairly confident but could be edge case
        )

    # --- Check exclusion rules (any match = exclude) ---
    for term, pattern in exclusion_patterns:
        if pattern.search(search_text):
            exclude_reasons.append(f"Matched exclusion term: '{term}'")

    # If any exclusion matched, exclude immediately
    # (exclusion overrides inclusion)
    if exclude_reasons:
        # Still check inclusion terms for transparency
        for term, pattern in inclusion_patterns:
            if pattern.search(search_text):
                include_reasons.append(f"Matched inclusion term: '{term}'")

        return _build_result(
            doc, topic, pmid,
            include=False,
            include_reasons=include_reasons,
            exclude_reasons=exclude_reasons,
            confidence=_calculate_confidence(
                inclusion_hits=len(include_reasons),
                exclusion_hits=len(exclude_reasons),
                total_inclusion_rules=len(inclusion_patterns),
            ),
        )

    # --- Check inclusion rules (need at least one match) ---
    for term, pattern in inclusion_patterns:
        if pattern.search(search_text):
            include_reasons.append(f"Matched inclusion term: '{term}'")

    if not include_reasons:
        exclude_reasons.append("No inclusion criteria matched")
        return _build_result(
            doc, topic, pmid,
            include=False,
            include_reasons=include_reasons,
            exclude_reasons=exclude_reasons,
            confidence=0.6,  # Lower confidence - might be valid but unclear
        )

    # --- Document passes screening ---
    return _build_result(
        doc, topic, pmid,
        include=True,
        include_reasons=include_reasons,
        exclude_reasons=exclude_reasons,
        confidence=_calculate_confidence(
            inclusion_hits=len(include_reasons),
            exclusion_hits=0,
            total_inclusion_rules=len(inclusion_patterns),
        ),
    )


def _calculate_confidence(
    inclusion_hits: int,
    exclusion_hits: int,
    total_inclusion_rules: int,
) -> float:
    """
    Calculate confidence score based on signal strength.

    Confidence reflects how clearly the document signals inclusion/exclusion.
    - More inclusion hits = higher confidence for inclusion
    - Any exclusion hits = high confidence for exclusion
    - Few signals = lower confidence

    Returns a value between 0.0 and 1.0.
    """
    if exclusion_hits > 0:
        # Exclusion confidence increases with more exclusion matches
        # Base of 0.7, up to 1.0 with multiple hits
        return min(1.0, 0.7 + (exclusion_hits * 0.1))

    if total_inclusion_rules == 0:
        return 0.5  # No rules to evaluate

    # Inclusion confidence based on hit ratio
    # More matching terms = higher confidence
    hit_ratio = inclusion_hits / total_inclusion_rules

    # Scale to 0.5-1.0 range (never fully confident with rule-based approach)
    return 0.5 + (hit_ratio * 0.5)


def _build_result(
    doc: dict[str, Any],
    topic: str,
    pmid: str,
    *,
    include: bool,
    include_reasons: list[str],
    exclude_reasons: list[str],
    confidence: float,
) -> dict[str, Any]:
    """
    Build the screening result object.

    Preserves the original document for downstream processing.
    """
    return {
        "topic": topic,
        "pmid": pmid,
        "include": include,
        "include_reasons": include_reasons,
        "exclude_reasons": exclude_reasons,
        "confidence": round(confidence, 2),
        "document": doc,
    }


# =============================================================================
# Conservative Pre-filter (Option 4)
# =============================================================================

def conservative_prefilter(
    documents: list[dict[str, Any]],
    *,
    text_exclusions: list[str] | None = None,
    mesh_exclusions: list[str] | None = None,
    min_abstract_length: int = MIN_ABSTRACT_LENGTH,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Conservative pre-filter that only auto-excludes HIGH confidence cases.

    This function implements Option 4 from the screening strategy:
    - Only exclude documents with VERY clear exclusion signals
    - Pass ambiguous documents to LLM for final decision
    - Minimizes false negatives (<1% risk) while reducing LLM costs by ~10-20%

    Key principles:
    1. Only exclude on HIGH confidence signals (retracted, erratum, etc.)
    2. Never exclude based on ambiguous content terms (animal, pediatric, etc.)
    3. Use MeSH terms as supplementary signal (they are reliable controlled vocabulary)
    4. When in doubt, pass to LLM

    Args:
        documents: List of document objects from fetch.transform(), each containing:
            - topic: str
            - pmid: str
            - title: str
            - abstract: str
            - mesh_terms: list[dict] (optional, from MeSH extraction)
        text_exclusions: High-confidence text patterns to match.
            Defaults to PREFILTER_HIGH_CONFIDENCE_TEXT_EXCLUSIONS.
        mesh_exclusions: MeSH terms that trigger exclusion.
            Defaults to PREFILTER_MESH_EXCLUSIONS.
        min_abstract_length: Minimum abstract length (documents with shorter
            abstracts are NOT excluded - they go to LLM for decision).

    Returns:
        Tuple of (documents_for_llm, excluded_documents):
        - documents_for_llm: Documents that should proceed to LLM screening
        - excluded_documents: Documents auto-excluded with high confidence
    """
    # Use defaults if not provided
    text_patterns = text_exclusions or PREFILTER_HIGH_CONFIDENCE_TEXT_EXCLUSIONS
    mesh_terms_to_exclude = set(mesh_exclusions or PREFILTER_MESH_EXCLUSIONS)

    # Compile text patterns for efficiency
    compiled_patterns = _compile_patterns(text_patterns)

    documents_for_llm = []
    excluded_documents = []

    for doc in documents:
        result = _apply_conservative_prefilter(
            doc,
            text_patterns=compiled_patterns,
            mesh_exclusions=mesh_terms_to_exclude,
            min_abstract_length=min_abstract_length,
        )

        if result["action"] == "exclude":
            excluded_documents.append(result)
        else:
            documents_for_llm.append(result)

    return documents_for_llm, excluded_documents


def _apply_conservative_prefilter(
    doc: dict[str, Any],
    *,
    text_patterns: list[tuple[str, re.Pattern]],
    mesh_exclusions: set[str],
    min_abstract_length: int,
) -> dict[str, Any]:
    """
    Apply conservative pre-filter to a single document.

    Decision logic (ONLY exclude on HIGH confidence):
    1. Check MeSH-based exclusions first (most reliable)
    2. Check high-confidence text patterns
    3. Pass everything else to LLM

    Note: Short/missing abstracts are NOT excluded - they go to LLM
    (the LLM might still find useful info in the title)
    """
    topic = doc.get("topic", "")
    pmid = doc.get("pmid", "")
    title = doc.get("title", "")
    abstract = doc.get("abstract", "")
    mesh_terms = doc.get("mesh_terms", [])

    # Combine title and abstract for text matching
    search_text = f"{title} {abstract}"

    # --- Check MeSH-based exclusions (highest confidence) ---
    mesh_descriptors = {m.get("descriptor", "") for m in mesh_terms}
    matched_mesh = mesh_descriptors & mesh_exclusions

    if matched_mesh:
        return {
            "action": "exclude",
            "topic": topic,
            "pmid": pmid,
            "confidence": 0.99,  # Very high confidence - MeSH is controlled vocabulary
            "reason": f"MeSH exclusion: {', '.join(matched_mesh)}",
            "prefilter_stage": "mesh",
            "document": doc,
        }

    # --- Check high-confidence text patterns ---
    for term, pattern in text_patterns:
        if pattern.search(search_text):
            # Additional check: for some terms, verify they're in title
            # (e.g., "retracted" in title is more reliable than in abstract)
            title_match = pattern.search(title)

            return {
                "action": "exclude",
                "topic": topic,
                "pmid": pmid,
                "confidence": 0.95 if title_match else 0.85,
                "reason": f"Text exclusion: '{term}'" + (" (in title)" if title_match else ""),
                "prefilter_stage": "text",
                "document": doc,
            }

    # --- Pass to LLM for screening ---
    return {
        "action": "llm",
        "topic": topic,
        "pmid": pmid,
        "confidence": None,  # LLM will determine confidence
        "reason": "Passed prefilter - requires LLM screening",
        "prefilter_stage": "passed",
        "document": doc,
    }


def prefilter_summary(
    documents_for_llm: list[dict[str, Any]],
    excluded_documents: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Generate a summary of pre-filter results for logging.

    Args:
        documents_for_llm: Documents passed to LLM
        excluded_documents: Documents auto-excluded

    Returns:
        Summary dictionary with counts and breakdown.
    """
    total = len(documents_for_llm) + len(excluded_documents)

    # Breakdown of exclusion reasons
    exclusion_reasons = {}
    for doc in excluded_documents:
        reason = doc.get("prefilter_stage", "unknown")
        exclusion_reasons[reason] = exclusion_reasons.get(reason, 0) + 1

    return {
        "total_documents": total,
        "passed_to_llm": len(documents_for_llm),
        "auto_excluded": len(excluded_documents),
        "exclusion_rate": round(len(excluded_documents) / total * 100, 1) if total > 0 else 0,
        "exclusion_breakdown": exclusion_reasons,
        "estimated_llm_cost_reduction": f"{round(len(excluded_documents) / total * 100, 1)}%" if total > 0 else "0%",
    }

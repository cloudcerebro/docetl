"""LLM-based screening for systematic literature reviews.

This module evaluates research paper abstracts against user-specified
inclusion and exclusion criteria using an LLM. It provides:

1. Detailed criteria matching with evidence quotes
2. Confidence scores for each decision
3. Integration with DocETL's MapOperation and FilterOperation

Architecture: Two-Phase Screening Approach
- Phase 1 (MapOperation): Evaluates each criterion, adds screening_* fields
- Phase 2 (FilterOperation): Filters based on screening_decision field

MeSH terms are included as SUPPLEMENTARY context - NOT primary criteria.
The LLM uses them to inform its decision but evaluates primarily against
the title and abstract content.
"""

import json
import os
from typing import Any

import requests

from ops.common.logging import get_logger

logger = get_logger(__name__)

# OpenAI API endpoint
OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"

# Default model and settings
DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_TEMPERATURE = 0.0
DEFAULT_CONFIDENCE_THRESHOLD = 0.6


# =============================================================================
# Prompts
# =============================================================================

SCREENING_SYSTEM_PROMPT = """You are a systematic literature review screening assistant. Your task is to evaluate research paper abstracts against specific inclusion and exclusion criteria.

STRICT RULES:
1. Output ONLY valid JSON - no markdown, no explanations, no text before or after
2. Evaluate ONLY based on information in the title and abstract
3. NEVER hallucinate or infer information not explicitly stated
4. For each criterion, provide:
   - "met": boolean indicating if the criterion is satisfied
   - "evidence": exact verbatim quote from the abstract supporting this (or null if no evidence)
   - "reasoning": brief explanation of your decision
5. A document should be INCLUDED if:
   - At least ONE inclusion criterion is met, AND
   - NO exclusion criteria are met
6. When uncertain, ERR ON THE SIDE OF INCLUSION (let full-text review decide edge cases)
7. MeSH terms provide supplementary context - use them to inform your decision but base your evaluation primarily on title/abstract content

OUTPUT FORMAT (strict JSON):
{
  "screening_decision": true or false,
  "screening_confidence": 0.0 to 1.0,
  "screening_summary": "Brief human-readable summary of the decision",
  "inclusion_matches": [
    {
      "criterion": "The criterion text",
      "met": true or false,
      "evidence": "Exact quote from abstract" or null,
      "reasoning": "Why this criterion is/isn't met"
    }
  ],
  "exclusion_matches": [
    {
      "criterion": "The criterion text",
      "met": true or false,
      "evidence": "Exact quote from abstract" or null,
      "reasoning": "Why this criterion is/isn't met"
    }
  ]
}"""


SCREENING_USER_PROMPT_TEMPLATE = """Evaluate this research paper for inclusion in a systematic literature review.

TITLE: {title}

ABSTRACT:
{abstract}

{mesh_section}

INCLUSION CRITERIA (at least one must be met to include):
{inclusion_criteria}

EXCLUSION CRITERIA (if ANY are met, exclude the paper):
{exclusion_criteria}

Remember:
- Output ONLY valid JSON
- Base your decision on title/abstract content
- Use MeSH terms as supplementary confirmation only
- When uncertain, err on the side of INCLUSION
- Provide verbatim evidence quotes for each criterion evaluation"""


JSON_REPAIR_PROMPT = """The previous output was not valid JSON. Please output ONLY a valid JSON object with this exact structure:

{
  "screening_decision": true or false,
  "screening_confidence": 0.0 to 1.0,
  "screening_summary": "Brief summary",
  "inclusion_matches": [{"criterion": "...", "met": true/false, "evidence": "..." or null, "reasoning": "..."}],
  "exclusion_matches": [{"criterion": "...", "met": true/false, "evidence": "..." or null, "reasoning": "..."}]
}

Output ONLY the JSON, nothing else."""


# =============================================================================
# Main Transform Function
# =============================================================================

def transform(
    documents: list[dict[str, Any]],
    *,
    inclusion_criteria: list[str],
    exclusion_criteria: list[str],
    api_key: str | None = None,
    model: str = DEFAULT_MODEL,
    temperature: float = DEFAULT_TEMPERATURE,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    include_mesh_terms: bool = True,
) -> list[dict[str, Any]]:
    """
    Screen documents using an LLM against inclusion/exclusion criteria.

    This function implements the LLM screening phase that follows the
    conservative pre-filter. Each document is evaluated against natural
    language criteria, with detailed evidence extraction.

    Args:
        documents: List of document objects (from fetch or prefilter), containing:
            - topic: str
            - pmid: str
            - title: str (or in document.title)
            - abstract: str (or in document.abstract)
            - mesh_terms: list[dict] (optional)
        inclusion_criteria: Natural language criteria for inclusion.
            At least one must be met for document to be included.
        exclusion_criteria: Natural language criteria for exclusion.
            If any are met, document is excluded.
        api_key: OpenAI API key. If not provided, uses OPENAI_API_KEY env var.
        model: OpenAI model to use (default: gpt-4o-mini).
        temperature: Sampling temperature (default: 0.0 for deterministic output).
        confidence_threshold: Minimum confidence to trust the decision (default: 0.6).
        include_mesh_terms: Whether to include MeSH terms in the prompt.

    Returns:
        List of screening result objects with:
            - All original document fields
            - screening_decision: bool
            - screening_confidence: float
            - screening_summary: str
            - inclusion_matches: list[dict]
            - exclusion_matches: list[dict]
    """
    # Get API key from parameter or environment
    resolved_api_key = api_key or os.environ.get("OPENAI_API_KEY")
    if not resolved_api_key:
        raise ValueError("OpenAI API key required. Set OPENAI_API_KEY or pass api_key parameter.")

    if not inclusion_criteria:
        raise ValueError("At least one inclusion criterion is required")

    results = []

    for doc in documents:
        result = _screen_single_document(
            doc,
            inclusion_criteria=inclusion_criteria,
            exclusion_criteria=exclusion_criteria,
            api_key=resolved_api_key,
            model=model,
            temperature=temperature,
            include_mesh_terms=include_mesh_terms,
        )
        results.append(result)

    logger.info(
        "LLM screening complete: %d/%d included",
        sum(1 for r in results if r.get("screening_decision")),
        len(results),
    )

    return results


def _screen_single_document(
    doc: dict[str, Any],
    *,
    inclusion_criteria: list[str],
    exclusion_criteria: list[str],
    api_key: str,
    model: str,
    temperature: float,
    include_mesh_terms: bool,
) -> dict[str, Any]:
    """
    Screen a single document using the LLM.

    Returns the original document with screening_* fields added.
    """
    # Extract document fields (handle both direct fields and nested 'document' structure)
    if "document" in doc:
        inner_doc = doc["document"]
        title = inner_doc.get("title", "")
        abstract = inner_doc.get("abstract", "")
        mesh_terms = inner_doc.get("mesh_terms", [])
    else:
        title = doc.get("title", "")
        abstract = doc.get("abstract", "")
        mesh_terms = doc.get("mesh_terms", [])

    # Build MeSH section for prompt
    mesh_section = _build_mesh_section(mesh_terms) if include_mesh_terms and mesh_terms else ""

    # Build criteria lists for prompt
    inclusion_list = "\n".join(f"- {c}" for c in inclusion_criteria)
    exclusion_list = "\n".join(f"- {c}" for c in exclusion_criteria) if exclusion_criteria else "- None specified"

    # Build user prompt
    user_prompt = SCREENING_USER_PROMPT_TEMPLATE.format(
        title=title,
        abstract=abstract,
        mesh_section=mesh_section,
        inclusion_criteria=inclusion_list,
        exclusion_criteria=exclusion_list,
    )

    try:
        screening_result = _call_llm_with_retry(
            api_key=api_key,
            model=model,
            temperature=temperature,
            user_prompt=user_prompt,
        )

        # Merge screening results with original document
        result = {**doc}
        result.update(screening_result)
        return result

    except Exception as e:
        logger.error("LLM screening failed for PMID %s: %s", doc.get("pmid", "unknown"), e)

        # Return document with error - mark as include (conservative)
        return {
            **doc,
            "screening_decision": True,  # Include on error (conservative)
            "screening_confidence": 0.0,
            "screening_summary": f"Screening error: {e}",
            "inclusion_matches": [],
            "exclusion_matches": [],
            "screening_error": str(e),
        }


def _build_mesh_section(mesh_terms: list[dict[str, Any]]) -> str:
    """
    Build the MeSH section for the prompt.

    Separates major and minor topics for clarity.
    """
    if not mesh_terms:
        return ""

    major_topics = [m["descriptor"] for m in mesh_terms if m.get("major_topic")]
    minor_topics = [m["descriptor"] for m in mesh_terms if not m.get("major_topic")]

    lines = ["SUPPLEMENTARY CONTEXT - MeSH Terms (use to inform your decision):"]

    if major_topics:
        lines.append(f"Major Topics: {', '.join(major_topics)}")
    if minor_topics:
        lines.append(f"Minor Topics: {', '.join(minor_topics[:10])}")  # Limit to avoid prompt bloat

    lines.append("")
    lines.append("Note: MeSH terms are standardized topic labels. Use them as supplementary")
    lines.append("confirmation, but base your decision primarily on the title/abstract content.")

    return "\n".join(lines)


def _call_llm_with_retry(
    *,
    api_key: str,
    model: str,
    temperature: float,
    user_prompt: str,
) -> dict[str, Any]:
    """
    Call OpenAI API and parse JSON response, with one retry on parse failure.

    Returns the parsed screening result dictionary.
    """
    messages = [
        {"role": "system", "content": SCREENING_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    # First attempt
    response_text = _call_openai(api_key, model, temperature, messages)
    parsed = _try_parse_json(response_text)

    if parsed is not None:
        return parsed

    # Retry with repair prompt
    messages.append({"role": "assistant", "content": response_text})
    messages.append({"role": "user", "content": JSON_REPAIR_PROMPT})

    response_text = _call_openai(api_key, model, temperature, messages)
    parsed = _try_parse_json(response_text)

    if parsed is not None:
        # Lower confidence due to retry
        parsed["screening_confidence"] = parsed.get("screening_confidence", 0.5) * 0.8
        return parsed

    # Both attempts failed
    raise ValueError(f"Failed to parse JSON after retry. Last response: {response_text[:200]}")


def _call_openai(
    api_key: str,
    model: str,
    temperature: float,
    messages: list[dict[str, str]],
) -> str:
    """
    Make a request to OpenAI Chat Completions API.

    Returns the assistant's response text.
    """
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }

    response = requests.post(
        OPENAI_API_URL,
        headers=headers,
        json=payload,
        timeout=60,
    )
    response.raise_for_status()

    data = response.json()
    return data["choices"][0]["message"]["content"]


def _try_parse_json(text: str) -> dict[str, Any] | None:
    """
    Attempt to parse JSON from LLM response.

    Handles common issues like markdown code blocks.
    Returns None if parsing fails.
    """
    # Strip whitespace
    text = text.strip()

    # Remove markdown code blocks if present
    if text.startswith("```"):
        lines = text.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)

    try:
        parsed = json.loads(text)
        if _validate_screening_structure(parsed):
            return parsed
        return None
    except json.JSONDecodeError:
        return None


def _validate_screening_structure(data: Any) -> bool:
    """
    Validate that parsed JSON has the expected screening structure.
    """
    if not isinstance(data, dict):
        return False

    required_fields = ["screening_decision", "screening_confidence", "inclusion_matches", "exclusion_matches"]

    for field in required_fields:
        if field not in data:
            return False

    # Validate types
    if not isinstance(data["screening_decision"], bool):
        return False
    if not isinstance(data["screening_confidence"], (int, float)):
        return False
    if not isinstance(data["inclusion_matches"], list):
        return False
    if not isinstance(data["exclusion_matches"], list):
        return False

    return True


# =============================================================================
# DocETL Operation Config Generators
# =============================================================================

def get_llm_screen_map_config(
    *,
    inclusion_criteria: list[str],
    exclusion_criteria: list[str],
    model: str = DEFAULT_MODEL,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> dict[str, Any]:
    """
    Generate DocETL MapOperation config for LLM screening evaluation.

    This is Phase 1 of the two-phase screening approach.
    The MapOperation evaluates each criterion and adds screening_* fields.

    Args:
        inclusion_criteria: List of inclusion criteria strings.
        exclusion_criteria: List of exclusion criteria strings.
        model: LLM model to use.
        confidence_threshold: Minimum confidence for decisions.

    Returns:
        DocETL MapOperation configuration dictionary.
    """
    # Build the prompt for the map operation
    inclusion_list = "\\n".join(f"- {c}" for c in inclusion_criteria)
    exclusion_list = "\\n".join(f"- {c}" for c in exclusion_criteria) if exclusion_criteria else "- None"

    prompt = f"""Evaluate this research paper for inclusion in a systematic literature review.

TITLE: {{{{ input.title }}}}

ABSTRACT:
{{{{ input.abstract }}}}

{{%- if input.mesh_terms %}}
SUPPLEMENTARY CONTEXT - MeSH Terms:
Major Topics: {{{{ input.mesh_terms | selectattr('major_topic') | map(attribute='descriptor') | join(', ') }}}}
{{%- endif %}}

INCLUSION CRITERIA (at least one must be met):
{inclusion_list}

EXCLUSION CRITERIA (if ANY are met, exclude):
{exclusion_list}

Evaluate each criterion and provide your decision with evidence."""

    return {
        "name": "screen_evaluate",
        "type": "map",
        "prompt": prompt,
        "model": model,
        "output": {
            "schema": {
                "screening_decision": "boolean",
                "screening_confidence": "float",
                "screening_summary": "string",
                "inclusion_matches": [
                    {
                        "criterion": "string",
                        "met": "boolean",
                        "evidence": "string",
                        "reasoning": "string",
                    }
                ],
                "exclusion_matches": [
                    {
                        "criterion": "string",
                        "met": "boolean",
                        "evidence": "string",
                        "reasoning": "string",
                    }
                ],
            }
        },
    }


def get_llm_screen_filter_config(
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> dict[str, Any]:
    """
    Generate DocETL FilterOperation config for filtering screened documents.

    This is Phase 2 of the two-phase screening approach.
    The FilterOperation reads the screening_decision field and filters.

    Args:
        confidence_threshold: Minimum confidence to trust exclusion.

    Returns:
        DocETL FilterOperation configuration dictionary.
    """
    return {
        "name": "screen_filter",
        "type": "filter",
        "prompt": f"""Based on the screening evaluation, should this document be included in the review?

Screening Decision: {{{{ input.screening_decision }}}}
Confidence: {{{{ input.screening_confidence }}}}
Summary: {{{{ input.screening_summary }}}}

Rules:
1. If screening_decision is true, INCLUDE the document
2. If screening_decision is false AND confidence >= {confidence_threshold}, EXCLUDE
3. If screening_decision is false BUT confidence < {confidence_threshold}, INCLUDE (uncertain)

Should this document be included?""",
        "model": "gpt-4o-mini",  # Simple decision, use small model
        "output": {
            "schema": {
                "include": "boolean",
            }
        },
    }


# =============================================================================
# Utility Functions
# =============================================================================

def screening_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Generate a summary of LLM screening results.

    Args:
        results: List of screening results from transform().

    Returns:
        Summary dictionary with statistics.
    """
    total = len(results)
    included = sum(1 for r in results if r.get("screening_decision"))
    excluded = total - included
    errors = sum(1 for r in results if r.get("screening_error"))

    avg_confidence = (
        sum(r.get("screening_confidence", 0) for r in results) / total
        if total > 0
        else 0
    )

    return {
        "total_screened": total,
        "included": included,
        "excluded": excluded,
        "errors": errors,
        "inclusion_rate": round(included / total * 100, 1) if total > 0 else 0,
        "average_confidence": round(avg_confidence, 2),
    }

"""LLM-based structured extraction for research papers.

This module extracts PICO-style research attributes (Population, Intervention,
Study Design, Outcomes) from screened papers using an LLM. Each extracted
field includes the value, verbatim evidence from the abstract, and source section.

Extraction strategy:
1. Only process documents that passed screening (include=True)
2. Use a strict system prompt to enforce JSON output and prevent hallucination
3. Require verbatim evidence from the abstract for each extracted value
4. Retry once with JSON repair prompt if parsing fails
5. Return null for missing information (never hallucinate)
"""

import json
import os
from typing import Any

import requests

# OpenAI API endpoint
OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"

# Default model - gpt-4o-mini is cost-effective and capable
DEFAULT_MODEL = "gpt-4o-mini"

# Temperature 0 for deterministic extraction
DEFAULT_TEMPERATURE = 0.0


# =============================================================================
# Prompts
# =============================================================================

SYSTEM_PROMPT = """You are a precise research paper extraction assistant. Your task is to extract specific structured information from medical/scientific abstracts.

STRICT RULES:
1. Output ONLY valid JSON - no markdown, no explanations, no text before or after
2. Extract information ONLY from the provided title and abstract
3. NEVER hallucinate or infer information not explicitly stated
4. For each field, provide:
   - "value": The extracted information (string or null if not found)
   - "evidence": The EXACT verbatim quote from the abstract supporting this (string or null)
   - "section": Which part of the abstract the evidence came from: "Background", "Methods", "Results", "Conclusions", or null
5. If information is not explicitly stated, set ALL three sub-fields to null
6. Evidence must be copied EXACTLY from the text - no paraphrasing

OUTPUT FORMAT (strict JSON):
{
  "population": {
    "value": "description of study population or null",
    "evidence": "exact quote or null",
    "section": "section name or null"
  },
  "intervention": {
    "value": "intervention/treatment studied or null",
    "evidence": "exact quote or null",
    "section": "section name or null"
  },
  "study_design": {
    "value": "type of study (RCT, cohort, meta-analysis, etc.) or null",
    "evidence": "exact quote or null",
    "section": "section name or null"
  },
  "outcomes": {
    "value": "primary outcomes measured or null",
    "evidence": "exact quote or null",
    "section": "section name or null"
  }
}"""

USER_PROMPT_TEMPLATE = """Extract structured information from this research paper.

TITLE: {title}

ABSTRACT:
{abstract}

Remember:
- Output ONLY the JSON object
- Use null for any field where information is not explicitly stated
- Evidence must be EXACT quotes from the abstract above"""

JSON_REPAIR_PROMPT = """The previous output was not valid JSON. Please output ONLY a valid JSON object with this exact structure:

{
  "population": {"value": "...", "evidence": "...", "section": "..."},
  "intervention": {"value": "...", "evidence": "...", "section": "..."},
  "study_design": {"value": "...", "evidence": "...", "section": "..."},
  "outcomes": {"value": "...", "evidence": "...", "section": "..."}
}

Use null for any missing values. Output ONLY the JSON, nothing else."""


# =============================================================================
# Main entry point
# =============================================================================

def transform(
    screened_results: list[dict[str, Any]],
    *,
    api_key: str | None = None,
    model: str = DEFAULT_MODEL,
    temperature: float = DEFAULT_TEMPERATURE,
) -> list[dict[str, Any]]:
    """
    Extract structured research attributes from screened papers using an LLM.

    Args:
        screened_results: List of screening result objects from screen.transform().
            Only items with include=True will be processed.
        api_key: OpenAI API key. If not provided, uses OPENAI_API_KEY env var.
        model: OpenAI model to use (default: gpt-4o-mini).
        temperature: Sampling temperature (default: 0.0 for deterministic output).

    Returns:
        List of extraction result objects with structured PICO fields.
        Items that were excluded in screening are skipped.
        Items that fail extraction include an "error" field.
    """
    # Get API key from parameter or environment
    resolved_api_key = api_key or os.environ.get("OPENAI_API_KEY")
    if not resolved_api_key:
        raise ValueError("OpenAI API key required. Set OPENAI_API_KEY or pass api_key parameter.")

    results = []

    for item in screened_results:
        # Skip excluded documents
        if not item.get("include", False):
            continue

        result = _extract_single_document(
            item,
            api_key=resolved_api_key,
            model=model,
            temperature=temperature,
        )
        results.append(result)

    return results


# =============================================================================
# Single document extraction
# =============================================================================

def _extract_single_document(
    screened_item: dict[str, Any],
    *,
    api_key: str,
    model: str,
    temperature: float,
) -> dict[str, Any]:
    """
    Extract structured fields from a single document.

    Returns extraction result even on failure (with error field).
    """
    topic = screened_item.get("topic", "")
    pmid = screened_item.get("pmid", "")
    document = screened_item.get("document", {})
    title = document.get("title", "")
    abstract = document.get("abstract", "")

    # Build user prompt with document content
    user_prompt = USER_PROMPT_TEMPLATE.format(title=title, abstract=abstract)

    # Attempt extraction
    try:
        extracted, confidence = _call_llm_with_retry(
            api_key=api_key,
            model=model,
            temperature=temperature,
            user_prompt=user_prompt,
        )

        return {
            "topic": topic,
            "pmid": pmid,
            "extracted": extracted,
            "confidence": confidence,
            "source": "pubmed",
        }

    except Exception as e:
        # Return error result instead of crashing pipeline
        return {
            "topic": topic,
            "pmid": pmid,
            "extracted": _empty_extraction(),
            "confidence": 0.0,
            "source": "pubmed",
            "error": str(e),
        }


def _call_llm_with_retry(
    *,
    api_key: str,
    model: str,
    temperature: float,
    user_prompt: str,
) -> tuple[dict[str, Any], float]:
    """
    Call OpenAI API and parse JSON response, with one retry on parse failure.

    Returns (extracted_data, confidence_score).
    """
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    # First attempt
    response_text = _call_openai(api_key, model, temperature, messages)
    extracted = _try_parse_json(response_text)

    if extracted is not None:
        confidence = _calculate_extraction_confidence(extracted)
        return extracted, confidence

    # Retry with repair prompt
    messages.append({"role": "assistant", "content": response_text})
    messages.append({"role": "user", "content": JSON_REPAIR_PROMPT})

    response_text = _call_openai(api_key, model, temperature, messages)
    extracted = _try_parse_json(response_text)

    if extracted is not None:
        # Lower confidence due to retry
        confidence = _calculate_extraction_confidence(extracted) * 0.8
        return extracted, confidence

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
        # Remove opening fence (with optional language tag)
        lines = text.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        # Remove closing fence
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines)

    try:
        parsed = json.loads(text)
        # Validate structure
        if _validate_extraction_structure(parsed):
            return parsed
        return None
    except json.JSONDecodeError:
        return None


def _validate_extraction_structure(data: Any) -> bool:
    """
    Validate that parsed JSON has the expected structure.

    Expected fields: population, intervention, study_design, outcomes
    Each should have: value, evidence, section
    """
    if not isinstance(data, dict):
        return False

    required_fields = ["population", "intervention", "study_design", "outcomes"]

    for field in required_fields:
        if field not in data:
            return False
        if not isinstance(data[field], dict):
            return False
        # Sub-fields can be null, but keys should exist
        sub_fields = {"value", "evidence", "section"}
        if not sub_fields.issubset(data[field].keys()):
            return False

    return True


def _calculate_extraction_confidence(extracted: dict[str, Any]) -> float:
    """
    Calculate confidence based on extraction completeness.

    Higher confidence when more fields have non-null values with evidence.
    """
    fields = ["population", "intervention", "study_design", "outcomes"]
    total_score = 0.0

    for field in fields:
        field_data = extracted.get(field, {})
        value = field_data.get("value")
        evidence = field_data.get("evidence")

        if value is not None and evidence is not None:
            # Full credit: value with evidence
            total_score += 1.0
        elif value is not None:
            # Partial credit: value without evidence (suspicious)
            total_score += 0.3

    # Normalize to 0-1 range
    return round(total_score / len(fields), 2)


def _empty_extraction() -> dict[str, Any]:
    """Return empty extraction structure for error cases."""
    empty_field = {"value": None, "evidence": None, "section": None}
    return {
        "population": empty_field.copy(),
        "intervention": empty_field.copy(),
        "study_design": empty_field.copy(),
        "outcomes": empty_field.copy(),
    }

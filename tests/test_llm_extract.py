"""Tests for ops/extract/llm_extract.py (mocked, no real API calls)."""

import json
from unittest.mock import Mock, patch

from ops.extract.llm_extract import (
    transform,
    _try_parse_json,
    _validate_extraction_structure,
    _calculate_extraction_confidence,
    _empty_extraction,
    SYSTEM_PROMPT,
    USER_PROMPT_TEMPLATE,
)


# =============================================================================
# Sample data
# =============================================================================

SAMPLE_SCREENED_INCLUDE = {
    "topic": "heart failure telemedicine",
    "pmid": "12345678",
    "include": True,
    "include_reasons": ["Matched: randomized"],
    "exclude_reasons": [],
    "confidence": 0.7,
    "document": {
        "title": "Telemedicine for Heart Failure: A Randomized Trial",
        "abstract": "BACKGROUND: Heart failure affects millions. METHODS: We conducted a randomized controlled trial of 500 adult patients with chronic heart failure. Patients were randomized to telemedicine monitoring or usual care. RESULTS: The telemedicine group showed 30% reduction in hospital readmissions. CONCLUSIONS: Telemedicine is effective for heart failure management.",
        "journal": "Journal of Cardiology",
        "year": 2022,
        "source": "pubmed",
    },
}

SAMPLE_SCREENED_EXCLUDE = {
    "topic": "heart failure telemedicine",
    "pmid": "99999999",
    "include": False,
    "include_reasons": [],
    "exclude_reasons": ["Editorial"],
    "confidence": 0.9,
    "document": {
        "title": "Editorial on Telemedicine",
        "abstract": "This is an editorial.",
        "journal": "Journal",
        "year": 2022,
        "source": "pubmed",
    },
}

VALID_LLM_RESPONSE = json.dumps({
    "population": {
        "value": "500 adult patients with chronic heart failure",
        "evidence": "500 adult patients with chronic heart failure",
        "section": "Methods"
    },
    "intervention": {
        "value": "telemedicine monitoring",
        "evidence": "Patients were randomized to telemedicine monitoring or usual care",
        "section": "Methods"
    },
    "study_design": {
        "value": "randomized controlled trial",
        "evidence": "We conducted a randomized controlled trial",
        "section": "Methods"
    },
    "outcomes": {
        "value": "30% reduction in hospital readmissions",
        "evidence": "The telemedicine group showed 30% reduction in hospital readmissions",
        "section": "Results"
    }
})


# =============================================================================
# Test JSON parsing
# =============================================================================

def test_try_parse_json_valid():
    """Valid JSON should parse correctly."""
    result = _try_parse_json(VALID_LLM_RESPONSE)
    assert result is not None
    assert result["population"]["value"] == "500 adult patients with chronic heart failure"


def test_try_parse_json_with_markdown():
    """JSON wrapped in markdown code blocks should parse."""
    wrapped = f"```json\n{VALID_LLM_RESPONSE}\n```"
    result = _try_parse_json(wrapped)
    assert result is not None
    assert "population" in result


def test_try_parse_json_invalid():
    """Invalid JSON should return None."""
    result = _try_parse_json("not valid json {")
    assert result is None


def test_try_parse_json_wrong_structure():
    """Valid JSON with wrong structure should return None."""
    wrong = json.dumps({"wrong": "structure"})
    result = _try_parse_json(wrong)
    assert result is None


# =============================================================================
# Test validation
# =============================================================================

def test_validate_extraction_structure_valid():
    """Valid structure should pass."""
    data = json.loads(VALID_LLM_RESPONSE)
    assert _validate_extraction_structure(data) is True


def test_validate_extraction_structure_missing_field():
    """Missing required field should fail."""
    data = {
        "population": {"value": "x", "evidence": "x", "section": "x"},
        # missing intervention, study_design, outcomes
    }
    assert _validate_extraction_structure(data) is False


def test_validate_extraction_structure_missing_subfield():
    """Missing sub-field should fail."""
    data = {
        "population": {"value": "x"},  # missing evidence, section
        "intervention": {"value": "x", "evidence": "x", "section": "x"},
        "study_design": {"value": "x", "evidence": "x", "section": "x"},
        "outcomes": {"value": "x", "evidence": "x", "section": "x"},
    }
    assert _validate_extraction_structure(data) is False


# =============================================================================
# Test confidence calculation
# =============================================================================

def test_confidence_full_extraction():
    """Full extraction with all evidence should give high confidence."""
    data = json.loads(VALID_LLM_RESPONSE)
    confidence = _calculate_extraction_confidence(data)
    assert confidence == 1.0


def test_confidence_partial_extraction():
    """Partial extraction should give lower confidence."""
    data = {
        "population": {"value": "patients", "evidence": "patients", "section": "Methods"},
        "intervention": {"value": None, "evidence": None, "section": None},
        "study_design": {"value": None, "evidence": None, "section": None},
        "outcomes": {"value": None, "evidence": None, "section": None},
    }
    confidence = _calculate_extraction_confidence(data)
    assert 0.0 < confidence < 1.0


def test_confidence_value_without_evidence():
    """Value without evidence should give partial credit."""
    data = {
        "population": {"value": "patients", "evidence": None, "section": None},
        "intervention": {"value": None, "evidence": None, "section": None},
        "study_design": {"value": None, "evidence": None, "section": None},
        "outcomes": {"value": None, "evidence": None, "section": None},
    }
    confidence = _calculate_extraction_confidence(data)
    # Should be very low (0.3/4 = 0.075)
    assert confidence < 0.1


# =============================================================================
# Test transform with mocked API
# =============================================================================

def test_transform_skips_excluded():
    """Excluded documents should be skipped."""
    with patch("ops.extract.llm_extract._call_openai") as mock_call:
        results = transform(
            [SAMPLE_SCREENED_EXCLUDE],
            api_key="test-key",
        )
        mock_call.assert_not_called()
        assert len(results) == 0


def test_transform_processes_included():
    """Included documents should be processed."""
    mock_response = Mock()

    with patch("ops.extract.llm_extract._call_openai", return_value=VALID_LLM_RESPONSE):
        results = transform(
            [SAMPLE_SCREENED_INCLUDE],
            api_key="test-key",
        )

    assert len(results) == 1
    result = results[0]
    assert result["topic"] == "heart failure telemedicine"
    assert result["pmid"] == "12345678"
    assert result["extracted"]["population"]["value"] == "500 adult patients with chronic heart failure"
    assert result["confidence"] == 1.0
    assert result["source"] == "pubmed"


def test_transform_handles_json_retry():
    """Should retry with repair prompt on initial JSON failure."""
    invalid_response = "Here is the JSON: {invalid"

    with patch("ops.extract.llm_extract._call_openai") as mock_call:
        # First call returns invalid, second returns valid
        mock_call.side_effect = [invalid_response, VALID_LLM_RESPONSE]

        results = transform(
            [SAMPLE_SCREENED_INCLUDE],
            api_key="test-key",
        )

    assert len(results) == 1
    # Confidence should be reduced due to retry (0.8 multiplier)
    assert results[0]["confidence"] == 0.8
    assert mock_call.call_count == 2


def test_transform_handles_complete_failure():
    """Complete failure should return error result, not crash."""
    with patch("ops.extract.llm_extract._call_openai", side_effect=Exception("API Error")):
        results = transform(
            [SAMPLE_SCREENED_INCLUDE],
            api_key="test-key",
        )

    assert len(results) == 1
    result = results[0]
    assert "error" in result
    assert result["confidence"] == 0.0
    assert result["extracted"] == _empty_extraction()


def test_transform_requires_api_key():
    """Should raise if no API key provided."""
    with patch.dict("os.environ", {}, clear=True):
        try:
            transform([SAMPLE_SCREENED_INCLUDE])
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "API key" in str(e)


# =============================================================================
# Test prompts are well-formed
# =============================================================================

def test_system_prompt_contains_rules():
    """System prompt should contain key extraction rules."""
    assert "JSON" in SYSTEM_PROMPT
    assert "null" in SYSTEM_PROMPT
    assert "evidence" in SYSTEM_PROMPT.lower()
    assert "hallucinate" in SYSTEM_PROMPT.lower()


def test_user_prompt_template_has_placeholders():
    """User prompt template should have title and abstract placeholders."""
    assert "{title}" in USER_PROMPT_TEMPLATE
    assert "{abstract}" in USER_PROMPT_TEMPLATE


if __name__ == "__main__":
    test_try_parse_json_valid()
    test_try_parse_json_with_markdown()
    test_try_parse_json_invalid()
    test_try_parse_json_wrong_structure()
    test_validate_extraction_structure_valid()
    test_validate_extraction_structure_missing_field()
    test_validate_extraction_structure_missing_subfield()
    test_confidence_full_extraction()
    test_confidence_partial_extraction()
    test_confidence_value_without_evidence()
    test_transform_skips_excluded()
    test_transform_processes_included()
    test_transform_handles_json_retry()
    test_transform_handles_complete_failure()
    test_transform_requires_api_key()
    test_system_prompt_contains_rules()
    test_user_prompt_template_has_placeholders()
    print("All tests passed!")

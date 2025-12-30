"""Tests for ops/report/render_markdown.py (all local, no I/O)."""

from ops.report.render_markdown import (
    transform,
    _group_by_topic,
    _get_field,
    _confidence_label,
)


# =============================================================================
# Sample data
# =============================================================================

SAMPLE_EXTRACTION_FULL = {
    "topic": "heart failure telemedicine",
    "pmid": "12345678",
    "extracted": {
        "population": {
            "value": "500 adult patients with chronic heart failure",
            "evidence": "500 adult patients with chronic heart failure were enrolled",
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
    },
    "confidence": 0.85,
    "source": "pubmed",
}

SAMPLE_EXTRACTION_PARTIAL = {
    "topic": "heart failure telemedicine",
    "pmid": "99999999",
    "extracted": {
        "population": {
            "value": "elderly patients",
            "evidence": "elderly patients over 65 years",
            "section": "Methods"
        },
        "intervention": {
            "value": None,
            "evidence": None,
            "section": None
        },
        "study_design": {
            "value": "cohort study",
            "evidence": None,
            "section": None
        },
        "outcomes": {
            "value": None,
            "evidence": None,
            "section": None
        }
    },
    "confidence": 0.45,
    "source": "pubmed",
}

SAMPLE_EXTRACTION_DIFFERENT_TOPIC = {
    "topic": "diabetes management",
    "pmid": "88888888",
    "extracted": {
        "population": {"value": "Type 2 diabetes patients", "evidence": "patients with type 2 diabetes", "section": "Methods"},
        "intervention": {"value": "insulin therapy", "evidence": "insulin therapy was administered", "section": "Methods"},
        "study_design": {"value": "RCT", "evidence": "randomized controlled trial", "section": "Methods"},
        "outcomes": {"value": "HbA1c reduction", "evidence": "significant HbA1c reduction", "section": "Results"},
    },
    "confidence": 0.92,
    "source": "pubmed",
}


# =============================================================================
# Test report generation
# =============================================================================

def test_transform_single_paper():
    """Single paper should produce valid Markdown."""
    report = transform([SAMPLE_EXTRACTION_FULL])

    # Header elements
    assert "# Research Literature Extraction Report" in report
    assert "Generated:" in report
    assert "1 paper(s)" in report

    # Topic section
    assert "## heart failure telemedicine" in report

    # Paper section
    assert "### PMID: [12345678]" in report
    assert "pubmed.ncbi.nlm.nih.gov/12345678" in report

    # Extracted fields
    assert "randomized controlled trial" in report
    assert "500 adult patients" in report
    assert "telemedicine monitoring" in report
    assert "30% reduction" in report

    # Evidence section
    assert "Supporting Evidence" in report
    assert "*(from Methods)*" in report


def test_transform_multiple_topics():
    """Papers should be grouped by topic."""
    extractions = [
        SAMPLE_EXTRACTION_FULL,
        SAMPLE_EXTRACTION_PARTIAL,
        SAMPLE_EXTRACTION_DIFFERENT_TOPIC,
    ]
    report = transform(extractions)

    # Both topics should appear
    assert "## heart failure telemedicine" in report
    assert "## diabetes management" in report

    # Counts should be correct
    assert "3 paper(s) extracted across 2 topic(s)" in report


def test_transform_handles_null_values():
    """Null values should display as 'Not reported'."""
    report = transform([SAMPLE_EXTRACTION_PARTIAL])

    # Null fields should show "Not reported"
    assert "Not reported" in report

    # Non-null fields should still show
    assert "elderly patients" in report
    assert "cohort study" in report


def test_transform_empty_list():
    """Empty input should produce minimal report."""
    report = transform([])

    assert "# Research Literature Extraction Report" in report
    assert "0 paper(s)" in report


def test_confidence_displayed_as_percentage():
    """Confidence should be shown as percentage."""
    report = transform([SAMPLE_EXTRACTION_FULL])

    # 0.85 -> 85%
    assert "85%" in report
    assert "High" in report


def test_confidence_labels():
    """Confidence labels should match thresholds."""
    report_high = transform([SAMPLE_EXTRACTION_FULL])  # 0.85
    report_low = transform([SAMPLE_EXTRACTION_PARTIAL])  # 0.45

    assert "High" in report_high
    assert "Low" in report_low


# =============================================================================
# Test helper functions
# =============================================================================

def test_group_by_topic():
    """Papers should be grouped correctly."""
    extractions = [
        SAMPLE_EXTRACTION_FULL,
        SAMPLE_EXTRACTION_PARTIAL,
        SAMPLE_EXTRACTION_DIFFERENT_TOPIC,
    ]
    grouped = _group_by_topic(extractions)

    assert len(grouped) == 2
    assert len(grouped["heart failure telemedicine"]) == 2
    assert len(grouped["diabetes management"]) == 1


def test_get_field_with_value():
    """Field with value should display correctly."""
    extracted = SAMPLE_EXTRACTION_FULL["extracted"]
    result = _get_field(extracted, "population")

    assert result["display"] == "500 adult patients with chronic heart failure"
    assert result["evidence"] is not None
    assert result["section"] == "Methods"


def test_get_field_with_null():
    """Null field should display 'Not reported'."""
    extracted = SAMPLE_EXTRACTION_PARTIAL["extracted"]
    result = _get_field(extracted, "intervention")

    assert result["display"] == "Not reported"
    assert result["evidence"] is None


def test_get_field_missing():
    """Missing field should display 'Not reported'."""
    result = _get_field({}, "nonexistent")
    assert result["display"] == "Not reported"


def test_confidence_label_thresholds():
    """Confidence labels should match expected thresholds."""
    assert _confidence_label(0.95) == "High"
    assert _confidence_label(0.80) == "High"
    assert _confidence_label(0.79) == "Medium"
    assert _confidence_label(0.50) == "Medium"
    assert _confidence_label(0.49) == "Low"
    assert _confidence_label(0.0) == "Low"


def test_footer_contains_disclaimer():
    """Report should include disclaimer for stakeholders."""
    report = transform([SAMPLE_EXTRACTION_FULL])
    assert "verify findings" in report.lower()
    assert "original publications" in report.lower()


if __name__ == "__main__":
    test_transform_single_paper()
    test_transform_multiple_topics()
    test_transform_handles_null_values()
    test_transform_empty_list()
    test_confidence_displayed_as_percentage()
    test_confidence_labels()
    test_group_by_topic()
    test_get_field_with_value()
    test_get_field_with_null()
    test_get_field_missing()
    test_confidence_label_thresholds()
    test_footer_contains_disclaimer()
    print("All tests passed!")

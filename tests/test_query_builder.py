"""Tests for ops/pubmed/query_builder.py (all local, no network calls).

These tests verify the enhanced query builder logic including:
- Legacy and enhanced configuration formats
- Date range filtering (explicit and relative)
- Multi-field search support
- Exclude terms bug fix (content vs publication type)
- Configuration validation
"""

import pytest
from datetime import datetime
from ops.pubmed.query_builder import (
    transform,
    validate_config,
    preview_query,
    _build_term_query,
    _build_date_filter,
    _build_exclude_query,
    _build_search_terms_query,
    FIELD_TAGS,
    RELATIVE_DATE_OPTIONS,
)


# =============================================================================
# Test Configuration Validation
# =============================================================================

class TestConfigValidation:
    """Test cases for configuration validation."""

    def test_valid_config(self):
        """Valid configuration should return no errors."""
        config = {
            "topics": [
                {
                    "name": "telemedicine heart failure",
                    "include": ["telemedicine", "heart failure"],
                }
            ]
        }
        errors = validate_config(config)
        assert errors == []

    def test_missing_topics(self):
        """Missing topics should return error."""
        config = {}
        errors = validate_config(config)
        assert any("No topics" in e for e in errors)

    def test_empty_topics(self):
        """Empty topics list should return error."""
        config = {"topics": []}
        errors = validate_config(config)
        assert any("No topics" in e for e in errors)

    def test_missing_topic_name(self):
        """Topic without name should return error."""
        config = {"topics": [{"include": ["term"]}]}
        errors = validate_config(config)
        assert any("missing 'name'" in e for e in errors)

    def test_invalid_date_range(self):
        """from > to date range should return error."""
        config = {
            "topics": [
                {
                    "name": "test",
                    "filters": {"date_range": {"from": 2024, "to": 2020}},
                }
            ]
        }
        errors = validate_config(config)
        assert any("Invalid date range" in e for e in errors)

    def test_invalid_relative_date(self):
        """Unknown relative date option should return error."""
        config = {
            "topics": [
                {
                    "name": "test",
                    "filters": {"date_range": {"relative": "last_10_years"}},
                }
            ]
        }
        errors = validate_config(config)
        assert any("Unknown relative date" in e for e in errors)

    def test_invalid_year_value(self):
        """Year outside valid range should return error."""
        config = {
            "topics": [
                {
                    "name": "test",
                    "filters": {"date_range": {"from": 1800}},
                }
            ]
        }
        errors = validate_config(config)
        assert any("Invalid 'from' year" in e for e in errors)


# =============================================================================
# Test Date Filter Building
# =============================================================================

class TestDateFiltering:
    """Test cases for date filter construction."""

    def test_explicit_date_range(self):
        """Explicit from/to years should generate correct filter."""
        date_config = {"from": 2020, "to": 2024}
        result = _build_date_filter(date_config)

        assert '"2020"[Date - Publication]' in result
        assert '"2024"[Date - Publication]' in result

    def test_relative_date_last_5_years(self):
        """last_5_years relative date should work."""
        date_config = {"relative": "last_5_years"}
        result = _build_date_filter(date_config)

        current_year = datetime.now().year
        assert f'"{current_year}"[Date - Publication]' in result

    def test_empty_date_config(self):
        """Empty date config should return None."""
        result = _build_date_filter({})
        assert result is None

    def test_invalid_relative_date_raises(self):
        """Invalid relative date should raise ValueError."""
        with pytest.raises(ValueError, match="Unknown relative date"):
            _build_date_filter({"relative": "invalid_option"})

    @pytest.mark.parametrize("option", list(RELATIVE_DATE_OPTIONS.keys()))
    def test_all_relative_date_options(self, option):
        """All supported relative date options should work."""
        date_config = {"relative": option}
        result = _build_date_filter(date_config)

        assert "[Date - Publication]" in result


# =============================================================================
# Test Term Query Building
# =============================================================================

class TestTermQueryBuilding:
    """Test cases for term query construction."""

    def test_single_word_term(self):
        """Single word should be quoted with field tag."""
        result = _build_term_query("telemedicine", "title_abstract")
        assert result == '"telemedicine"[Title/Abstract]'

    def test_multi_word_phrase(self):
        """Multi-word phrase should be quoted."""
        result = _build_term_query("heart failure", "title_abstract")
        assert result == '"heart failure"[Title/Abstract]'

    def test_already_quoted_term(self):
        """Already quoted term should not be double-quoted."""
        result = _build_term_query('"exact phrase"', "title_abstract")
        assert result == '"exact phrase"[Title/Abstract]'

    @pytest.mark.parametrize("field,expected_tag", [
        ("title_abstract", "[Title/Abstract]"),
        ("title", "[Title]"),
        ("mesh", "[MeSH Terms]"),
        ("publication_type", "[Publication Type]"),
    ])
    def test_field_tags(self, field, expected_tag):
        """Different field types should use correct tags."""
        result = _build_term_query("test", field)
        assert expected_tag in result

    def test_unknown_field_defaults_to_title_abstract(self):
        """Unknown field should default to Title/Abstract."""
        result = _build_term_query("test", "unknown_field")
        assert "[Title/Abstract]" in result


# =============================================================================
# Test Exclude Query Building (Bug Fix)
# =============================================================================

class TestExcludeQueryBuilding:
    """Test cases for exclusion query construction."""

    def test_structured_exclude_separates_content_and_pubtype(self):
        """Structured exclude should use correct field tags for each type."""
        exclude_terms = {
            "content": ["pediatric", "animal"],
            "publication_type": ["Editorial", "Letter"],
        }
        result = _build_exclude_query(exclude_terms)

        # Content terms should use Title/Abstract
        assert '"pediatric"[Title/Abstract]' in result
        assert '"animal"[Title/Abstract]' in result

        # Publication types should use Publication Type field
        assert '"Editorial"[Publication Type]' in result
        assert '"Letter"[Publication Type]' in result

    def test_legacy_list_format_auto_detects(self):
        """Legacy list format should auto-detect publication types."""
        exclude_terms = ["pediatric", "editorial", "animal", "letter"]
        result = _build_exclude_query(exclude_terms)

        # Content terms should use Title/Abstract
        assert '"pediatric"[Title/Abstract]' in result
        assert '"animal"[Title/Abstract]' in result

        # Known publication types should use Publication Type field
        assert '"editorial"[Publication Type]' in result
        assert '"letter"[Publication Type]' in result

    def test_empty_exclude_returns_none(self):
        """Empty exclusions should return None."""
        assert _build_exclude_query({}) is None
        assert _build_exclude_query([]) is None

    def test_only_content_exclusions(self):
        """Only content exclusions should work."""
        exclude_terms = {"content": ["pediatric"]}
        result = _build_exclude_query(exclude_terms)

        assert "NOT" in result
        assert '"pediatric"[Title/Abstract]' in result

    def test_only_pubtype_exclusions(self):
        """Only publication type exclusions should work."""
        exclude_terms = {"publication_type": ["Editorial"]}
        result = _build_exclude_query(exclude_terms)

        assert "NOT" in result
        assert '"Editorial"[Publication Type]' in result


# =============================================================================
# Test Search Terms Query Building
# =============================================================================

class TestSearchTermsQueryBuilding:
    """Test cases for structured search terms."""

    def test_primary_terms(self):
        """Primary terms should use Title/Abstract."""
        search_terms = {"primary": ["telemedicine", "telehealth"]}
        result = _build_search_terms_query(search_terms)

        assert len(result) == 1
        assert "[Title/Abstract]" in result[0]
        assert "OR" in result[0]

    def test_mesh_terms(self):
        """MeSH terms should use MeSH Terms field."""
        search_terms = {"mesh": ["Heart Failure", "Telemedicine"]}
        result = _build_search_terms_query(search_terms)

        assert len(result) == 1
        assert "[MeSH Terms]" in result[0]

    def test_title_only_terms(self):
        """Title-only terms should use Title field."""
        search_terms = {"title_only": ["telemedicine"]}
        result = _build_search_terms_query(search_terms)

        assert len(result) == 1
        assert "[Title]" in result[0]

    def test_multiple_field_types(self):
        """Multiple field types should create multiple query parts."""
        search_terms = {
            "primary": ["telemedicine"],
            "mesh": ["Heart Failure"],
            "title_only": ["RCT"],
        }
        result = _build_search_terms_query(search_terms)

        assert len(result) == 3


# =============================================================================
# Test Full Transform
# =============================================================================

class TestTransform:
    """Test cases for the main transform function."""

    def test_legacy_format(self):
        """Legacy format configuration should still work."""
        config = {
            "topics": [
                {
                    "name": "telemedicine heart failure",
                    "include": ["telemedicine", "heart failure"],
                    "exclude": ["editorial", "pediatric"],
                }
            ],
            "filters": {
                "year_from": 2020,
                "language": "english",
                "humans_only": True,
            },
        }

        queries = transform(config)

        assert len(queries) == 1
        assert queries[0]["topic"] == "telemedicine heart failure"
        assert "telemedicine" in queries[0]["query"].lower()
        assert "english[Language]" in queries[0]["query"]
        assert "humans[MeSH Terms]" in queries[0]["query"]

    def test_enhanced_format(self):
        """Enhanced format with search_terms should work."""
        config = {
            "topics": [
                {
                    "name": "test topic",
                    "search_terms": {
                        "primary": ["telemedicine"],
                        "mesh": ["Heart Failure"],
                    },
                    "exclude_terms": {
                        "content": ["pediatric"],
                        "publication_type": ["Editorial"],
                    },
                    "filters": {
                        "date_range": {"from": 2020, "to": 2024},
                        "languages": ["english"],
                    },
                }
            ],
        }

        queries = transform(config)

        assert len(queries) == 1
        assert "[Title/Abstract]" in queries[0]["query"]
        assert "[MeSH Terms]" in queries[0]["query"]
        assert "NOT" in queries[0]["query"]

    def test_relative_date_in_transform(self):
        """Relative dates should work in full transform."""
        config = {
            "topics": [
                {
                    "name": "test",
                    "search_terms": {"primary": ["test"]},
                    "filters": {"date_range": {"relative": "last_3_years"}},
                }
            ],
        }

        queries = transform(config)

        assert "[Date - Publication]" in queries[0]["query"]

    def test_invalid_config_raises(self):
        """Invalid configuration should raise ValueError."""
        config = {"topics": []}

        with pytest.raises(ValueError, match="validation failed"):
            transform(config)

    def test_global_filters_applied(self):
        """Global filters should be applied to all topics."""
        config = {
            "topics": [
                {"name": "topic1", "include": ["term1"]},
                {"name": "topic2", "include": ["term2"]},
            ],
            "filters": {
                "languages": ["english"],
                "humans_only": True,
            },
        }

        queries = transform(config)

        for q in queries:
            assert "english[Language]" in q["query"]
            assert "humans[MeSH Terms]" in q["query"]

    def test_topic_filters_override_global(self):
        """Topic-level filters should override global filters."""
        config = {
            "topics": [
                {
                    "name": "topic1",
                    "include": ["term1"],
                    "filters": {"languages": ["french"]},
                },
            ],
            "filters": {"languages": ["english"]},
        }

        queries = transform(config)

        assert "french[Language]" in queries[0]["query"]
        assert "english[Language]" not in queries[0]["query"]

    def test_max_results_from_config(self):
        """max_results should be taken from config."""
        config = {
            "topics": [{"name": "test", "include": ["term"], "max_results": 200}],
            "max_results_per_topic": 100,
        }

        queries = transform(config)

        assert queries[0]["max_results"] == 200  # Topic-level overrides global


# =============================================================================
# Test Preview Query
# =============================================================================

class TestPreviewQuery:
    """Test cases for query preview function."""

    def test_preview_with_valid_config(self):
        """Preview should generate readable output."""
        config = {
            "topics": [
                {
                    "name": "telemedicine",
                    "include": ["telemedicine"],
                }
            ],
        }

        preview = preview_query(config)

        assert "QUERY PREVIEW" in preview
        assert "telemedicine" in preview
        assert "Topic:" in preview

    def test_preview_with_invalid_config(self):
        """Preview should show validation errors."""
        config = {"topics": []}

        preview = preview_query(config)

        assert "Validation Error" in preview


# =============================================================================
# Integration Test with Real Query
# =============================================================================

class TestRealQueryGeneration:
    """Test generating real PubMed-compatible queries."""

    def test_complete_query_format(self):
        """Generated query should be valid PubMed format."""
        config = {
            "topics": [
                {
                    "name": "telemedicine for heart failure",
                    "search_terms": {
                        "primary": ["telemedicine", "telehealth", "remote monitoring"],
                        "mesh": ["Telemedicine", "Heart Failure"],
                    },
                    "exclude_terms": {
                        "content": ["pediatric", "neonatal"],
                        "publication_type": ["Editorial", "Letter"],
                    },
                    "filters": {
                        "date_range": {"from": 2020, "to": 2024},
                        "languages": ["english"],
                        "humans_only": True,
                    },
                    "max_results": 100,
                }
            ],
        }

        queries = transform(config)
        query = queries[0]["query"]

        # Should have proper PubMed structure
        assert "AND" in query
        assert "NOT" in query
        assert "[Title/Abstract]" in query
        assert "[MeSH Terms]" in query
        assert "[Publication Type]" in query
        assert "[Date - Publication]" in query
        assert "[Language]" in query

        # Should not have obvious syntax errors
        assert query.count("(") == query.count(")")  # Balanced parentheses

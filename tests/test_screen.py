"""Tests for ops/extract/screen.py (all local, no network calls).

These tests verify the rule-based screening logic without any external dependencies.
All tests can run offline and do not require API keys.
"""

import pytest
from ops.extract.screen import (
    transform,
    _compile_patterns,
    _calculate_confidence,
    conservative_prefilter,
    prefilter_summary,
)


# =============================================================================
# Test screening decisions
# =============================================================================

class TestScreeningDecisions:
    """Test cases for document screening decisions."""

    def test_include_with_matching_terms(self, make_doc):
        """Document with inclusion terms should be included."""
        docs = [
            make_doc(
                "111",
                "A Randomized Clinical Trial of Telemedicine",
                "This prospective cohort study evaluated patient outcomes in a randomized trial.",
            )
        ]

        results = transform(docs)

        assert len(results) == 1
        assert results[0]["include"] is True
        assert len(results[0]["include_reasons"]) > 0
        assert "randomized" in results[0]["include_reasons"][0].lower()
        assert results[0]["exclude_reasons"] == []

    def test_exclude_with_exclusion_terms(self, make_doc):
        """Document with exclusion terms should be excluded (even with inclusion matches)."""
        docs = [
            make_doc(
                "222",
                "Editorial: Commentary on Clinical Trials",
                "This editorial discusses patient outcomes in randomized trials.",
            )
        ]

        results = transform(docs)

        assert len(results) == 1
        assert results[0]["include"] is False
        assert any("editorial" in r.lower() for r in results[0]["exclude_reasons"])
        # Should still note the inclusion matches for transparency
        assert len(results[0]["include_reasons"]) > 0

    def test_exclude_missing_abstract(self, make_doc):
        """Document without abstract should be excluded by default."""
        docs = [make_doc("333", "Some Title", "")]

        results = transform(docs)

        assert results[0]["include"] is False
        assert "Missing abstract" in results[0]["exclude_reasons"]

    def test_exclude_short_abstract(self, make_doc):
        """Document with very short abstract should be excluded."""
        docs = [make_doc("444", "Title", "Too short")]

        results = transform(docs)

        assert results[0]["include"] is False
        assert any("too short" in r.lower() for r in results[0]["exclude_reasons"])

    def test_exclude_no_inclusion_matches(self, make_doc):
        """Document with no inclusion term matches should be excluded."""
        docs = [
            make_doc(
                "555",
                "Generic Title About Something",
                "This is a long enough abstract that discusses various topics but none of the specific inclusion keywords are present here so it should not match any of our screening criteria for research papers.",
            )
        ]

        results = transform(docs)

        assert results[0]["include"] is False
        assert "No inclusion criteria matched" in results[0]["exclude_reasons"]

    def test_custom_inclusion_exclusion_terms(self, make_doc):
        """Test with custom inclusion/exclusion terms."""
        docs = [
            make_doc(
                "666",
                "Heart Failure Treatment Study",
                "We studied telemedicine interventions for chronic heart failure patients.",
            )
        ]

        results = transform(
            docs,
            inclusion_terms=["heart failure", "telemedicine"],
            exclusion_terms=["pediatric"],
        )

        assert results[0]["include"] is True
        assert any("heart failure" in r.lower() for r in results[0]["include_reasons"])

    def test_exclusion_overrides_inclusion(self, make_doc):
        """Exclusion should override inclusion even with many inclusion matches."""
        docs = [
            make_doc(
                "777",
                "Retracted: Randomized Clinical Trial Results",
                "This prospective cohort study with patient outcomes has been retracted.",
            )
        ]

        results = transform(docs)

        assert results[0]["include"] is False
        assert any("retracted" in r.lower() for r in results[0]["exclude_reasons"])

    def test_allow_missing_abstract(self, make_doc):
        """Test that require_abstract=False allows documents without abstracts."""
        docs = [
            make_doc(
                "888",
                "Randomized Trial of Something",  # Has inclusion term in title
                "",
            )
        ]

        results = transform(docs, require_abstract=False)

        # Should check title for inclusion terms
        assert results[0]["include"] is True

    def test_confidence_increases_with_more_matches(self, make_doc):
        """Confidence should be higher when more inclusion terms match."""
        doc_few_matches = make_doc(
            "901",
            "A Study",
            "This study examined patients and their outcomes over a long period of time in great detail.",
        )
        doc_many_matches = make_doc(
            "902",
            "Randomized Clinical Trial",
            "This prospective cohort study evaluated patient outcomes in a randomized clinical trial with systematic review.",
        )

        results = transform([doc_few_matches, doc_many_matches])

        # Both should be included but with different confidence
        assert results[0]["include"] is True
        assert results[1]["include"] is True
        assert results[1]["confidence"] > results[0]["confidence"]

    def test_preserves_original_document(self, make_doc):
        """The original document should be preserved in the result."""
        original = make_doc("999", "Randomized Trial", "Patient outcomes study.")

        results = transform([original])

        assert results[0]["document"] == original
        assert results[0]["document"]["journal"] == "Test Journal"
        assert results[0]["document"]["year"] == 2022


# =============================================================================
# Test helper functions
# =============================================================================

class TestHelperFunctions:
    """Test cases for internal helper functions."""

    def test_compile_patterns_word_boundaries(self):
        """Patterns should use word boundaries to prevent partial matches."""
        patterns = _compile_patterns(["rat"])

        # Should match "rat" as a word
        _, pattern = patterns[0]
        assert pattern.search("the rat model") is not None

        # Should NOT match "rat" inside other words
        assert pattern.search("strategy") is None
        assert pattern.search("rating") is None

    def test_calculate_confidence_inclusion(self):
        """More inclusion hits should result in higher confidence."""
        low_conf = _calculate_confidence(1, 0, 10)
        high_conf = _calculate_confidence(5, 0, 10)
        assert low_conf < high_conf

    def test_calculate_confidence_exclusion(self):
        """Exclusion hits should give high confidence."""
        conf = _calculate_confidence(0, 1, 10)
        assert conf >= 0.7

    def test_calculate_confidence_multiple_exclusions(self):
        """Multiple exclusion hits should increase confidence."""
        single_exclusion = _calculate_confidence(0, 1, 10)
        multiple_exclusions = _calculate_confidence(0, 3, 10)
        assert multiple_exclusions > single_exclusion


# =============================================================================
# Test with fixtures from conftest.py
# =============================================================================

class TestWithFixtures:
    """Tests using shared fixtures from conftest.py."""

    def test_sample_document_included(self, sample_pubmed_document):
        """Sample PubMed document from fixture should be included."""
        results = transform([sample_pubmed_document])

        assert len(results) == 1
        assert results[0]["include"] is True
        # Should match several inclusion terms (randomized, clinical trial, patients)
        assert len(results[0]["include_reasons"]) >= 2

    def test_excluded_document_fixture(self, sample_document_excluded):
        """Editorial document from fixture should be excluded."""
        results = transform([sample_document_excluded])

        assert len(results) == 1
        assert results[0]["include"] is False
        assert any("editorial" in r.lower() for r in results[0]["exclude_reasons"])

    def test_no_abstract_fixture(self, sample_document_no_abstract):
        """Document without abstract from fixture should be excluded."""
        results = transform([sample_document_no_abstract])

        assert len(results) == 1
        assert results[0]["include"] is False
        assert "Missing abstract" in results[0]["exclude_reasons"]


# =============================================================================
# Parametrized tests
# =============================================================================

class TestParametrized:
    """Parametrized test cases for comprehensive coverage."""

    @pytest.mark.parametrize(
        "exclusion_term",
        [
            "editorial",
            "letter to the editor",
            "commentary",
            "retracted",
            "mouse model",
            "study protocol",
        ],
    )
    def test_default_exclusion_terms(self, make_doc, exclusion_term):
        """Default exclusion terms should trigger exclusion."""
        docs = [
            make_doc(
                "test",
                f"Test Article: {exclusion_term}",
                f"This randomized trial discusses {exclusion_term} methods.",
            )
        ]

        results = transform(docs)

        assert results[0]["include"] is False
        assert any(
            exclusion_term in r.lower() for r in results[0]["exclude_reasons"]
        )

    @pytest.mark.parametrize(
        "inclusion_term",
        [
            "randomized",
            "clinical trial",
            "cohort study",
            "systematic review",
            "meta-analysis",
            "prospective",
            "retrospective",
            "patients",
            "outcomes",
        ],
    )
    def test_default_inclusion_terms(self, make_doc, inclusion_term):
        """Default inclusion terms should trigger inclusion."""
        docs = [
            make_doc(
                "test",
                f"Test Study of {inclusion_term}",
                f"This study examines {inclusion_term} in detail with sufficient content to pass the minimum length requirement.",
            )
        ]

        results = transform(docs)

        assert results[0]["include"] is True
        assert any(inclusion_term in r.lower() for r in results[0]["include_reasons"])


# =============================================================================
# Test Conservative Pre-filter (Option 4)
# =============================================================================

class TestConservativePrefilter:
    """Test cases for conservative pre-filter functionality."""

    def test_prefilter_passes_normal_document(self, sample_pubmed_document):
        """Normal research document should pass prefilter."""
        docs_for_llm, excluded = conservative_prefilter([sample_pubmed_document])

        assert len(docs_for_llm) == 1
        assert len(excluded) == 0
        assert docs_for_llm[0]["action"] == "llm"
        assert docs_for_llm[0]["prefilter_stage"] == "passed"

    def test_prefilter_excludes_retracted_by_text(self, make_doc):
        """Retracted document should be excluded by text pattern."""
        doc = make_doc(
            "111",
            "Retracted: Telemedicine Study Results",
            "This article has been retracted due to data issues.",
        )

        docs_for_llm, excluded = conservative_prefilter([doc])

        assert len(docs_for_llm) == 0
        assert len(excluded) == 1
        assert excluded[0]["action"] == "exclude"
        assert "retracted" in excluded[0]["reason"].lower()
        assert excluded[0]["prefilter_stage"] == "text"

    def test_prefilter_excludes_retracted_by_mesh(self, sample_retracted_document):
        """Retracted document should be excluded by MeSH term."""
        docs_for_llm, excluded = conservative_prefilter([sample_retracted_document])

        assert len(docs_for_llm) == 0
        assert len(excluded) == 1
        assert excluded[0]["action"] == "exclude"
        assert "mesh" in excluded[0]["prefilter_stage"].lower()
        assert excluded[0]["confidence"] == 0.99

    def test_prefilter_excludes_erratum(self, make_doc):
        """Erratum should be excluded by prefilter."""
        doc = make_doc(
            "222",
            "Published Erratum: Correction to Telemedicine Study",
            "This erratum corrects errors in the previously published article.",
        )

        docs_for_llm, excluded = conservative_prefilter([doc])

        assert len(docs_for_llm) == 0
        assert len(excluded) == 1
        assert "erratum" in excluded[0]["reason"].lower()

    def test_prefilter_excludes_letter_to_editor(self, make_doc):
        """Letter to the editor should be excluded by prefilter."""
        doc = make_doc(
            "333",
            "Letter to the Editor: Comment on Telemedicine Study",
            "We write to comment on the recently published telemedicine study results.",
        )

        docs_for_llm, excluded = conservative_prefilter([doc])

        assert len(docs_for_llm) == 0
        assert len(excluded) == 1
        assert "letter to the editor" in excluded[0]["reason"].lower()

    def test_prefilter_does_not_exclude_ambiguous_content(self, make_doc):
        """Ambiguous content terms should NOT trigger prefilter exclusion."""
        # "animal" and "pediatric" should NOT auto-exclude - let LLM decide
        doc = make_doc(
            "444",
            "Comparison Study: Animal and Human Models",
            "This study compares telemedicine outcomes in a mixed population including some pediatric cases.",
        )

        docs_for_llm, excluded = conservative_prefilter([doc])

        assert len(docs_for_llm) == 1
        assert len(excluded) == 0
        assert docs_for_llm[0]["action"] == "llm"

    def test_prefilter_excludes_by_mesh_comment(self, sample_editorial_document):
        """Document with Comment MeSH term should be excluded."""
        docs_for_llm, excluded = conservative_prefilter([sample_editorial_document])

        assert len(docs_for_llm) == 0
        assert len(excluded) == 1
        assert excluded[0]["prefilter_stage"] == "mesh"

    def test_prefilter_custom_exclusions(self, make_doc):
        """Custom text exclusions should work."""
        doc = make_doc(
            "555",
            "Custom Exclusion Test",
            "This document contains a custom phrase that should be excluded.",
        )

        docs_for_llm, excluded = conservative_prefilter(
            [doc],
            text_exclusions=["custom phrase"],
        )

        assert len(docs_for_llm) == 0
        assert len(excluded) == 1
        assert "custom phrase" in excluded[0]["reason"].lower()

    def test_prefilter_title_match_higher_confidence(self, make_doc):
        """Text match in title should have higher confidence than abstract."""
        doc_title = make_doc("t1", "Retracted Study", "Normal abstract content here.")
        doc_abstract = make_doc("t2", "Normal Title", "This study was retracted later.")

        _, excluded_title = conservative_prefilter([doc_title])
        _, excluded_abstract = conservative_prefilter([doc_abstract])

        assert excluded_title[0]["confidence"] > excluded_abstract[0]["confidence"]

    def test_prefilter_preserves_document(self, sample_pubmed_document):
        """Original document should be preserved in prefilter output."""
        docs_for_llm, _ = conservative_prefilter([sample_pubmed_document])

        assert docs_for_llm[0]["document"] == sample_pubmed_document
        assert docs_for_llm[0]["document"]["mesh_terms"] == sample_pubmed_document["mesh_terms"]


class TestPrefilterSummary:
    """Test cases for prefilter summary generation."""

    def test_summary_with_exclusions(self, make_doc, sample_pubmed_document):
        """Summary should correctly count exclusions."""
        retracted_doc = make_doc(
            "ret",
            "Retracted: Some Study",
            "This was retracted.",
        )

        docs_for_llm, excluded = conservative_prefilter([sample_pubmed_document, retracted_doc])
        summary = prefilter_summary(docs_for_llm, excluded)

        assert summary["total_documents"] == 2
        assert summary["passed_to_llm"] == 1
        assert summary["auto_excluded"] == 1
        assert summary["exclusion_rate"] == 50.0

    def test_summary_all_passed(self, sample_pubmed_document):
        """Summary should handle case where all documents pass."""
        docs_for_llm, excluded = conservative_prefilter([sample_pubmed_document])
        summary = prefilter_summary(docs_for_llm, excluded)

        assert summary["total_documents"] == 1
        assert summary["passed_to_llm"] == 1
        assert summary["auto_excluded"] == 0
        assert summary["exclusion_rate"] == 0.0

    def test_summary_empty_input(self):
        """Summary should handle empty input."""
        summary = prefilter_summary([], [])

        assert summary["total_documents"] == 0
        assert summary["passed_to_llm"] == 0
        assert summary["auto_excluded"] == 0

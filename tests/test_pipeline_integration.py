"""Integration tests for the literature review pipeline.

These tests verify the end-to-end pipeline functionality with mocked
external dependencies (PubMed API, OpenAI API).
"""

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ops.common.checkpoint import PipelineCheckpoint, get_config_hash
from ops.common.config import (
    ExtractionConfig,
    OutputConfig,
    PipelineConfig,
    ScreeningConfig,
    SearchConfig,
    TopicConfig,
)
from ops.common.dedup import deduplicate_by_pmid
from ops.report.prisma import PRISMAStats, generate_prisma_diagram


# =============================================================================
# Fixtures
# =============================================================================


@pytest.fixture
def sample_config():
    """Create a sample pipeline configuration."""
    return PipelineConfig(
        topics=[
            TopicConfig(
                name="telemedicine heart failure",
                include_terms=["telemedicine", "heart failure"],
                exclude_terms=["pediatric"],
                max_results=10,
                start_year=2023,
                end_year=2024,
            ),
            TopicConfig(
                name="remote monitoring diabetes",
                include_terms=["remote monitoring", "diabetes"],
                exclude_terms=["pediatric"],
                max_results=10,
                start_year=2023,
                end_year=2024,
            ),
        ],
        search=SearchConfig(
            sources=["pubmed"],
            languages=["english"],
            humans_only=True,
        ),
        screening=ScreeningConfig(
            use_llm=True,
            require_abstract=True,
            min_abstract_length=50,
            confidence_threshold=0.6,
            inclusion_terms=[
                "Study involves human participants",
                "Study reports clinical outcomes",
            ],
            exclusion_terms=[
                "Pediatric population only",
            ],
        ),
        extraction=ExtractionConfig(
            model="gpt-4o-mini",
            temperature=0.0,
            fields=["population", "intervention", "study_design", "outcomes"],
        ),
        output=OutputConfig(
            formats=["markdown"],
            output_dir="./output",
        ),
    )


@pytest.fixture
def sample_documents():
    """Create sample documents for testing."""
    return [
        {
            "pmid": "12345678",
            "topic": "telemedicine heart failure",
            "title": "Telemedicine for Heart Failure Management",
            "abstract": "This randomized controlled trial evaluated telemedicine "
                       "interventions for patients with chronic heart failure. "
                       "We enrolled 200 adult patients and measured clinical outcomes "
                       "over 12 months. Results showed significant improvement.",
            "journal": "Journal of Cardiology",
            "year": 2023,
            "mesh_terms": [
                {"descriptor": "Heart Failure", "major_topic": True},
                {"descriptor": "Telemedicine", "major_topic": True},
            ],
        },
        {
            "pmid": "12345679",
            "topic": "telemedicine heart failure",
            "title": "Remote Monitoring in Cardiac Care",
            "abstract": "A prospective cohort study examining remote patient monitoring "
                       "for heart failure patients. We followed 150 participants "
                       "and assessed hospitalization rates.",
            "journal": "Heart",
            "year": 2024,
            "mesh_terms": [
                {"descriptor": "Heart Failure", "major_topic": True},
            ],
        },
        # Duplicate PMID from different topic
        {
            "pmid": "12345678",
            "topic": "remote monitoring diabetes",
            "title": "Telemedicine for Heart Failure Management",
            "abstract": "This randomized controlled trial evaluated telemedicine "
                       "interventions for patients with chronic heart failure.",
            "journal": "Journal of Cardiology",
            "year": 2023,
            "mesh_terms": [],
        },
        {
            "pmid": "98765432",
            "topic": "remote monitoring diabetes",
            "title": "Continuous Glucose Monitoring in Type 2 Diabetes",
            "abstract": "A systematic review of remote glucose monitoring technologies "
                       "in patients with type 2 diabetes. We analyzed 50 studies "
                       "and found improved glycemic control.",
            "journal": "Diabetes Care",
            "year": 2023,
            "mesh_terms": [
                {"descriptor": "Diabetes Mellitus, Type 2", "major_topic": True},
            ],
        },
    ]


@pytest.fixture
def temp_output_dir():
    """Create a temporary output directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield tmpdir


# =============================================================================
# Deduplication Tests
# =============================================================================


class TestDeduplication:
    """Tests for PMID deduplication."""

    def test_dedup_removes_duplicates(self, sample_documents):
        """Test that deduplication removes duplicate PMIDs."""
        deduped, stats = deduplicate_by_pmid(sample_documents)

        assert len(deduped) == 3  # 4 docs -> 3 unique PMIDs
        assert stats["duplicates_removed"] == 1
        assert stats["unique_pmids"] == 3

    def test_dedup_tracks_topics(self, sample_documents):
        """Test that deduplication tracks all topics for each PMID."""
        deduped, _ = deduplicate_by_pmid(sample_documents)

        # Find the document that was duplicated
        dup_doc = next(d for d in deduped if d["pmid"] == "12345678")

        # Should have both topics
        assert len(dup_doc["topics"]) == 2
        assert "telemedicine heart failure" in dup_doc["topics"]
        assert "remote monitoring diabetes" in dup_doc["topics"]

    def test_dedup_empty_list(self):
        """Test deduplication with empty list."""
        deduped, stats = deduplicate_by_pmid([])

        assert len(deduped) == 0
        assert stats["duplicates_removed"] == 0


# =============================================================================
# Checkpointing Tests
# =============================================================================


class TestCheckpointing:
    """Tests for pipeline checkpointing."""

    def test_checkpoint_save_and_load(self, temp_output_dir):
        """Test saving and loading checkpoint data."""
        checkpoint = PipelineCheckpoint(
            output_dir=temp_output_dir,
            run_id="test_run_001",
        )

        # Save test data
        test_data = {"queries": [{"topic": "test", "query": "test query"}]}
        checkpoint.save_stage("queries", test_data)

        # Load and verify
        loaded = checkpoint.load_stage("queries")
        assert loaded == test_data
        assert checkpoint.is_stage_complete("queries")

    def test_checkpoint_resume_point(self, temp_output_dir):
        """Test getting resume point from checkpoint."""
        checkpoint = PipelineCheckpoint(
            output_dir=temp_output_dir,
            run_id="test_run_002",
        )

        # Save multiple stages
        checkpoint.save_stage("queries", {"queries": []})
        checkpoint.save_stage("search", {"search_results": []})

        # Get resume point
        last_stage, data = checkpoint.get_resume_point()
        assert last_stage == "search"

        # Get next stage
        next_stage = checkpoint.get_next_stage()
        assert next_stage == "fetch"

    def test_checkpoint_clear(self, temp_output_dir):
        """Test clearing checkpoints."""
        checkpoint = PipelineCheckpoint(
            output_dir=temp_output_dir,
            run_id="test_run_003",
        )

        checkpoint.save_stage("queries", {"queries": []})
        assert checkpoint.is_stage_complete("queries")

        checkpoint.clear()
        assert not checkpoint.is_stage_complete("queries")

    def test_config_hash(self, sample_config):
        """Test config hash generation."""
        hash1 = get_config_hash(sample_config)
        hash2 = get_config_hash(sample_config)

        # Same config should produce same hash
        assert hash1 == hash2
        assert len(hash1) == 12


# =============================================================================
# PRISMA Diagram Tests
# =============================================================================


class TestPRISMADiagram:
    """Tests for PRISMA diagram generation."""

    def test_prisma_stats_from_pipeline(self):
        """Test creating PRISMA stats from pipeline stats."""
        pipeline_stats = {
            "searched": 1000,
            "fetched": 950,
            "duplicates_removed": 50,
            "unique_papers": 900,
            "prefilter_excluded": 100,
            "llm_screened": 800,
            "included": 200,
        }

        prisma = PRISMAStats.from_pipeline_stats(pipeline_stats)

        assert prisma.records_identified == 1000
        assert prisma.records_after_dedup == 900
        assert prisma.records_excluded_prefilter == 100
        assert prisma.records_for_llm_screen == 800
        assert prisma.records_included == 200

    def test_prisma_text_diagram(self):
        """Test generating text PRISMA diagram."""
        stats = PRISMAStats(
            records_identified=1000,
            records_after_dedup=900,
            records_screened=900,
            records_excluded_prefilter=100,
            records_for_llm_screen=800,
            records_excluded_llm=600,
            records_included=200,
        )

        diagram = generate_prisma_diagram(stats, format="text")

        assert "IDENTIFICATION" in diagram
        assert "SCREENING" in diagram
        assert "INCLUDED" in diagram
        assert "1000" in diagram
        assert "200" in diagram

    def test_prisma_markdown_diagram(self):
        """Test generating markdown PRISMA diagram."""
        stats = PRISMAStats(
            records_identified=500,
            records_after_dedup=450,
            records_screened=450,
            records_excluded_prefilter=50,
            records_for_llm_screen=400,
            records_excluded_llm=300,
            records_included=100,
        )

        diagram = generate_prisma_diagram(stats, format="markdown")

        assert "# PRISMA" in diagram
        assert "## Identification" in diagram
        assert "## Screening" in diagram
        assert "## Included" in diagram
        assert "500" in diagram

    def test_prisma_svg_diagram(self):
        """Test generating SVG PRISMA diagram."""
        stats = PRISMAStats(
            records_identified=100,
            records_after_dedup=90,
            records_screened=90,
            records_excluded_prefilter=10,
            records_for_llm_screen=80,
            records_excluded_llm=50,
            records_included=30,
        )

        diagram = generate_prisma_diagram(stats, format="svg")

        assert "<svg" in diagram
        assert "IDENTIFICATION" in diagram
        assert "SCREENING" in diagram
        assert "INCLUDED" in diagram


# =============================================================================
# Pipeline Integration Tests (with mocks)
# =============================================================================


class TestPipelineIntegration:
    """Integration tests for the full pipeline."""

    @pytest.fixture
    def mock_pubmed_search(self):
        """Mock PubMed search responses."""
        with patch("ops.pubmed.search.requests.get") as mock_get:
            # Create mock response
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.text = """<?xml version="1.0"?>
            <eSearchResult>
                <Count>10</Count>
                <IdList>
                    <Id>12345678</Id>
                    <Id>12345679</Id>
                </IdList>
            </eSearchResult>"""
            mock_get.return_value = mock_response
            yield mock_get

    @pytest.fixture
    def mock_pubmed_fetch(self):
        """Mock PubMed fetch responses."""
        with patch("ops.pubmed.fetch.requests.get") as mock_get:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.text = """<?xml version="1.0"?>
            <PubmedArticleSet>
                <PubmedArticle>
                    <MedlineCitation>
                        <PMID>12345678</PMID>
                        <Article>
                            <ArticleTitle>Test Article Title</ArticleTitle>
                            <Abstract>
                                <AbstractText>This is a test abstract for systematic review testing.</AbstractText>
                            </Abstract>
                            <Journal>
                                <Title>Test Journal</Title>
                            </Journal>
                            <ArticleDate><Year>2023</Year></ArticleDate>
                        </Article>
                    </MedlineCitation>
                </PubmedArticle>
            </PubmedArticleSet>"""
            mock_get.return_value = mock_response
            yield mock_get

    def test_query_builder(self, sample_config):
        """Test query building from config."""
        from ops.pubmed.query_builder import transform

        topics_input = [
            {
                "name": topic.name,
                "include_terms": topic.include_terms,
                "exclude_terms": topic.exclude_terms,
                "max_results": topic.max_results,
            }
            for topic in sample_config.topics
        ]

        queries = transform(topics_input)

        assert len(queries) == 2
        assert all("query" in q for q in queries)
        assert all("topic" in q for q in queries)

    def test_prefilter_excludes_retracted(self, sample_documents):
        """Test that prefilter excludes retracted papers."""
        from ops.extract.screen import conservative_prefilter

        # Add a retracted paper
        docs = sample_documents + [
            {
                "pmid": "99999999",
                "topic": "test",
                "title": "RETRACTED: Some Study",
                "abstract": "This paper has been retracted.",
                "mesh_terms": [],
            }
        ]

        excluded, for_llm = conservative_prefilter(docs)

        # Retracted paper should be excluded
        excluded_pmids = [d["pmid"] for d in excluded]
        assert "99999999" in excluded_pmids

    def test_prefilter_passes_normal_papers(self, sample_documents):
        """Test that prefilter passes normal papers to LLM."""
        from ops.extract.screen import conservative_prefilter

        excluded, for_llm = conservative_prefilter(sample_documents)

        # All sample documents should pass prefilter
        assert len(for_llm) == len(sample_documents)
        assert len(excluded) == 0


# =============================================================================
# Cache Tests
# =============================================================================


class TestCache:
    """Tests for PubMed caching."""

    def test_cache_search_results(self, temp_output_dir):
        """Test caching search results."""
        from ops.common.cache import PubMedCache

        cache = PubMedCache(cache_dir=temp_output_dir)

        # Cache search results
        cache.set_search("test query", ["123", "456", "789"], max_results=100)

        # Verify cache hit
        assert cache.has_search("test query", 100)
        cached = cache.get_search("test query", 100)
        assert cached == ["123", "456", "789"]

    def test_cache_fetch_results(self, temp_output_dir):
        """Test caching fetch results."""
        from ops.common.cache import PubMedCache

        cache = PubMedCache(cache_dir=temp_output_dir)

        doc = {
            "pmid": "12345678",
            "title": "Test Article",
            "abstract": "Test abstract",
        }

        cache.set_fetch("12345678", doc)

        assert cache.has_fetch("12345678")
        cached = cache.get_fetch("12345678")
        assert cached["title"] == "Test Article"

    def test_cache_batch_fetch(self, temp_output_dir):
        """Test batch fetch from cache."""
        from ops.common.cache import PubMedCache

        cache = PubMedCache(cache_dir=temp_output_dir)

        # Cache some documents
        cache.set_fetch("111", {"pmid": "111", "title": "Doc 1"})
        cache.set_fetch("222", {"pmid": "222", "title": "Doc 2"})

        # Get batch with some cached and some missing
        cached, missing = cache.get_fetch_batch(["111", "222", "333"])

        assert len(cached) == 2
        assert len(missing) == 1
        assert "333" in missing

    def test_cache_stats(self, temp_output_dir):
        """Test cache statistics."""
        from ops.common.cache import PubMedCache

        cache = PubMedCache(cache_dir=temp_output_dir)

        cache.set_search("q1", ["123"])
        cache.set_fetch("123", {"pmid": "123"})

        stats = cache.get_stats()

        assert stats["enabled"] is True
        assert stats["search_entries"] == 1
        assert stats["fetch_entries"] == 1
        assert stats["total_entries"] == 2


# =============================================================================
# Report Generation Tests
# =============================================================================


class TestReportGeneration:
    """Tests for report generation."""

    def test_render_markdown_empty(self):
        """Test rendering empty results."""
        from ops.report.render_markdown import transform

        result = transform([])
        assert len(result) == 1
        assert "report" in result[0]

    def test_render_markdown_with_data(self, sample_documents):
        """Test rendering with actual data."""
        from ops.report.render_markdown import transform

        # Simulate extracted data
        extracted = [
            {
                "pmid": "12345678",
                "topic": "telemedicine heart failure",
                "title": "Test Study",
                "population": "Adults with heart failure",
                "intervention": "Telemedicine monitoring",
                "study_design": "RCT",
                "outcomes": "Reduced hospitalizations",
            }
        ]

        result = transform(extracted)
        report = result[0]["report"]

        assert "Test Study" in report or "12345678" in report

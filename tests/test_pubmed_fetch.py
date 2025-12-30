"""Tests for ops/pubmed/fetch.py (without calling PubMed)."""

from unittest.mock import Mock, patch

from ops.pubmed.fetch import transform, _parse_efetch_response, _parse_single_article
import xml.etree.ElementTree as ET


# =============================================================================
# Test XML parsing (no network calls)
# =============================================================================

SAMPLE_XML = """<?xml version="1.0"?>
<PubmedArticleSet>
    <PubmedArticle>
        <MedlineCitation>
            <PMID>12345678</PMID>
            <Article>
                <Journal>
                    <Title>Journal of Testing</Title>
                    <JournalIssue>
                        <PubDate>
                            <Year>2022</Year>
                        </PubDate>
                    </JournalIssue>
                </Journal>
                <ArticleTitle>A Great Research Paper</ArticleTitle>
                <Abstract>
                    <AbstractText>This is the abstract content.</AbstractText>
                </Abstract>
            </Article>
        </MedlineCitation>
    </PubmedArticle>
</PubmedArticleSet>
"""

STRUCTURED_ABSTRACT_XML = """<?xml version="1.0"?>
<PubmedArticleSet>
    <PubmedArticle>
        <MedlineCitation>
            <PMID>99999999</PMID>
            <Article>
                <Journal>
                    <Title>Medical Journal</Title>
                    <JournalIssue>
                        <PubDate><Year>2023</Year></PubDate>
                    </JournalIssue>
                </Journal>
                <ArticleTitle>Structured Abstract Paper</ArticleTitle>
                <Abstract>
                    <AbstractText Label="BACKGROUND">Some background.</AbstractText>
                    <AbstractText Label="METHODS">The methods used.</AbstractText>
                    <AbstractText Label="RESULTS">Key findings.</AbstractText>
                    <AbstractText Label="CONCLUSIONS">Final thoughts.</AbstractText>
                </Abstract>
            </Article>
        </MedlineCitation>
    </PubmedArticle>
</PubmedArticleSet>
"""


def test_parse_efetch_response_single_article():
    """Test parsing a single article response."""
    articles = _parse_efetch_response(SAMPLE_XML)

    assert len(articles) == 1
    article = articles[0]
    assert article["pmid"] == "12345678"
    assert article["title"] == "A Great Research Paper"
    assert article["abstract"] == "This is the abstract content."
    assert article["journal"] == "Journal of Testing"
    assert article["year"] == 2022


def test_parse_structured_abstract():
    """Test parsing structured abstracts with labels."""
    articles = _parse_efetch_response(STRUCTURED_ABSTRACT_XML)

    assert len(articles) == 1
    article = articles[0]
    assert "BACKGROUND: Some background." in article["abstract"]
    assert "METHODS: The methods used." in article["abstract"]
    assert "RESULTS: Key findings." in article["abstract"]
    assert "CONCLUSIONS: Final thoughts." in article["abstract"]


def test_parse_missing_abstract():
    """Test handling articles without abstracts."""
    xml = """<?xml version="1.0"?>
    <PubmedArticleSet>
        <PubmedArticle>
            <MedlineCitation>
                <PMID>11111111</PMID>
                <Article>
                    <Journal><Title>J</Title><JournalIssue><PubDate><Year>2020</Year></PubDate></JournalIssue></Journal>
                    <ArticleTitle>No Abstract Here</ArticleTitle>
                </Article>
            </MedlineCitation>
        </PubmedArticle>
    </PubmedArticleSet>
    """
    articles = _parse_efetch_response(xml)

    assert len(articles) == 1
    assert articles[0]["abstract"] == ""
    assert articles[0]["title"] == "No Abstract Here"


def test_parse_malformed_xml():
    """Test handling of malformed XML."""
    articles = _parse_efetch_response("not valid xml <broken")
    assert articles == []


# =============================================================================
# Test transform with mocked HTTP
# =============================================================================

def test_transform_single_search_result():
    """Test transform with a mocked HTTP response."""
    mock_response = Mock()
    mock_response.status_code = 200
    mock_response.text = SAMPLE_XML
    mock_response.raise_for_status = Mock()

    search_results = [
        {
            "topic": "heart failure",
            "query": "heart failure[Title]",
            "pmids": ["12345678"],
            "total_count": 1,
        }
    ]

    with patch("ops.pubmed.fetch.requests.get", return_value=mock_response):
        docs = transform(search_results)

    assert len(docs) == 1
    doc = docs[0]
    assert doc["topic"] == "heart failure"
    assert doc["pmid"] == "12345678"
    assert doc["title"] == "A Great Research Paper"
    assert doc["source"] == "pubmed"


def test_transform_empty_pmids():
    """Test that empty pmid lists are handled gracefully."""
    search_results = [
        {"topic": "nothing", "pmids": [], "total_count": 0}
    ]

    # Should not make any HTTP requests
    with patch("ops.pubmed.fetch.requests.get") as mock_get:
        docs = transform(search_results)
        mock_get.assert_not_called()

    assert docs == []


def test_transform_batching():
    """Test that large PMID lists are batched correctly."""
    mock_response = Mock()
    mock_response.status_code = 200
    mock_response.text = SAMPLE_XML
    mock_response.raise_for_status = Mock()

    # 250 PMIDs should result in 3 batches with batch_size=100
    search_results = [
        {"topic": "test", "pmids": [str(i) for i in range(250)], "total_count": 250}
    ]

    with patch("ops.pubmed.fetch.requests.get", return_value=mock_response) as mock_get:
        with patch("ops.pubmed.fetch.time.sleep"):  # Skip delays
            transform(search_results, batch_size=100)

    # Should have made 3 requests (100 + 100 + 50)
    assert mock_get.call_count == 3


if __name__ == "__main__":
    test_parse_efetch_response_single_article()
    test_parse_structured_abstract()
    test_parse_missing_abstract()
    test_parse_malformed_xml()
    test_transform_single_search_result()
    test_transform_empty_pmids()
    test_transform_batching()
    print("All tests passed!")

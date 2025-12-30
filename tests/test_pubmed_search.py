"""Tests for ops/pubmed/search.py (without calling PubMed)."""

from unittest.mock import Mock, patch

from ops.pubmed.search import transform, _parse_esearch_response


# =============================================================================
# Test XML parsing (no network calls)
# =============================================================================

def test_parse_esearch_response_success():
    """Test parsing a valid esearch XML response."""
    xml_response = """<?xml version="1.0" encoding="UTF-8"?>
    <eSearchResult>
        <Count>124</Count>
        <RetMax>25</RetMax>
        <RetStart>0</RetStart>
        <IdList>
            <Id>12345678</Id>
            <Id>98765432</Id>
            <Id>11111111</Id>
        </IdList>
    </eSearchResult>
    """

    result = _parse_esearch_response(xml_response, "test topic", "test query")

    assert result["topic"] == "test topic"
    assert result["query"] == "test query"
    assert result["pmids"] == ["12345678", "98765432", "11111111"]
    assert result["total_count"] == 124
    assert "error" not in result


def test_parse_esearch_response_empty():
    """Test parsing when no results found."""
    xml_response = """<?xml version="1.0" encoding="UTF-8"?>
    <eSearchResult>
        <Count>0</Count>
        <IdList></IdList>
    </eSearchResult>
    """

    result = _parse_esearch_response(xml_response, "empty topic", "empty query")

    assert result["pmids"] == []
    assert result["total_count"] == 0


def test_parse_esearch_response_malformed_xml():
    """Test handling of malformed XML."""
    xml_response = "not valid xml <broken"

    result = _parse_esearch_response(xml_response, "bad", "bad")

    assert result["pmids"] == []
    assert result["total_count"] == 0
    assert "error" in result


# =============================================================================
# Test transform with mocked HTTP (no actual PubMed calls)
# =============================================================================

def test_transform_single_query_mocked():
    """Test transform with a mocked HTTP response."""
    mock_xml = """<?xml version="1.0"?>
    <eSearchResult>
        <Count>50</Count>
        <IdList>
            <Id>111</Id>
            <Id>222</Id>
        </IdList>
    </eSearchResult>
    """

    mock_response = Mock()
    mock_response.status_code = 200
    mock_response.text = mock_xml
    mock_response.raise_for_status = Mock()

    queries = [{"topic": "cancer", "query": "cancer[Title]", "max_results": 10}]

    with patch("ops.pubmed.search.requests.get", return_value=mock_response) as mock_get:
        results = transform(queries)

        # Verify the request was made correctly
        mock_get.assert_called_once()
        call_args = mock_get.call_args
        assert call_args[1]["params"]["term"] == "cancer[Title]"
        assert call_args[1]["params"]["retmax"] == 10

    assert len(results) == 1
    assert results[0]["topic"] == "cancer"
    assert results[0]["pmids"] == ["111", "222"]
    assert results[0]["total_count"] == 50


def test_transform_multiple_queries_mocked():
    """Test that multiple queries are processed with rate limiting."""
    mock_xml = """<eSearchResult><Count>1</Count><IdList><Id>999</Id></IdList></eSearchResult>"""

    mock_response = Mock()
    mock_response.status_code = 200
    mock_response.text = mock_xml
    mock_response.raise_for_status = Mock()

    queries = [
        {"topic": "a", "query": "a[Title]", "max_results": 5},
        {"topic": "b", "query": "b[Title]", "max_results": 5},
    ]

    with patch("ops.pubmed.search.requests.get", return_value=mock_response):
        with patch("ops.pubmed.search.time.sleep") as mock_sleep:
            results = transform(queries, delay_seconds=0.5)

            # Rate limiting: sleep called once (before second query)
            mock_sleep.assert_called_once_with(0.5)

    assert len(results) == 2


if __name__ == "__main__":
    # Quick local verification
    test_parse_esearch_response_success()
    test_parse_esearch_response_empty()
    test_parse_esearch_response_malformed_xml()
    test_transform_single_query_mocked()
    test_transform_multiple_queries_mocked()
    print("All tests passed!")

import pytest
from docetl.operations.map import MapOperation
from docetl.config_wrapper import ConfigWrapper
from docetl.runner import DSLRunner

# =============================================================================
# BASIC TEST CONFIGURATION FIXTURES (SHARED ACROSS MULTIPLE TEST FILES)
# =============================================================================

@pytest.fixture
def default_model():
    return "gpt-4o-mini"


@pytest.fixture
def max_threads():
    return 4


@pytest.fixture
def runner():
    return DSLRunner(
        {
            "default_model": "gpt-4o-mini",
            "operations": [],
            "pipeline": {"steps": [], "output": {"path": "/tmp/testingdocetl.json"}},
        },
        max_threads=64,
    )


# =============================================================================
# SHARED TEST DATA FIXTURES (USED ACROSS MULTIPLE TEST FILES)
# =============================================================================

@pytest.fixture
def map_sample_data():
    return [
        {"text": "This is a good day."},
        {"text": "This is a bad day."},
        {"text": "This is just a day."},
    ]


@pytest.fixture
def map_sample_data_large():
    return [
        {"text": "This is a good day."},
        {"text": "This is a bad day."},
        {"text": "This is just a day."},
        {"text": "Feeling great!"},
        {"text": "Everything is terrible."},
        {"text": "Not sure how I feel."},
        {"text": "Good vibes only."},
        {"text": "Bad news everywhere."},
        {"text": "Neutral stance."},
        {"text": "Average day overall."},
    ]


@pytest.fixture
def synthetic_data():
    return [
        {"text": "This is a short sentence."},
        {"text": "This sentence has exactly six words."},
        {"text": "Pneumonoultramicroscopicsilicovolcanoconiosis is a long word."},
        {"text": "One"},
    ]


# =============================================================================
# SHARED OPERATION CONFIGURATION FIXTURES
# =============================================================================

@pytest.fixture
def map_config():
    return {
        "name": "sentiment_analysis",
        "type": "map",
        "prompt": "Analyze the sentiment of the following text: '{{ input.text }}'. Classify it as either positive, negative, or neutral.",
        "output": {"schema": {"sentiment": "string"}},
        "model": "gpt-4o-mini",
    }


@pytest.fixture
def map_config_with_batching():
    return {
        "name": "sentiment_analysis_batching",
        "type": "map",
        "prompt": "Analyze the sentiment of the following text: '{{ input.text }}'. Classify it as either positive, negative, or neutral.",
        "output": {"schema": {"sentiment": "string"}},
        "model": "gpt-4o-mini",
        "batch_size": 2,  # Specify batch size for testing
    }


@pytest.fixture
def parallel_map_config():
    return {
        "name": "sentiment_and_word_count",
        "type": "parallel_map",
        "prompts": [
            {
                "name": "sentiment",
                "prompt": "Analyze the sentiment of the following text: '{{ input.text }}'. Classify it as either positive, negative, or neutral.",
                "output_keys": ["sentiment"],
                "model": "gpt-4o-mini",
            },
            {
                "name": "word_count",
                "prompt": "Count the number of words in the following text: '{{ input.text }}'. Return the count as an integer.",
                "output_keys": ["word_count"],
                "model": "gpt-4o-mini",
            },
        ],
        "output": {"schema": {"sentiment": "string", "word_count": "integer"}},
    }


# =============================================================================
# LITERATURE REVIEW PIPELINE FIXTURES
# =============================================================================

@pytest.fixture
def sample_topic_config():
    """Sample topic configuration for testing."""
    return {
        "name": "telemedicine heart failure",
        "include": ["telemedicine", "heart failure", "remote monitoring"],
        "exclude": ["editorial", "animal", "pediatric"],
        "start_year": 2020,
        "max_results": 50,
    }


@pytest.fixture
def sample_pipeline_config(sample_topic_config):
    """Complete sample pipeline configuration."""
    return {
        "topics": [sample_topic_config],
        "search": {
            "sources": ["pubmed"],
            "languages": ["english"],
            "humans_only": True,
        },
        "screening": {
            "use_llm": False,
            "require_abstract": True,
            "min_abstract_length": 50,
        },
        "extraction": {
            "model": "gpt-4o-mini",
            "temperature": 0.0,
        },
        "output": {
            "formats": ["markdown"],
        },
    }


@pytest.fixture
def sample_query():
    """Sample query object from query_builder."""
    return {
        "topic": "telemedicine heart failure",
        "query": '("telemedicine"[Title/Abstract]) AND ("heart failure"[Title/Abstract])',
        "max_results": 50,
    }


@pytest.fixture
def sample_search_result():
    """Sample search result with PMIDs."""
    return {
        "topic": "telemedicine heart failure",
        "query": "telemedicine AND heart failure",
        "pmids": ["12345678", "23456789", "34567890"],
        "total_count": 150,
    }


@pytest.fixture
def sample_pubmed_document():
    """Sample document from PubMed fetch."""
    return {
        "topic": "telemedicine heart failure",
        "pmid": "12345678",
        "title": "Telemedicine for Heart Failure Management: A Randomized Clinical Trial",
        "abstract": (
            "BACKGROUND: Heart failure is a major cause of morbidity. "
            "Remote monitoring may improve outcomes. "
            "METHODS: We conducted a randomized clinical trial of 500 patients "
            "with chronic heart failure. Patients were randomized to telemedicine "
            "or usual care. "
            "RESULTS: The telemedicine group showed 30% reduction in hospital readmissions. "
            "CONCLUSIONS: Telemedicine improves outcomes in heart failure patients."
        ),
        "journal": "Journal of Telemedicine",
        "year": 2022,
        "source": "pubmed",
        "mesh_terms": [
            {"descriptor": "Heart Failure", "major_topic": True, "qualifiers": [{"name": "therapy", "major": True}]},
            {"descriptor": "Telemedicine", "major_topic": True, "qualifiers": []},
            {"descriptor": "Humans", "major_topic": False, "qualifiers": []},
            {"descriptor": "Adult", "major_topic": False, "qualifiers": []},
        ],
    }


@pytest.fixture
def sample_pubmed_document_with_mesh():
    """Sample document with comprehensive MeSH terms for testing."""
    return {
        "topic": "telemedicine heart failure",
        "pmid": "12345678",
        "title": "Telemedicine for Heart Failure Management: A Randomized Clinical Trial",
        "abstract": (
            "BACKGROUND: Heart failure is a major cause of morbidity. "
            "Remote monitoring may improve outcomes. "
            "METHODS: We conducted a randomized clinical trial of 500 patients "
            "with chronic heart failure. Patients were randomized to telemedicine "
            "or usual care. "
            "RESULTS: The telemedicine group showed 30% reduction in hospital readmissions. "
            "CONCLUSIONS: Telemedicine improves outcomes in heart failure patients."
        ),
        "journal": "Journal of Telemedicine",
        "year": 2022,
        "source": "pubmed",
        "mesh_terms": [
            {"descriptor": "Heart Failure", "major_topic": True, "qualifiers": [{"name": "therapy", "major": True}]},
            {"descriptor": "Telemedicine", "major_topic": True, "qualifiers": []},
            {"descriptor": "Randomized Controlled Trial", "major_topic": False, "qualifiers": []},
            {"descriptor": "Humans", "major_topic": False, "qualifiers": []},
            {"descriptor": "Adult", "major_topic": False, "qualifiers": []},
            {"descriptor": "Middle Aged", "major_topic": False, "qualifiers": []},
        ],
    }


@pytest.fixture
def sample_retracted_document():
    """Sample document that is retracted (should be auto-excluded by prefilter)."""
    return {
        "topic": "telemedicine heart failure",
        "pmid": "11111111",
        "title": "Retracted: Telemedicine Study Results",
        "abstract": "This article has been retracted due to data fabrication.",
        "journal": "Journal of Cardiology",
        "year": 2020,
        "source": "pubmed",
        "mesh_terms": [
            {"descriptor": "Retracted Publication", "major_topic": False, "qualifiers": []},
        ],
    }


@pytest.fixture
def sample_editorial_document():
    """Sample editorial document."""
    return {
        "topic": "telemedicine heart failure",
        "pmid": "22222222",
        "title": "Editorial: The Future of Telemedicine in Cardiology",
        "abstract": "This editorial discusses future directions for telemedicine in heart failure care.",
        "journal": "Journal of Cardiology",
        "year": 2022,
        "source": "pubmed",
        "mesh_terms": [
            {"descriptor": "Comment", "major_topic": False, "qualifiers": []},
            {"descriptor": "Telemedicine", "major_topic": True, "qualifiers": []},
        ],
    }


@pytest.fixture
def sample_document_excluded():
    """Sample document that should be excluded (editorial)."""
    return {
        "topic": "telemedicine heart failure",
        "pmid": "99999999",
        "title": "Editorial: The Future of Telemedicine",
        "abstract": "This editorial discusses the future of telemedicine in cardiology.",
        "journal": "Journal of Cardiology",
        "year": 2022,
        "source": "pubmed",
    }


@pytest.fixture
def sample_document_no_abstract():
    """Sample document without abstract."""
    return {
        "topic": "telemedicine heart failure",
        "pmid": "88888888",
        "title": "Conference Abstract: Telemedicine Study Results",
        "abstract": "",
        "journal": "Conference Proceedings",
        "year": 2022,
        "source": "pubmed",
    }


@pytest.fixture
def sample_screened_result(sample_pubmed_document):
    """Sample screening result (included)."""
    return {
        "topic": sample_pubmed_document["topic"],
        "pmid": sample_pubmed_document["pmid"],
        "include": True,
        "include_reasons": [
            "Matched inclusion term: 'randomized'",
            "Matched inclusion term: 'clinical trial'",
            "Matched inclusion term: 'patients'",
        ],
        "exclude_reasons": [],
        "confidence": 0.85,
        "document": sample_pubmed_document,
    }


@pytest.fixture
def sample_extraction_result():
    """Sample extraction result from LLM."""
    return {
        "topic": "telemedicine heart failure",
        "pmid": "12345678",
        "extracted": {
            "population": {
                "value": "500 patients with chronic heart failure",
                "evidence": "We conducted a randomized clinical trial of 500 patients with chronic heart failure",
                "section": "Methods",
            },
            "intervention": {
                "value": "Telemedicine remote monitoring",
                "evidence": "Patients were randomized to telemedicine or usual care",
                "section": "Methods",
            },
            "study_design": {
                "value": "Randomized clinical trial",
                "evidence": "We conducted a randomized clinical trial",
                "section": "Methods",
            },
            "outcomes": {
                "value": "30% reduction in hospital readmissions",
                "evidence": "The telemedicine group showed 30% reduction in hospital readmissions",
                "section": "Results",
            },
        },
        "confidence": 0.95,
        "source": "pubmed",
    }


@pytest.fixture
def mock_pubmed_search_xml():
    """Mock PubMed esearch XML response."""
    return """<?xml version="1.0" encoding="UTF-8"?>
    <eSearchResult>
        <Count>150</Count>
        <RetMax>50</RetMax>
        <IdList>
            <Id>12345678</Id>
            <Id>23456789</Id>
            <Id>34567890</Id>
        </IdList>
    </eSearchResult>
    """


@pytest.fixture
def mock_pubmed_fetch_xml():
    """Mock PubMed efetch XML response with MeSH terms."""
    return """<?xml version="1.0" encoding="UTF-8"?>
    <PubmedArticleSet>
        <PubmedArticle>
            <MedlineCitation>
                <PMID>12345678</PMID>
                <Article>
                    <Journal>
                        <Title>Journal of Telemedicine</Title>
                        <JournalIssue>
                            <PubDate>
                                <Year>2022</Year>
                            </PubDate>
                        </JournalIssue>
                    </Journal>
                    <ArticleTitle>Telemedicine for Heart Failure: A Randomized Trial</ArticleTitle>
                    <Abstract>
                        <AbstractText Label="BACKGROUND">Heart failure is common.</AbstractText>
                        <AbstractText Label="METHODS">We conducted a randomized clinical trial of 500 patients.</AbstractText>
                        <AbstractText Label="RESULTS">30% reduction in readmissions.</AbstractText>
                        <AbstractText Label="CONCLUSIONS">Telemedicine improves outcomes.</AbstractText>
                    </Abstract>
                </Article>
                <MeshHeadingList>
                    <MeshHeading>
                        <DescriptorName UI="D006333" MajorTopicYN="Y">Heart Failure</DescriptorName>
                        <QualifierName UI="Q000628" MajorTopicYN="Y">therapy</QualifierName>
                    </MeshHeading>
                    <MeshHeading>
                        <DescriptorName UI="D017216" MajorTopicYN="Y">Telemedicine</DescriptorName>
                    </MeshHeading>
                    <MeshHeading>
                        <DescriptorName UI="D006801" MajorTopicYN="N">Humans</DescriptorName>
                    </MeshHeading>
                    <MeshHeading>
                        <DescriptorName UI="D000328" MajorTopicYN="N">Adult</DescriptorName>
                    </MeshHeading>
                </MeshHeadingList>
            </MedlineCitation>
        </PubmedArticle>
    </PubmedArticleSet>
    """


def make_pubmed_document(
    pmid: str,
    title: str,
    abstract: str,
    topic: str = "test topic",
    journal: str = "Test Journal",
    year: int = 2022,
    mesh_terms: list = None,
):
    """Helper function to create test PubMed documents."""
    return {
        "topic": topic,
        "pmid": pmid,
        "title": title,
        "abstract": abstract,
        "journal": journal,
        "year": year,
        "source": "pubmed",
        "mesh_terms": mesh_terms or [],
    }


@pytest.fixture
def make_doc():
    """Fixture that returns the make_pubmed_document helper function."""
    return make_pubmed_document




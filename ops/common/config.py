"""Pydantic configuration models for the literature review pipeline.

This module provides validated configuration schemas that replace
untyped dictionaries with proper type checking and validation.
"""

from typing import Optional
from pydantic import BaseModel, Field, field_validator, model_validator
import re


class TopicConfig(BaseModel):
    """Configuration for a single research topic."""

    name: str = Field(..., min_length=1, description="Topic name/title")
    research_question: Optional[str] = Field(
        None, description="Specific research question for this topic"
    )
    include_terms: list[str] = Field(
        default_factory=list,
        alias="include",
        description="Terms that must be present (OR logic)",
    )
    exclude_terms: list[str] = Field(
        default_factory=list,
        alias="exclude",
        description="Terms that trigger exclusion",
    )
    mesh_terms: list[str] = Field(
        default_factory=list,
        description="MeSH terms to include in search",
    )
    max_results: int = Field(
        100, ge=1, le=10000, description="Maximum results to retrieve"
    )
    start_year: Optional[int] = Field(
        None, ge=1900, le=2100, description="Start year for date filtering"
    )
    end_year: Optional[int] = Field(
        None, ge=1900, le=2100, description="End year for date filtering"
    )

    @model_validator(mode="after")
    def validate_year_range(self) -> "TopicConfig":
        """Ensure start_year <= end_year if both are provided."""
        if self.start_year and self.end_year:
            if self.start_year > self.end_year:
                raise ValueError(
                    f"start_year ({self.start_year}) must be <= end_year ({self.end_year})"
                )
        return self


class SearchConfig(BaseModel):
    """Configuration for search parameters."""

    sources: list[str] = Field(
        default=["pubmed"],
        description="Data sources to search",
    )
    date_range: Optional[dict[str, int]] = Field(
        None, description="Global date range with 'from' and 'to' keys"
    )
    languages: list[str] = Field(
        default=["english"],
        description="Languages to filter by",
    )
    humans_only: bool = Field(
        True, description="Filter to human studies only"
    )
    ncbi_api_key: Optional[str] = Field(
        None, description="NCBI API key for higher rate limits"
    )

    @field_validator("sources")
    @classmethod
    def validate_sources(cls, v: list[str]) -> list[str]:
        valid_sources = {"pubmed", "scopus", "wos", "semantic_scholar"}
        for source in v:
            if source.lower() not in valid_sources:
                raise ValueError(
                    f"Unknown source '{source}'. Valid: {valid_sources}"
                )
        return [s.lower() for s in v]


class ScreeningConfig(BaseModel):
    """Configuration for document screening."""

    use_llm: bool = Field(
        False, description="Use LLM for ambiguous screening decisions"
    )
    require_abstract: bool = Field(
        True, description="Exclude documents without abstracts"
    )
    min_abstract_length: int = Field(
        50, ge=0, description="Minimum abstract length in characters"
    )
    inclusion_terms: Optional[list[str]] = Field(
        None, description="Custom inclusion terms (overrides defaults)"
    )
    exclusion_terms: Optional[list[str]] = Field(
        None, description="Custom exclusion terms (overrides defaults)"
    )
    confidence_threshold: float = Field(
        0.6,
        ge=0.0,
        le=1.0,
        description="Confidence threshold for LLM screening",
    )


class ExtractionConfig(BaseModel):
    """Configuration for LLM-based data extraction."""

    model: str = Field(
        "gpt-4o-mini", description="OpenAI model to use for extraction"
    )
    temperature: float = Field(
        0.0, ge=0.0, le=2.0, description="Sampling temperature"
    )
    fields: list[str] = Field(
        default=["population", "intervention", "study_design", "outcomes"],
        description="Fields to extract (PICO format)",
    )
    api_key: Optional[str] = Field(
        None, description="OpenAI API key (falls back to env var)"
    )
    max_retries: int = Field(
        2, ge=0, le=5, description="Max retries on extraction failure"
    )

    @field_validator("model")
    @classmethod
    def validate_model(cls, v: str) -> str:
        # Allow common OpenAI models
        valid_prefixes = ("gpt-4", "gpt-3.5", "o1", "o3")
        if not any(v.startswith(prefix) for prefix in valid_prefixes):
            raise ValueError(
                f"Model '{v}' doesn't look like a valid OpenAI model. "
                f"Expected prefix: {valid_prefixes}"
            )
        return v


class OutputConfig(BaseModel):
    """Configuration for output generation."""

    formats: list[str] = Field(
        default=["markdown"],
        description="Output formats to generate",
    )
    output_dir: str = Field(
        "./output", description="Directory for output files"
    )
    email_recipients: list[str] = Field(
        default_factory=list,
        description="Email addresses to send reports to",
    )
    generate_prisma: bool = Field(
        False, description="Generate PRISMA flow diagram"
    )

    @field_validator("formats")
    @classmethod
    def validate_formats(cls, v: list[str]) -> list[str]:
        valid_formats = {"markdown", "pdf", "html", "json"}
        for fmt in v:
            if fmt.lower() not in valid_formats:
                raise ValueError(
                    f"Unknown format '{fmt}'. Valid: {valid_formats}"
                )
        return [f.lower() for f in v]

    @field_validator("email_recipients")
    @classmethod
    def validate_emails(cls, v: list[str]) -> list[str]:
        email_pattern = re.compile(r"^[^@]+@[^@]+\.[^@]+$")
        for email in v:
            if not email_pattern.match(email):
                raise ValueError(f"Invalid email format: {email}")
        return v


class PDFInputConfig(BaseModel):
    """Configuration for PDF document input (alternative to PubMed)."""

    paths: list[str] = Field(
        ...,
        min_length=1,
        description="List of file paths or directory paths containing PDFs",
    )
    topic: str = Field(
        "uploaded_pdfs",
        description="Topic label for grouping these documents",
    )
    recursive: bool = Field(
        False,
        description="Whether to search subdirectories for PDFs",
    )


class PipelineConfig(BaseModel):
    """
    Complete configuration for the literature review pipeline.

    This is the top-level configuration model that combines all
    component configurations.

    Supports two input modes:
    - source: "pubmed" (default) - Fetch papers from PubMed using topics
    - source: "pdf" - Load papers from local PDF files

    Example (PubMed mode):
        >>> config = PipelineConfig(
        ...     source="pubmed",
        ...     topics=[
        ...         TopicConfig(
        ...             name="telemedicine heart failure",
        ...             include=["telemedicine", "heart failure"],
        ...             max_results=50,
        ...         )
        ...     ],
        ...     output=OutputConfig(formats=["markdown", "pdf"]),
        ... )

    Example (PDF mode):
        >>> config = PipelineConfig(
        ...     source="pdf",
        ...     pdf_input=PDFInputConfig(
        ...         paths=["/path/to/papers/"],
        ...         topic="my_research",
        ...     ),
        ... )
    """

    source: str = Field(
        "pubmed",
        description="Input source: 'pubmed' (search PubMed) or 'pdf' (local PDFs)",
    )
    topics: list[TopicConfig] = Field(
        default_factory=list,
        description="List of research topics (required for pubmed source)",
    )
    pdf_input: Optional[PDFInputConfig] = Field(
        None,
        description="PDF input configuration (required for pdf source)",
    )
    search: SearchConfig = Field(
        default_factory=SearchConfig,
        description="Search configuration",
    )
    screening: ScreeningConfig = Field(
        default_factory=ScreeningConfig,
        description="Screening configuration",
    )
    extraction: ExtractionConfig = Field(
        default_factory=ExtractionConfig,
        description="Extraction configuration",
    )
    output: OutputConfig = Field(
        default_factory=OutputConfig,
        description="Output configuration",
    )

    @field_validator("source")
    @classmethod
    def validate_source(cls, v: str) -> str:
        valid_sources = {"pubmed", "pdf"}
        if v.lower() not in valid_sources:
            raise ValueError(
                f"Unknown source '{v}'. Valid: {valid_sources}"
            )
        return v.lower()

    @model_validator(mode="after")
    def validate_source_requirements(self) -> "PipelineConfig":
        """Validate that required fields are provided for the selected source."""
        if self.source == "pubmed":
            if not self.topics:
                raise ValueError(
                    "PubMed source requires 'topics' to be specified"
                )
        elif self.source == "pdf":
            if not self.pdf_input:
                raise ValueError(
                    "PDF source requires 'pdf_input' to be specified"
                )
        return self

    @classmethod
    def from_dict(cls, data: dict) -> "PipelineConfig":
        """
        Create a PipelineConfig from a dictionary.

        This handles the conversion from the legacy config format.
        """
        # Handle legacy format where topics might be a list of dicts
        # with "include" instead of "include_terms"
        if "topics" in data:
            for topic in data["topics"]:
                # Alias handling is done by Pydantic, but we need to
                # handle the case where both old and new keys exist
                pass

        return cls.model_validate(data)

    def to_dict(self) -> dict:
        """Export configuration as a dictionary."""
        return self.model_dump(by_alias=True, exclude_none=True)


def load_config(path: str) -> PipelineConfig:
    """
    Load pipeline configuration from a YAML or JSON file.

    Args:
        path: Path to the configuration file.

    Returns:
        A validated PipelineConfig instance.

    Raises:
        FileNotFoundError: If the config file doesn't exist.
        ValidationError: If the config is invalid.
    """
    import json
    from pathlib import Path

    config_path = Path(path)

    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    content = config_path.read_text()

    if config_path.suffix in (".yaml", ".yml"):
        import yaml
        data = yaml.safe_load(content)
    elif config_path.suffix == ".json":
        data = json.loads(content)
    else:
        raise ValueError(f"Unsupported config format: {config_path.suffix}")

    return PipelineConfig.from_dict(data)

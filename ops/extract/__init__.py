"""Extract operations for literature review pipeline.

This module provides document screening and extraction capabilities:
- screen: Rule-based keyword screening and conservative pre-filtering
- llm_screen: LLM-based screening with natural language criteria
- llm_extract: LLM-based PICO data extraction
"""

from ops.extract.screen import (
    transform as rule_screen,
    conservative_prefilter,
    prefilter_summary,
)
from ops.extract.llm_screen import (
    transform as llm_screen,
    screening_summary,
    get_llm_screen_map_config,
    get_llm_screen_filter_config,
)
from ops.extract.llm_extract import transform as llm_extract

__all__ = [
    # Rule-based screening
    "rule_screen",
    "conservative_prefilter",
    "prefilter_summary",
    # LLM-based screening
    "llm_screen",
    "screening_summary",
    "get_llm_screen_map_config",
    "get_llm_screen_filter_config",
    # LLM-based extraction
    "llm_extract",
]

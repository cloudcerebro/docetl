# Literature Review Pipeline - Complete Project Overview

## LLM-Based Document Screening Integration

**Project:** DocETL Literature Review Pipeline
**Feature:** Hybrid Screening with Rule-Based Pre-filter + LLM Screening
**Date:** December 2024

---

## Table of Contents

1. Executive Summary
2. Current Project State
3. Complete Pipeline Architecture
4. Module Details
5. Option 4: Conservative Hybrid Pre-filter
6. Implementation Plan
7. Configuration Reference
8. Data Flow & Structures
9. Files Summary

---

## 1. Executive Summary

This document provides a complete overview of the Literature Review Pipeline project, which automates systematic literature reviews using PubMed and LLM-based document processing.

### Project Goal

Build an automated pipeline that:
1. **Builds search queries** from research topics and filters
2. **Searches PubMed** for relevant articles
3. **Fetches abstracts** and deduplicates results
4. **Screens documents** using a hybrid approach (rule-based + LLM)
5. **Extracts structured data** (PICO format) using LLMs

### Key Design Decision: Option 4 (Conservative Hybrid Pre-filter)

To balance **cost optimization** with **minimal false negatives**, we implement:

- **Rule-based pre-filter**: Only auto-excludes high-confidence cases (retracted, erratum, letters)
- **LLM screening**: Evaluates all ambiguous documents with natural language criteria
- **Audit trail**: All exclusions are logged with reasons for review

**Expected Results:**
- ~15-20% cost savings on LLM calls
- <1% false negative risk
- Full auditability of all screening decisions

---

## 2. Current Project State

### Existing Modules (Implemented)

| Module | File | Status | Description |
|--------|------|--------|-------------|
| Query Builder | `ops/pubmed/query_builder.py` | ✅ Complete | Converts topics + filters → PubMed queries |
| PubMed Search | `ops/pubmed/search.py` | ✅ Complete | Executes queries via NCBI API, returns PMIDs |
| PubMed Fetch | `ops/pubmed/fetch.py` | ✅ Complete | Fetches article metadata (title, abstract, etc.) |
| Async Fetch | `ops/pubmed/async_fetch.py` | ✅ Complete | Faster concurrent fetching |
| Rule-based Screen | `ops/extract/screen.py` | ✅ Complete | Keyword-based inclusion/exclusion |
| LLM Extract | `ops/extract/llm_extract.py` | ✅ Complete | PICO extraction using GPT-4o-mini |
| Rate Limiter | `ops/common/rate_limiter.py` | ✅ Complete | NCBI API rate limiting |
| Logger | `ops/common/logging.py` | ✅ Complete | Colored terminal logging |

### Modules to Create

| Module | File | Status | Description |
|--------|------|--------|-------------|
| LLM Screen | `ops/extract/llm_screen.py` | 🔲 Planned | LLM-based screening with criteria evaluation |

### Test Coverage

| Test File | Status | Coverage |
|-----------|--------|----------|
| `tests/test_query_builder.py` | ✅ Exists | Query construction, filters |
| `tests/test_pubmed_search.py` | ✅ Exists | XML parsing, rate limiting |
| `tests/test_pubmed_fetch.py` | ✅ Exists | Abstract fetching, batching |
| `tests/test_screen.py` | ✅ Exists | Rule-based screening |
| `tests/test_llm_screen.py` | 🔲 Planned | LLM screening tests |

### Configuration Files

| File | Purpose |
|------|---------|
| `pipelines/literature_review.yaml` | Main pipeline configuration |
| `pyproject.toml` | Project dependencies and metadata |

---

## 3. Complete Pipeline Architecture

### End-to-End Flow

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    LITERATURE REVIEW PIPELINE                               │
│                    Option 4: Conservative Hybrid                            │
└─────────────────────────────────────────────────────────────────────────────┘

     USER INPUT
         │
         │  Research topics, filters,
         │  inclusion/exclusion criteria
         ▼
┌─────────────────┐
│  1. QUERY       │  ops/pubmed/query_builder.py
│     BUILDER     │
│                 │  Converts config → PubMed search queries
└────────┬────────┘
         │
         │  [{topic, query, max_results}, ...]
         ▼
┌─────────────────┐
│  2. PUBMED      │  ops/pubmed/search.py
│     SEARCH      │
│                 │  Executes queries via NCBI esearch API
│                 │  Rate limited: 3 req/s (or 10 with API key)
└────────┬────────┘
         │
         │  [{topic, query, pmids[], total_count}, ...]
         ▼
┌─────────────────┐
│  3. FETCH &     │  ops/pubmed/fetch.py
│     DEDUPE      │
│                 │  Fetches metadata via NCBI efetch API
│                 │  Batches: 100 PMIDs per request
└────────┬────────┘
         │
         │  [{pmid, title, abstract, journal, year, topic}, ...]
         ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  4a. RULE-BASED PRE-FILTER (Conservative)                                   │
│      ops/extract/screen.py                                                  │
│                                                                             │
│  HIGH-CONFIDENCE AUTO-EXCLUDE (near-zero false negative risk):              │
│    • "retracted" / "withdrawn"     → Paper invalid                          │
│    • "erratum"                     → Correction notice, not research        │
│    • "letter to the editor"        → Not original research                  │
│                                                                             │
│  SEND TO LLM FOR REVIEW (ambiguous cases):                                  │
│    • "editorial" / "commentary"    → Could contain relevant data            │
│    • "protocol"                    → Could have preliminary results         │
│    • "animal study"                → Could be translational                 │
│    • Missing abstract              → Flag for manual review                 │
│                                                                             │
│  Cost: FREE | Speed: Milliseconds | False Negative Risk: <1%                │
└────────┬────────────────────────────────────────────────────────────────────┘
         │
         │  Excluded (high-confidence) → saved to audit trail
         │  Remaining documents + flagged for review
         ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  4b. LLM SCREENING                                                          │
│      ops/extract/llm_screen.py (NEW)                                        │
│                                                                             │
│  Uses DocETL MapOperation + FilterOperation                                 │
│                                                                             │
│  EVALUATES NATURAL LANGUAGE CRITERIA:                                       │
│    Inclusion (at least one must match):                                     │
│      • "Study involves human participants with heart failure"               │
│      • "Study evaluates telemedicine or remote monitoring"                  │
│      • "Study reports clinical outcomes"                                    │
│                                                                             │
│    Exclusion (none should match):                                           │
│      • "Study focuses on pediatric patients only"                           │
│      • "No clinical outcomes reported"                                      │
│                                                                             │
│  OUTPUT: Decision + confidence + evidence quotes + reasoning                │
│                                                                             │
│  Cost: ~$0.0004/doc | Speed: ~2-3 sec/doc | Accuracy: High                  │
└────────┬────────────────────────────────────────────────────────────────────┘
         │
         │  Included documents with screening metadata
         ▼
┌─────────────────┐
│  5. LLM         │  ops/extract/llm_extract.py
│     EXTRACTION  │
│                 │  Extracts PICO data:
│                 │    • Population
│                 │    • Intervention
│                 │    • Study Design
│                 │    • Outcomes
│                 │  Each with evidence quotes
└────────┬────────┘
         │
         │  Final structured output
         ▼
┌─────────────────┐
│  6. REPORT      │  ops/report/render_markdown.py
│     GENERATION  │
│                 │  Generates markdown/PDF reports
└─────────────────┘
```

---

## 4. Module Details

### 4.1 Query Builder (`ops/pubmed/query_builder.py`)

**Purpose:** Converts user configuration into PubMed-compatible search queries.

**Input:**
```python
{
    "topics": [{
        "name": "telemedicine chronic heart failure",
        "include": ["adult patients", "remote monitoring"],
        "exclude": ["pediatric", "animal"]
    }],
    "filters": {
        "year_from": 2018,
        "language": "english",
        "humans_only": True
    },
    "max_results_per_topic": 100
}
```

**Output:**
```python
[{
    "topic": "telemedicine chronic heart failure",
    "query": '("telemedicine"[Title/Abstract]) AND ("adult patients"[Title/Abstract] OR "remote monitoring"[Title/Abstract]) NOT ("pediatric"[Publication Type]) AND ("2018"[Date - Publication] : "3000"[Date - Publication]) AND english[Language] AND humans[MeSH Terms]',
    "max_results": 100
}]
```

### 4.2 PubMed Search (`ops/pubmed/search.py`)

**Purpose:** Executes PubMed queries and retrieves PMIDs.

**Key Features:**
- Uses NCBI E-utilities (esearch.fcgi)
- Rate limiting: 3 req/sec (without API key) or 10 req/sec (with key)
- Retry logic with exponential backoff
- Returns PMIDs and total count

**Output:**
```python
[{
    "topic": "telemedicine chronic heart failure",
    "query": "...",
    "pmids": ["12345678", "87654321", ...],
    "total_count": 1024
}]
```

### 4.3 PubMed Fetch (`ops/pubmed/fetch.py`)

**Purpose:** Fetches article metadata for PMIDs.

**Key Features:**
- Uses NCBI E-utilities (efetch.fcgi)
- Batches 100 PMIDs per request
- Handles structured abstracts (BACKGROUND, METHODS, RESULTS, CONCLUSIONS)
- Extracts nested text (handles inline markup)

**Output:**
```python
[{
    "topic": "telemedicine chronic heart failure",
    "pmid": "12345678",
    "title": "Telemedicine for Heart Failure: A Randomized Trial",
    "abstract": "BACKGROUND: Heart failure affects... METHODS: We randomized 500 patients... RESULTS: Telemedicine reduced hospitalizations by 25%... CONCLUSIONS: Telemedicine improves outcomes.",
    "journal": "Journal of Telemedicine",
    "year": 2023,
    "source": "pubmed"
}]
```

### 4.4 Rule-Based Screen (`ops/extract/screen.py`)

**Purpose:** Fast keyword-based screening (pre-filter).

**Default Inclusion Terms:**
- randomized, clinical trial, cohort study, systematic review
- meta-analysis, prospective, retrospective, patients, outcomes

**Default Exclusion Terms:**
- editorial, letter to the editor, commentary, erratum
- retracted, withdrawn, mouse model, animal study, protocol only

**Output:**
```python
{
    "topic": "...",
    "pmid": "12345678",
    "include": True,
    "include_reasons": ["Matched: 'randomized'", "Matched: 'patients'"],
    "exclude_reasons": [],
    "confidence": 0.75,
    "document": { ... }
}
```

### 4.5 LLM Screen (`ops/extract/llm_screen.py`) - NEW

**Purpose:** Intelligent screening using natural language criteria.

**Two-Phase Approach:**
1. **MapOperation:** Evaluates criteria, adds detailed fields
2. **FilterOperation:** Filters based on screening decision

**Output:**
```python
{
    "pmid": "12345678",
    "screening_decision": True,
    "screening_confidence": 0.85,
    "screening_summary": "Included: RCT of telemedicine for HF patients",
    "inclusion_matches": [
        {
            "criterion": "Study involves human participants with heart failure",
            "met": True,
            "evidence": "500 patients with chronic heart failure were enrolled",
            "reasoning": "Explicitly states patient population"
        }
    ],
    "exclusion_matches": [
        {
            "criterion": "Study focuses on pediatric patients only",
            "met": False,
            "evidence": null,
            "reasoning": "No mention of pediatric population"
        }
    ],
    "document": { ... }
}
```

### 4.6 LLM Extract (`ops/extract/llm_extract.py`)

**Purpose:** Extracts PICO data from screened documents.

**Output:**
```python
{
    "pmid": "12345678",
    "extracted": {
        "population": {
            "value": "500 adults with chronic heart failure",
            "evidence": "We enrolled 500 patients with chronic heart failure",
            "section": "Methods"
        },
        "intervention": {
            "value": "Telemedicine remote monitoring",
            "evidence": "Patients were randomized to telemedicine or usual care",
            "section": "Methods"
        },
        "study_design": {
            "value": "Randomized controlled trial",
            "evidence": "We randomized 500 patients",
            "section": "Methods"
        },
        "outcomes": {
            "value": "Hospitalization reduction (25%)",
            "evidence": "Telemedicine reduced hospitalizations by 25%",
            "section": "Results"
        }
    },
    "confidence": 0.92
}
```

---

## 5. Option 4: Conservative Hybrid Pre-filter

### Philosophy

**"When in doubt, send to LLM"**

The rule-based pre-filter should only exclude documents where we have near-100% confidence that they are not relevant research. All ambiguous cases go to the LLM for intelligent evaluation.

### Classification Table

| Document Type | Action | Confidence | False Negative Risk |
|---------------|--------|------------|---------------------|
| "retracted" | Auto-exclude | 99% | ~0% |
| "withdrawn" | Auto-exclude | 99% | ~0% |
| "erratum" | Auto-exclude | 99% | ~0% |
| "letter to the editor" | Auto-exclude | 95% | <1% |
| "editorial" | Send to LLM | - | Avoided |
| "commentary" | Send to LLM | - | Avoided |
| "protocol" | Send to LLM | - | Avoided |
| "animal study" | Send to LLM | - | Avoided |
| "in vitro" | Send to LLM | - | Avoided |
| Missing abstract | Flag for review | - | Avoided |
| No inclusion keywords | Send to LLM | - | Avoided |

### Implementation

```python
# In ops/extract/screen.py (used as pre-filter)

HIGH_CONFIDENCE_EXCLUSIONS = [
    "retracted",
    "withdrawn",
    "erratum",
    "letter to the editor",
]

SEND_TO_LLM = [
    "editorial",
    "commentary",
    "protocol",
    "animal study",
    "mouse model",
    "in vitro",
]

def conservative_prefilter(doc):
    text = f"{doc['title']} {doc['abstract']}".lower()

    # Check high-confidence exclusions
    for term in HIGH_CONFIDENCE_EXCLUSIONS:
        if term in text:
            return {
                "action": "exclude",
                "confidence": 0.95,
                "reason": f"High-confidence exclusion: '{term}'"
            }

    # Check if abstract is missing
    if not doc.get("abstract"):
        return {
            "action": "flag_for_review",
            "confidence": 0.5,
            "reason": "Missing abstract - needs manual review"
        }

    # Everything else goes to LLM
    return {
        "action": "send_to_llm",
        "confidence": 0.0,
        "reason": "Requires LLM evaluation"
    }
```

### Cost-Benefit Analysis

| Metric | Without Pre-filter | With Option 4 |
|--------|-------------------|---------------|
| Documents processed by LLM | 100% | ~80-85% |
| LLM cost (1000 docs) | ~$0.40 | ~$0.32-0.34 |
| False negative risk | 0% | <1% |
| Processing time | Slower | Faster |
| Auditability | LLM only | Full trail |

### Audit Trail

All exclusions are saved for review:

```python
{
    "excluded_documents": [
        {
            "pmid": "11111111",
            "title": "Erratum: Correction to...",
            "excluded_by": "rule_prefilter",
            "reason": "High-confidence exclusion: 'erratum'",
            "confidence": 0.99,
            "timestamp": "2024-12-22T10:30:00Z"
        }
    ],
    "flagged_for_review": [
        {
            "pmid": "22222222",
            "title": "Study without abstract",
            "reason": "Missing abstract",
            "timestamp": "2024-12-22T10:30:01Z"
        }
    ]
}
```

---

## 6. Implementation Plan

### Step 1: Create LLM Screen Module

**File:** `ops/extract/llm_screen.py`

Components:
- `SCREENING_SYSTEM_PROMPT` - LLM instructions
- `SCREENING_USER_PROMPT_TEMPLATE` - Document + criteria template
- `build_screening_prompt()` - Prompt builder
- `transform()` - Standalone screening function
- `get_llm_screen_map_config()` - DocETL MapOperation config
- `get_llm_screen_filter_config()` - DocETL FilterOperation config

### Step 2: Update Screen Module for Option 4

**File:** `ops/extract/screen.py`

Add:
- `conservative_prefilter()` - Option 4 pre-filter logic
- `HIGH_CONFIDENCE_EXCLUSIONS` - Safe to auto-exclude
- `SEND_TO_LLM` - Ambiguous terms

### Step 3: Update Pipeline YAML

**File:** `pipelines/literature_review.yaml`

Add:
- `prefilter` configuration section
- `screen_evaluate` MapOperation
- `screen_filter` FilterOperation
- Updated pipeline steps

### Step 4: Create Tests

**File:** `tests/test_llm_screen.py`

Tests:
- Prompt building
- Config generation
- Transform with mocked LLM
- Integration tests

### Step 5: Update Exports

**File:** `ops/extract/__init__.py`

Export `llm_screen` module.

---

## 7. Configuration Reference

### Complete YAML Configuration

```yaml
# pipelines/literature_review.yaml

pipeline:
  name: literature_review
  description: "Automated systematic literature review with hybrid screening"
  version: "2.0.0"

settings:
  default_model: gpt-4o-mini
  max_threads: 4
  cache_enabled: true

# Research topics
topics:
  - name: "telemedicine heart failure"
    research_question: >
      What is the effectiveness of telemedicine interventions
      for managing chronic heart failure in adult patients?
    include_terms:
      - telemedicine
      - telehealth
      - remote monitoring
      - heart failure
    exclude_terms:
      - editorial
      - pediatric
    date_range:
      from: 2020
      to: 2024
    max_results: 100

# Search configuration
search:
  sources:
    - pubmed
  languages:
    - english
  humans_only: true

# Screening configuration (Option 4)
screening:
  # Step 4a: Conservative rule-based pre-filter
  prefilter:
    enabled: true
    require_abstract: true
    min_abstract_length: 50

    # High-confidence auto-exclusions (near-zero false negative risk)
    high_confidence_exclusions:
      - "retracted"
      - "withdrawn"
      - "erratum"
      - "letter to the editor"

    # Ambiguous terms - send to LLM for evaluation
    send_to_llm:
      - "editorial"
      - "commentary"
      - "protocol"
      - "animal study"
      - "mouse model"
      - "in vitro"

    # What to do with missing abstracts
    missing_abstract_action: "flag_for_review"

    # Save excluded documents for audit
    save_excluded: true
    excluded_file: "./output/excluded_audit.json"

  # Step 4b: LLM-based screening
  llm:
    enabled: true
    model: gpt-4o-mini
    temperature: 0.0
    confidence_threshold: 0.6

    # Natural language inclusion criteria (OR logic)
    inclusion_criteria:
      - "The study involves human participants with heart failure"
      - "The study evaluates telemedicine, telehealth, or remote monitoring interventions"
      - "The study reports clinical outcomes such as mortality, hospitalization, or quality of life"
      - "The study is a randomized controlled trial, cohort study, or systematic review"

    # Natural language exclusion criteria (AND logic - none should match)
    exclusion_criteria:
      - "The study focuses primarily on pediatric patients (children under 18)"
      - "The study is a protocol paper without any results"
      - "No clinical outcomes are reported"

# Extraction configuration
extraction:
  model: gpt-4o-mini
  temperature: 0.0
  fields:
    - population
    - intervention
    - study_design
    - outcomes

# Output configuration
output:
  output_dir: ./output
  formats:
    - markdown
    - pdf
  generate_prisma: true
```

---

## 8. Data Flow & Structures

### Complete Data Transformation

```
INPUT CONFIG
    │
    ▼
┌─────────────────────────────────────────────────────────┐
│ {                                                       │
│   "topics": [{"name": "...", "include": [...]}],        │
│   "filters": {"year_from": 2020, "language": "english"} │
│ }                                                       │
└─────────────────────────────────────────────────────────┘
    │
    │ query_builder.transform()
    ▼
┌─────────────────────────────────────────────────────────┐
│ [{"topic": "...", "query": "...", "max_results": 100}]  │
└─────────────────────────────────────────────────────────┘
    │
    │ search.transform()
    ▼
┌─────────────────────────────────────────────────────────┐
│ [{"topic": "...", "pmids": ["123", "456"], "count": 50}]│
└─────────────────────────────────────────────────────────┘
    │
    │ fetch.transform()
    ▼
┌─────────────────────────────────────────────────────────┐
│ [{                                                      │
│   "pmid": "123",                                        │
│   "title": "...",                                       │
│   "abstract": "...",                                    │
│   "journal": "...",                                     │
│   "year": 2023                                          │
│ }, ...]                                                 │
└─────────────────────────────────────────────────────────┘
    │
    │ screen.conservative_prefilter()
    ▼
┌─────────────────────────────────────────────────────────┐
│ EXCLUDED (audit trail):                                 │
│   [{"pmid": "789", "reason": "retracted"}]              │
│                                                         │
│ FLAGGED FOR REVIEW:                                     │
│   [{"pmid": "101", "reason": "missing abstract"}]       │
│                                                         │
│ PASS TO LLM:                                            │
│   [{"pmid": "123", ...}, {"pmid": "456", ...}]          │
└─────────────────────────────────────────────────────────┘
    │
    │ llm_screen.transform()
    ▼
┌─────────────────────────────────────────────────────────┐
│ [{                                                      │
│   "pmid": "123",                                        │
│   "screening_decision": true,                           │
│   "screening_confidence": 0.85,                         │
│   "inclusion_matches": [{                               │
│     "criterion": "...",                                 │
│     "met": true,                                        │
│     "evidence": "exact quote...",                       │
│     "reasoning": "..."                                  │
│   }],                                                   │
│   "document": {...}                                     │
│ }, ...]                                                 │
└─────────────────────────────────────────────────────────┘
    │
    │ llm_extract.transform()
    ▼
┌─────────────────────────────────────────────────────────┐
│ [{                                                      │
│   "pmid": "123",                                        │
│   "extracted": {                                        │
│     "population": {"value": "...", "evidence": "..."},  │
│     "intervention": {"value": "...", "evidence": "..."} │
│     "study_design": {"value": "...", "evidence": "..."} │
│     "outcomes": {"value": "...", "evidence": "..."}     │
│   },                                                    │
│   "screening_metadata": {...}                           │
│ }]                                                      │
└─────────────────────────────────────────────────────────┘
```

---

## 9. Files Summary

### Existing Files

| File | Purpose |
|------|---------|
| `ops/pubmed/query_builder.py` | Build PubMed search queries |
| `ops/pubmed/search.py` | Execute PubMed searches |
| `ops/pubmed/fetch.py` | Fetch article metadata |
| `ops/pubmed/async_fetch.py` | Async version of fetch |
| `ops/extract/screen.py` | Rule-based screening |
| `ops/extract/llm_extract.py` | PICO extraction |
| `ops/common/rate_limiter.py` | NCBI rate limiting |
| `ops/common/logging.py` | Logging utilities |
| `pipelines/literature_review.yaml` | Pipeline config |

### Files to Create

| File | Purpose |
|------|---------|
| `ops/extract/llm_screen.py` | LLM-based screening module |
| `tests/test_llm_screen.py` | Tests for LLM screening |

### Files to Modify

| File | Changes |
|------|---------|
| `ops/extract/screen.py` | Add Option 4 conservative prefilter |
| `ops/extract/__init__.py` | Export llm_screen |
| `pipelines/literature_review.yaml` | Add prefilter + LLM screening config |

---

## Summary

This document outlines the complete Literature Review Pipeline with:

1. **Existing infrastructure** for PubMed query building, searching, and fetching
2. **Option 4 Conservative Hybrid Pre-filter** to minimize LLM costs while avoiding false negatives
3. **LLM-based screening** using DocETL operations for intelligent criteria evaluation
4. **Full audit trail** for all screening decisions
5. **Clear implementation plan** with specific files and changes needed

The hybrid approach provides the best balance of:
- **Cost efficiency** (~15-20% savings)
- **Accuracy** (<1% false negative risk)
- **Transparency** (full audit trail)
- **Flexibility** (natural language criteria)

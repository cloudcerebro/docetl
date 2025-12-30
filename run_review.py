#!/usr/bin/env python3
"""
Run Literature Review Pipeline - Demo Script

This script demonstrates the hybrid DocETL integration for systematic
literature reviews. It uses:
- Custom Python modules for PubMed API (stages 1-4a)
- DocETL pipeline for LLM processing (stages 4b-5)
- Custom Python modules for reporting (stages 6-7)

Usage:
    python run_review.py                          # Use default config
    python run_review.py --config my_config.yaml  # Use custom config
    python run_review.py --quick                  # Quick test with 1 topic
"""

import argparse
import os
import sys
from datetime import datetime

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def create_quick_test_config():
    """Create a minimal config for quick testing."""
    from ops.common.config import (
        ExtractionConfig,
        OutputConfig,
        PipelineConfig,
        ScreeningConfig,
        SearchConfig,
        TopicConfig,
    )

    return PipelineConfig(
        topics=[
            TopicConfig(
                name="telemedicine heart failure",
                include_terms=["telemedicine", "heart failure"],
                exclude_terms=["pediatric"],
                max_results=10,  # Small number for testing
                start_year=2023,
                end_year=2024,
            )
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
                "Study involves human participants with heart failure",
                "Study evaluates telemedicine or remote monitoring",
                "Study reports clinical outcomes",
            ],
            exclusion_terms=[
                "Pediatric population only",
                "Protocol without results",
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


def main():
    parser = argparse.ArgumentParser(
        description="Run the Literature Review Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run_review.py                          # Use default config
  python run_review.py --config custom.yaml     # Use custom config
  python run_review.py --quick                  # Quick test mode
  python run_review.py --skip-email             # Skip email notification
        """,
    )
    parser.add_argument(
        "--config", "-c",
        help="Path to YAML/JSON configuration file",
    )
    parser.add_argument(
        "--quick", "-q",
        action="store_true",
        help="Run quick test with minimal data",
    )
    parser.add_argument(
        "--output-dir", "-o",
        default="./output",
        help="Output directory (default: ./output)",
    )
    parser.add_argument(
        "--skip-email",
        action="store_true",
        help="Skip email notification",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        default=True,
        help="Verbose output (default: True)",
    )
    parser.add_argument(
        "--resume", "-r",
        action="store_true",
        help="Resume from last checkpoint",
    )
    parser.add_argument(
        "--run-id",
        help="Specific run ID to use or resume",
    )

    args = parser.parse_args()

    # Check for OpenAI API key
    if not os.environ.get("OPENAI_API_KEY"):
        print("Error: OPENAI_API_KEY environment variable is required")
        print("Set it with: export OPENAI_API_KEY=your_key_here")
        sys.exit(1)

    print("=" * 60)
    print("  Literature Review Pipeline - Hybrid DocETL Integration")
    print("=" * 60)
    print()

    # Load or create configuration
    if args.quick:
        print("Running in QUICK TEST mode (10 papers max)")
        config = create_quick_test_config()
        config_source = "quick test"
    elif args.config:
        from ops.common.config import load_config
        config = load_config(args.config)
        config_source = args.config
    else:
        # Default config
        default_config = "pipelines/literature_review.yaml"
        if os.path.exists(default_config):
            from ops.common.config import load_config
            config = load_config(default_config)
            config_source = default_config
        else:
            print(f"No config specified and default not found: {default_config}")
            print("Using quick test configuration")
            config = create_quick_test_config()
            config_source = "default (quick test)"

    print(f"Configuration: {config_source}")
    print(f"Topics: {len(config.topics)}")
    for topic in config.topics:
        print(f"  - {topic.name} (max {topic.max_results} results)")
    print()

    # Run the pipeline
    from ops.pipeline.runner import run_literature_review

    try:
        start_time = datetime.now()

        result = run_literature_review(
            config=config,
            output_dir=args.output_dir,
            skip_email=args.skip_email,
            verbose=args.verbose,
            resume=args.resume,
            run_id=args.run_id,
        )

        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        print()
        print("=" * 60)
        print("  Pipeline Complete!")
        print("=" * 60)
        print()
        print(f"Duration: {duration:.1f} seconds")
        print(f"Report: {result['report_path']}")
        print()
        print("Statistics:")
        stats = result["statistics"]
        print(f"  Papers searched: {stats['searched']}")
        print(f"  Papers fetched: {stats['fetched']}")
        print(f"  Pre-filter excluded: {stats['prefilter_excluded']}")
        print(f"  LLM screened: {stats['llm_screened']}")
        print(f"  Final included: {stats['included']}")
        print(f"  Total LLM cost: ${stats['llm_cost']:.4f}")
        print()

        # Show sample of extracted data
        if result["extracted_data"]:
            print("Sample extracted paper:")
            sample = result["extracted_data"][0]
            print(f"  PMID: {sample.get('pmid', 'N/A')}")
            print(f"  Title: {sample.get('title', 'N/A')[:60]}...")
            if "population" in sample:
                print(f"  Population: {sample.get('population', 'N/A')[:60]}...")

    except Exception as e:
        print(f"\nError: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

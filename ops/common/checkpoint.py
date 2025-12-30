"""Checkpointing system for pipeline resume capability.

This module provides checkpoint functionality that allows the pipeline to:
1. Save progress after each stage
2. Resume from the last successful stage on failure
3. Track which stages have been completed

Usage:
    from ops.common.checkpoint import PipelineCheckpoint

    checkpoint = PipelineCheckpoint(output_dir="./output", run_id="my_run")

    # Save after each stage
    checkpoint.save_stage("fetch", {"documents": docs})

    # Check if stage is complete
    if checkpoint.is_stage_complete("fetch"):
        data = checkpoint.load_stage("fetch")

    # Resume from last checkpoint
    last_stage, data = checkpoint.get_resume_point()
"""

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from ops.common.logging import get_logger

logger = get_logger(__name__)


# Stage order for the pipeline
PIPELINE_STAGES = [
    "queries",      # Stage 1: Build queries
    "search",       # Stage 2: Search PubMed
    "fetch",        # Stage 3: Fetch abstracts
    "dedup",        # Stage 3b: Deduplicate
    "prefilter",    # Stage 4a: Rule-based pre-filter
    "llm_screen",   # Stage 4b: LLM screening
    "extract",      # Stage 5: PICO extraction
    "report",       # Stage 6: Report generation
    "email",        # Stage 7: Email notification
]


class PipelineCheckpoint:
    """Manages checkpoint state for pipeline runs."""

    def __init__(
        self,
        output_dir: str = "./output",
        run_id: str | None = None,
        config_hash: str | None = None,
    ):
        """
        Initialize checkpoint manager.

        Args:
            output_dir: Directory for checkpoint files
            run_id: Unique identifier for this run. If None, generated from timestamp.
            config_hash: Hash of config to detect config changes
        """
        self.output_dir = Path(output_dir)
        self.checkpoint_dir = self.output_dir / ".checkpoints"
        self.run_id = run_id or datetime.now().strftime("%Y%m%d_%H%M%S")
        self.config_hash = config_hash

        # Create checkpoint directory
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

        # Load or create run metadata
        self.metadata_path = self.checkpoint_dir / f"{self.run_id}_metadata.json"
        self._load_or_create_metadata()

    def _load_or_create_metadata(self) -> None:
        """Load existing metadata or create new."""
        if self.metadata_path.exists():
            with open(self.metadata_path) as f:
                self.metadata = json.load(f)

            # Check if config has changed
            if self.config_hash and self.metadata.get("config_hash") != self.config_hash:
                logger.warning(
                    "Config has changed since last checkpoint. "
                    "Consider starting a fresh run."
                )
        else:
            self.metadata = {
                "run_id": self.run_id,
                "config_hash": self.config_hash,
                "created_at": datetime.now().isoformat(),
                "completed_stages": [],
                "stage_timestamps": {},
            }
            self._save_metadata()

    def _save_metadata(self) -> None:
        """Save metadata to disk."""
        with open(self.metadata_path, "w") as f:
            json.dump(self.metadata, f, indent=2)

    def _get_stage_path(self, stage: str) -> Path:
        """Get the file path for a stage checkpoint."""
        return self.checkpoint_dir / f"{self.run_id}_{stage}.json"

    def save_stage(
        self,
        stage: str,
        data: dict[str, Any],
        stats: dict[str, Any] | None = None,
    ) -> None:
        """
        Save checkpoint for a completed stage.

        Args:
            stage: Stage name (must be in PIPELINE_STAGES)
            data: Stage output data
            stats: Optional statistics to store
        """
        if stage not in PIPELINE_STAGES:
            raise ValueError(f"Unknown stage: {stage}. Valid stages: {PIPELINE_STAGES}")

        checkpoint_data = {
            "stage": stage,
            "timestamp": datetime.now().isoformat(),
            "data": data,
            "stats": stats or {},
        }

        # Save stage data
        stage_path = self._get_stage_path(stage)
        with open(stage_path, "w") as f:
            json.dump(checkpoint_data, f, indent=2, default=str)

        # Update metadata
        if stage not in self.metadata["completed_stages"]:
            self.metadata["completed_stages"].append(stage)
        self.metadata["stage_timestamps"][stage] = datetime.now().isoformat()
        self.metadata["last_updated"] = datetime.now().isoformat()
        self._save_metadata()

        logger.debug(f"Checkpoint saved for stage: {stage}")

    def load_stage(self, stage: str) -> dict[str, Any] | None:
        """
        Load checkpoint data for a stage.

        Args:
            stage: Stage name

        Returns:
            Stage data dict or None if not found
        """
        stage_path = self._get_stage_path(stage)

        if not stage_path.exists():
            return None

        with open(stage_path) as f:
            checkpoint_data = json.load(f)

        return checkpoint_data.get("data")

    def is_stage_complete(self, stage: str) -> bool:
        """Check if a stage has been completed."""
        return stage in self.metadata["completed_stages"]

    def get_resume_point(self) -> tuple[str | None, dict[str, Any] | None]:
        """
        Get the last completed stage and its data for resuming.

        Returns:
            Tuple of (stage_name, stage_data) or (None, None) if no checkpoints
        """
        completed = self.metadata["completed_stages"]

        if not completed:
            return None, None

        # Find the last completed stage in pipeline order
        last_stage = None
        for stage in PIPELINE_STAGES:
            if stage in completed:
                last_stage = stage

        if last_stage:
            data = self.load_stage(last_stage)
            return last_stage, data

        return None, None

    def get_next_stage(self) -> str | None:
        """
        Get the next stage to execute after resume.

        Returns:
            Next stage name or None if pipeline is complete
        """
        completed = set(self.metadata["completed_stages"])

        for stage in PIPELINE_STAGES:
            if stage not in completed:
                return stage

        return None  # All stages complete

    def clear(self) -> None:
        """Clear all checkpoints for this run."""
        # Remove stage files
        for stage in PIPELINE_STAGES:
            stage_path = self._get_stage_path(stage)
            if stage_path.exists():
                stage_path.unlink()

        # Remove metadata
        if self.metadata_path.exists():
            self.metadata_path.unlink()

        # Reset in-memory state
        self.metadata = {
            "run_id": self.run_id,
            "config_hash": self.config_hash,
            "created_at": datetime.now().isoformat(),
            "completed_stages": [],
            "stage_timestamps": {},
        }

        logger.info(f"Cleared checkpoints for run: {self.run_id}")

    def get_status(self) -> dict[str, Any]:
        """
        Get current checkpoint status.

        Returns:
            Status dict with completion info
        """
        completed = set(self.metadata["completed_stages"])
        pending = [s for s in PIPELINE_STAGES if s not in completed]

        return {
            "run_id": self.run_id,
            "completed_stages": list(completed),
            "pending_stages": pending,
            "progress": f"{len(completed)}/{len(PIPELINE_STAGES)}",
            "last_updated": self.metadata.get("last_updated"),
            "can_resume": len(completed) > 0 and len(pending) > 0,
        }


def get_config_hash(config: Any) -> str:
    """
    Generate a hash of the configuration for change detection.

    Args:
        config: Configuration object or dict

    Returns:
        MD5 hash string
    """
    if hasattr(config, "model_dump"):
        # Pydantic model
        config_dict = config.model_dump()
    elif hasattr(config, "dict"):
        # Pydantic v1
        config_dict = config.dict()
    elif isinstance(config, dict):
        config_dict = config
    else:
        config_dict = str(config)

    config_str = json.dumps(config_dict, sort_keys=True, default=str)
    return hashlib.md5(config_str.encode()).hexdigest()[:12]


def find_latest_checkpoint(output_dir: str) -> PipelineCheckpoint | None:
    """
    Find the most recent checkpoint in the output directory.

    Args:
        output_dir: Directory containing checkpoints

    Returns:
        PipelineCheckpoint for latest run or None
    """
    checkpoint_dir = Path(output_dir) / ".checkpoints"

    if not checkpoint_dir.exists():
        return None

    # Find all metadata files
    metadata_files = list(checkpoint_dir.glob("*_metadata.json"))

    if not metadata_files:
        return None

    # Sort by modification time, newest first
    metadata_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)

    # Load the latest
    latest = metadata_files[0]
    run_id = latest.stem.replace("_metadata", "")

    return PipelineCheckpoint(output_dir=output_dir, run_id=run_id)

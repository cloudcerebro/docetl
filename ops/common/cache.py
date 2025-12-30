"""Caching system for PubMed API results.

This module provides a caching layer for PubMed search and fetch operations
to avoid redundant API calls when running pipelines with similar configurations.

Features:
- Query hash-based cache keys
- TTL (time-to-live) expiration
- File-based persistence
- Automatic cache invalidation

Usage:
    from ops.common.cache import PubMedCache

    cache = PubMedCache(cache_dir="./cache", ttl_hours=24)

    # Check if query result is cached
    if cache.has_search("telemedicine heart failure"):
        pmids = cache.get_search("telemedicine heart failure")
    else:
        pmids = search_pubmed(query)
        cache.set_search("telemedicine heart failure", pmids)
"""

import hashlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ops.common.logging import get_logger

logger = get_logger(__name__)


class PubMedCache:
    """Cache for PubMed API results."""

    def __init__(
        self,
        cache_dir: str = "./.pubmed_cache",
        ttl_hours: int = 24,
        enabled: bool = True,
    ):
        """
        Initialize PubMed cache.

        Args:
            cache_dir: Directory to store cache files
            ttl_hours: Cache time-to-live in hours (default 24)
            enabled: Whether caching is enabled
        """
        self.cache_dir = Path(cache_dir)
        self.ttl = timedelta(hours=ttl_hours)
        self.enabled = enabled

        if enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._search_dir = self.cache_dir / "search"
            self._fetch_dir = self.cache_dir / "fetch"
            self._search_dir.mkdir(exist_ok=True)
            self._fetch_dir.mkdir(exist_ok=True)

    def _hash_key(self, key: str) -> str:
        """Generate a hash for a cache key."""
        return hashlib.md5(key.encode()).hexdigest()

    def _is_expired(self, timestamp: str) -> bool:
        """Check if a cache entry has expired."""
        cached_time = datetime.fromisoformat(timestamp)
        return datetime.now() - cached_time > self.ttl

    def _read_cache_file(self, path: Path) -> dict[str, Any] | None:
        """Read and parse a cache file."""
        if not path.exists():
            return None

        try:
            with open(path) as f:
                data = json.load(f)

            # Check expiration
            if self._is_expired(data.get("timestamp", "1970-01-01")):
                path.unlink()  # Remove expired cache
                return None

            return data
        except (json.JSONDecodeError, OSError) as e:
            logger.warning(f"Failed to read cache file {path}: {e}")
            return None

    def _write_cache_file(self, path: Path, data: Any) -> None:
        """Write data to a cache file."""
        cache_entry = {
            "timestamp": datetime.now().isoformat(),
            "data": data,
        }
        try:
            with open(path, "w") as f:
                json.dump(cache_entry, f, indent=2, default=str)
        except OSError as e:
            logger.warning(f"Failed to write cache file {path}: {e}")

    # =========================================================================
    # Search Cache Methods
    # =========================================================================

    def get_search_key(self, query: str, max_results: int | None = None) -> str:
        """Generate a unique cache key for a search query."""
        key_parts = [query]
        if max_results:
            key_parts.append(f"max:{max_results}")
        return "|".join(key_parts)

    def has_search(self, query: str, max_results: int | None = None) -> bool:
        """Check if search results are cached."""
        if not self.enabled:
            return False

        key = self.get_search_key(query, max_results)
        hash_key = self._hash_key(key)
        cache_path = self._search_dir / f"{hash_key}.json"

        data = self._read_cache_file(cache_path)
        return data is not None

    def get_search(self, query: str, max_results: int | None = None) -> list[str] | None:
        """Get cached search results (PMIDs)."""
        if not self.enabled:
            return None

        key = self.get_search_key(query, max_results)
        hash_key = self._hash_key(key)
        cache_path = self._search_dir / f"{hash_key}.json"

        data = self._read_cache_file(cache_path)
        if data:
            logger.debug(f"Cache hit for search: {query[:50]}...")
            return data.get("data", {}).get("pmids", [])
        return None

    def set_search(
        self,
        query: str,
        pmids: list[str],
        max_results: int | None = None,
        total_count: int | None = None,
    ) -> None:
        """Cache search results."""
        if not self.enabled:
            return

        key = self.get_search_key(query, max_results)
        hash_key = self._hash_key(key)
        cache_path = self._search_dir / f"{hash_key}.json"

        self._write_cache_file(cache_path, {
            "query": query,
            "pmids": pmids,
            "total_count": total_count or len(pmids),
            "max_results": max_results,
        })
        logger.debug(f"Cached {len(pmids)} PMIDs for: {query[:50]}...")

    # =========================================================================
    # Fetch Cache Methods
    # =========================================================================

    def has_fetch(self, pmid: str) -> bool:
        """Check if document metadata is cached."""
        if not self.enabled:
            return False

        cache_path = self._fetch_dir / f"{pmid}.json"
        data = self._read_cache_file(cache_path)
        return data is not None

    def get_fetch(self, pmid: str) -> dict[str, Any] | None:
        """Get cached document metadata."""
        if not self.enabled:
            return None

        cache_path = self._fetch_dir / f"{pmid}.json"
        data = self._read_cache_file(cache_path)
        if data:
            logger.debug(f"Cache hit for PMID: {pmid}")
            return data.get("data")
        return None

    def set_fetch(self, pmid: str, document: dict[str, Any]) -> None:
        """Cache document metadata."""
        if not self.enabled:
            return

        cache_path = self._fetch_dir / f"{pmid}.json"
        self._write_cache_file(cache_path, document)
        logger.debug(f"Cached document for PMID: {pmid}")

    def get_fetch_batch(self, pmids: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
        """
        Get cached documents for a batch of PMIDs.

        Returns:
            Tuple of (cached_documents, missing_pmids)
        """
        if not self.enabled:
            return [], pmids

        cached = []
        missing = []

        for pmid in pmids:
            doc = self.get_fetch(pmid)
            if doc:
                cached.append(doc)
            else:
                missing.append(pmid)

        if cached:
            logger.info(f"Cache hit: {len(cached)}/{len(pmids)} documents")

        return cached, missing

    def set_fetch_batch(self, documents: list[dict[str, Any]]) -> None:
        """Cache multiple documents."""
        if not self.enabled:
            return

        for doc in documents:
            pmid = doc.get("pmid")
            if pmid:
                self.set_fetch(pmid, doc)

    # =========================================================================
    # Cache Management
    # =========================================================================

    def clear(self) -> int:
        """
        Clear all cached data.

        Returns:
            Number of cache files removed
        """
        count = 0
        for cache_file in self.cache_dir.rglob("*.json"):
            try:
                cache_file.unlink()
                count += 1
            except OSError:
                pass
        logger.info(f"Cleared {count} cache files")
        return count

    def clear_expired(self) -> int:
        """
        Clear only expired cache entries.

        Returns:
            Number of expired entries removed
        """
        count = 0
        for cache_file in self.cache_dir.rglob("*.json"):
            try:
                with open(cache_file) as f:
                    data = json.load(f)
                if self._is_expired(data.get("timestamp", "1970-01-01")):
                    cache_file.unlink()
                    count += 1
            except (json.JSONDecodeError, OSError):
                pass
        if count:
            logger.info(f"Cleared {count} expired cache entries")
        return count

    def get_stats(self) -> dict[str, Any]:
        """
        Get cache statistics.

        Returns:
            Dict with cache statistics
        """
        search_files = list(self._search_dir.glob("*.json")) if self._search_dir.exists() else []
        fetch_files = list(self._fetch_dir.glob("*.json")) if self._fetch_dir.exists() else []

        total_size = sum(f.stat().st_size for f in search_files + fetch_files)

        return {
            "enabled": self.enabled,
            "cache_dir": str(self.cache_dir),
            "ttl_hours": self.ttl.total_seconds() / 3600,
            "search_entries": len(search_files),
            "fetch_entries": len(fetch_files),
            "total_entries": len(search_files) + len(fetch_files),
            "total_size_mb": round(total_size / (1024 * 1024), 2),
        }


# Global cache instance (can be configured at module level)
_global_cache: PubMedCache | None = None


def get_cache(
    cache_dir: str = "./.pubmed_cache",
    ttl_hours: int = 24,
    enabled: bool = True,
) -> PubMedCache:
    """
    Get or create the global PubMed cache instance.

    Args:
        cache_dir: Directory for cache files
        ttl_hours: Cache TTL in hours
        enabled: Whether caching is enabled

    Returns:
        PubMedCache instance
    """
    global _global_cache
    if _global_cache is None:
        _global_cache = PubMedCache(
            cache_dir=cache_dir,
            ttl_hours=ttl_hours,
            enabled=enabled,
        )
    return _global_cache


def set_cache(cache: PubMedCache | None) -> None:
    """Set the global cache instance."""
    global _global_cache
    _global_cache = cache

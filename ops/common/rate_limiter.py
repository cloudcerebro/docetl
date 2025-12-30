"""Rate limiting utilities using pyrate-limiter.

This module provides rate limiters for external APIs:
- NCBI/PubMed: 3 requests/second without API key, 10 with key
- OpenAI: Configurable based on tier

Uses pyrate-limiter (already a DocETL dependency) for robust rate limiting
with proper backoff and bucket management.
"""

import time
from functools import wraps
from typing import Callable, TypeVar, ParamSpec

from pyrate_limiter import Duration, Rate, Limiter, BucketFullException

from ops.common.logging import get_logger

logger = get_logger(__name__)

P = ParamSpec("P")
R = TypeVar("R")


class RateLimiter:
    """
    A rate limiter wrapper around pyrate-limiter.

    Provides both blocking and decorator-based rate limiting.
    """

    def __init__(
        self,
        requests_per_second: float,
        name: str = "default",
        max_delay: float = 60.0,
    ):
        """
        Initialize a rate limiter.

        Args:
            requests_per_second: Maximum requests allowed per second.
            name: A name for this limiter (for logging).
            max_delay: Maximum time to wait when rate limited (seconds).
        """
        self.name = name
        self.requests_per_second = requests_per_second
        self.max_delay = max_delay

        # Create the rate and limiter
        # pyrate-limiter uses milliseconds for duration
        rate = Rate(
            limit=int(requests_per_second * 10),  # Allow burst of 10 seconds worth
            interval=Duration.SECOND * 10,
        )
        self._limiter = Limiter(rate)
        self._item_name = f"{name}_request"

    def acquire(self) -> None:
        """
        Acquire a rate limit slot, blocking if necessary.

        Raises:
            TimeoutError: If unable to acquire within max_delay.
        """
        start_time = time.monotonic()

        while True:
            try:
                self._limiter.try_acquire(self._item_name)
                return
            except BucketFullException as e:
                elapsed = time.monotonic() - start_time
                if elapsed >= self.max_delay:
                    raise TimeoutError(
                        f"Rate limiter '{self.name}' timed out after {self.max_delay}s"
                    ) from e

                # Wait for the suggested delay
                delay = min(e.meta_info.get("remaining_time", 0.1), 1.0)
                logger.debug(
                    "Rate limited (%s), waiting %.2fs...", self.name, delay
                )
                time.sleep(delay)

    def __call__(self, func: Callable[P, R]) -> Callable[P, R]:
        """
        Decorator to rate-limit a function.

        Example:
            @ncbi_rate_limiter
            def fetch_pubmed(pmid: str) -> dict:
                ...
        """
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            self.acquire()
            return func(*args, **kwargs)

        return wrapper


# Pre-configured rate limiters for common APIs

def create_ncbi_rate_limiter(has_api_key: bool = False) -> RateLimiter:
    """
    Create a rate limiter for NCBI E-utilities.

    Args:
        has_api_key: Whether an NCBI API key is being used.
            - Without key: 3 requests/second
            - With key: 10 requests/second

    Returns:
        A configured RateLimiter instance.
    """
    rate = 10.0 if has_api_key else 3.0
    return RateLimiter(
        requests_per_second=rate,
        name="ncbi",
        max_delay=30.0,
    )


def create_openai_rate_limiter(
    requests_per_minute: int = 500,
) -> RateLimiter:
    """
    Create a rate limiter for OpenAI API.

    Args:
        requests_per_minute: Rate limit based on your OpenAI tier.
            - Tier 1: 500 RPM
            - Tier 2: 5000 RPM
            - Tier 3+: Higher

    Returns:
        A configured RateLimiter instance.
    """
    return RateLimiter(
        requests_per_second=requests_per_minute / 60.0,
        name="openai",
        max_delay=60.0,
    )


# Default instances (can be overridden)
ncbi_rate_limiter = create_ncbi_rate_limiter(has_api_key=False)
openai_rate_limiter = create_openai_rate_limiter(requests_per_minute=500)


def with_retry(
    max_retries: int = 3,
    backoff_factor: float = 2.0,
    exceptions: tuple = (Exception,),
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """
    Decorator to add retry logic with exponential backoff.

    Args:
        max_retries: Maximum number of retry attempts.
        backoff_factor: Multiplier for exponential backoff.
        exceptions: Tuple of exceptions to catch and retry on.

    Example:
        @with_retry(max_retries=3, exceptions=(requests.RequestException,))
        def fetch_data(url: str) -> dict:
            ...
    """
    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            last_exception = None

            for attempt in range(max_retries):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt < max_retries - 1:
                        delay = backoff_factor ** attempt
                        logger.warning(
                            "Attempt %d/%d failed for %s: %s. Retrying in %.1fs...",
                            attempt + 1,
                            max_retries,
                            func.__name__,
                            str(e),
                            delay,
                        )
                        time.sleep(delay)
                    else:
                        logger.error(
                            "All %d attempts failed for %s: %s",
                            max_retries,
                            func.__name__,
                            str(e),
                        )

            raise last_exception  # type: ignore

        return wrapper

    return decorator

"""Limits for a single orchestration request."""

import os


def max_parallel_resources():
    try:
        value = int(os.getenv("MAX_PARALLEL_RESOURCES", "5"))
    except ValueError as exc:
        raise ValueError(
            "MAX_PARALLEL_RESOURCES must be an integer from 1 to 5"
        ) from exc
    if not 1 <= value <= 5:
        raise ValueError("MAX_PARALLEL_RESOURCES must be an integer from 1 to 5")
    return value

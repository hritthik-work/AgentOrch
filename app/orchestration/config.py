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


def research_threshold(name, default):
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError as exc:
        raise ValueError(f"{name} must be between 0 and 1") from exc
    if not 0 <= value <= 1:
        raise ValueError(f"{name} must be between 0 and 1")
    return value


def minimum_research_sources():
    try:
        value = int(os.getenv("RESEARCH_MIN_SOURCES", "2"))
    except ValueError as exc:
        raise ValueError("RESEARCH_MIN_SOURCES must be an integer from 1 to 5") from exc
    if not 1 <= value <= 5:
        raise ValueError("RESEARCH_MIN_SOURCES must be an integer from 1 to 5")
    return min(value, max_parallel_resources())

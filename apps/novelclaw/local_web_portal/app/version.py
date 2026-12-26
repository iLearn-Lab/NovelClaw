"""NovelClaw runtime identity and API contract metadata.

Keep the product version in one small, dependency-free module so health checks,
agent integrations, support bundles, and deployment tooling can report the same
release identity without importing the application startup path.
"""

from __future__ import annotations

import os
import platform
from typing import Any


PRODUCT_NAME = "NovelClaw"
PRODUCT_VERSION = "2.1.0"
API_VERSION = "v1"

# These names describe stable surfaces that an integration can discover before
# it decides which optional endpoint or capability to use.
CAPABILITIES = (
    "story-generation",
    "manuscript-editing",
    "memory-banks",
    "captain-fleet",
    "fast-routing",
    "auditable-events",
    "request-tracing",
    "readiness-probe",
)


def runtime_metadata() -> dict[str, Any]:
    """Return JSON-safe runtime identity for health and version endpoints."""

    return {
        "product": PRODUCT_NAME,
        "version": PRODUCT_VERSION,
        "api_version": API_VERSION,
        "release_channel": os.getenv("NOVELCLAW_RELEASE_CHANNEL", "stable").strip() or "stable",
        "capabilities": list(CAPABILITIES),
        "build": {
            "commit": os.getenv("NOVELCLAW_BUILD_COMMIT", "").strip() or None,
            "python": platform.python_version(),
        },
    }


__all__ = [
    "API_VERSION",
    "CAPABILITIES",
    "PRODUCT_NAME",
    "PRODUCT_VERSION",
    "runtime_metadata",
]

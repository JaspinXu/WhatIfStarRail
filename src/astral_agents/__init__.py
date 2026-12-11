"""WhatIfStarRail · 星铁如果说 (legacy astral_agents import namespace)."""

import os

# Before anything imports numpy: its OpenBLAS reserves a buffer for every hardware thread on
# import, about 620 MB of committed memory on a 20-thread CPU, for matrix maths this program
# does not do (OCR runs in onnxruntime, single-threaded). One thread: the overlay's private
# memory 767 -> 156 MB, OCR speed unchanged. A value the player set still wins.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

from astral_agents.domain.models import ENGINE_VERSION  # noqa: E402

__all__ = ["ENGINE_VERSION"]
__version__ = "0.11.1"  # keep in step with pyproject.toml (test_version_matches_pyproject)

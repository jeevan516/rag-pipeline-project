"""Shared fixtures. Tests use the hashing embedder so they never download or load a model (CI is offline)."""

import pytest

from src.cli import build_index
from src.embeddings import HashEmbedder


@pytest.fixture(scope="session")
def index():
    return build_index(HashEmbedder())

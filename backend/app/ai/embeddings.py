from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class CodeChunk:
    file_path: str
    start_line: int
    end_line: int
    content: str
    language: str | None

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.content.encode()).hexdigest()


class MockEmbeddingProvider:
    def __init__(self, dimensions: int = 384) -> None:
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode()).digest()
        return [
            ((digest[index % len(digest)] / 255.0) * 2.0 - 1.0) for index in range(self.dimensions)
        ]


class OllamaEmbeddingProvider:
    def __init__(self, base_url: str, model: str, dimensions: int = 384) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dimensions = dimensions

    async def embed(self, text: str) -> list[float]:
        import httpx

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model, "input": text},
            )
            response.raise_for_status()
            payload = response.json()
        embeddings = payload.get("embeddings")
        if not isinstance(embeddings, list) or not embeddings:
            vector = payload.get("embedding")
        else:
            vector = embeddings[0]
        if not isinstance(vector, list):
            return MockEmbeddingProvider(self.dimensions).embed(text)
        values = [float(value) for value in vector]
        if len(values) != self.dimensions:
            return MockEmbeddingProvider(self.dimensions).embed(text)
        return values


def chunk_code(
    file_path: str,
    content: str,
    language: str | None = None,
    max_lines: int = 100,
) -> list[CodeChunk]:
    lines = content.splitlines()
    if not lines:
        return []
    chunks: list[CodeChunk] = []
    for start in range(0, len(lines), max_lines):
        selected = lines[start : start + max_lines]
        chunks.append(
            CodeChunk(file_path, start + 1, start + len(selected), "\n".join(selected), language)
        )
    return chunks

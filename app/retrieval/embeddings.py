from functools import cached_property
from typing import Protocol

import numpy as np
from langchain_core.embeddings import Embeddings


class RetrievalEmbeddings(Protocol):
    model_id: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbeddings(Embeddings):
    """The pinned local BGE model used for textbook and upload retrieval."""

    model_name = "BAAI/bge-small-en-v1.5"
    revision = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    model_id = f"{model_name}@{revision}:window-mean-v1"

    @cached_property
    def _model(self):
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(
            self.model_name, revision=self.revision, device="cpu",
            model_kwargs={"use_safetensors": True},
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._model
        tokenizer = model.tokenizer
        budget = min(450, model.max_seq_length - tokenizer.num_special_tokens_to_add(pair=False))
        step = budget - min(50, budget // 5)
        sections = []
        boundaries = [0]
        for text in texts:
            offsets = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True, verbose=False)
            spans = offsets["offset_mapping"]
            if len(spans) <= budget:
                sections.append(text)
            else:
                for start in range(0, len(spans), step):
                    stop = min(start + budget, len(spans))
                    sections.append(text[spans[start][0]:spans[stop - 1][1]])
                    if stop == len(spans):
                        break
            boundaries.append(len(sections))
        vectors = model.encode(sections, normalize_embeddings=True, show_progress_bar=False)
        return [np.mean(vectors[start:stop], axis=0).tolist() for start, stop in zip(boundaries, boundaries[1:])]

    def embed_query(self, text: str) -> list[float]:
        prefix = "Represent this sentence for searching relevant passages: "
        return self._model.encode(prefix + text, show_progress_bar=False).tolist()

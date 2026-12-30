"""Vectors of 384 numbers, made on this machine. No key and no cost."""

from collections.abc import Sequence
from functools import cache
from typing import Any

import numpy as np
from numpy.typing import NDArray

MODEL = "intfloat/multilingual-e5-small"
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
MAX_TOKENS = 512
PAD = 1  # the id of its padding mark


@cache
def _load() -> tuple[Any, Any]:
    import onnxruntime
    from huggingface_hub import hf_hub_download
    from tokenizers import Tokenizer, Truncation

    model = hf_hub_download(MODEL, "onnx/model.onnx", revision=REVISION)
    tokenizer = Tokenizer.from_file(hf_hub_download(MODEL, "onnx/tokenizer.json", revision=REVISION))
    tokenizer.truncation = Truncation(MAX_TOKENS)
    return onnxruntime.InferenceSession(model, providers=["CPUExecutionProvider"]), tokenizer.compile()


def _embed(texts: Sequence[str]) -> NDArray[np.float32]:
    session, tokenizer = _load()
    wanted = {i.name for i in session.get_inputs()}
    rows = []
    for at in range(0, len(texts), 16):
        batch = tokenizer.encode_batch(list(texts[at : at + 16]))
        longest = max(len(b.ids) for b in batch)
        ids = np.full((len(batch), longest), PAD, dtype=np.int64)
        mask = np.zeros_like(ids)
        for row, encoded in enumerate(batch):
            ids[row, : len(encoded.ids)] = encoded.ids
            mask[row, : len(encoded.ids)] = 1
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        states = session.run(None, {k: v for k, v in feed.items() if k in wanted})[0]
        mean = (states * mask[..., None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        rows.append(mean / np.linalg.norm(mean, axis=1, keepdims=True))
    return np.concatenate(rows).astype(np.float32)


# The model was trained with these two words in front, so they are needed.
def of_passages(texts: Sequence[str]) -> NDArray[np.float32]:
    return _embed([f"passage: {t}" for t in texts])


def of_query(text: str) -> NDArray[np.float32]:
    row: NDArray[np.float32] = _embed([f"query: {text}"])[0]
    return row


def as_sql(vector: NDArray[np.float32]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"

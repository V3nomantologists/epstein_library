"""
Chunking utilities for document ingestion and embedding.
"""
from typing import List, Union


def tokenize_text(text: str, use_tiktoken_model: str | None = None) -> List[Union[int, str]]:
    """Return list of token ids or tokens. Prefer tiktoken if available, else fallback to whitespace tokens."""
    try:
        if use_tiktoken_model is not None:
            import tiktoken
            enc = tiktoken.encoding_for_model(use_tiktoken_model)
            toks = enc.encode(text)
            return toks
    except Exception:
        pass
    # Fallback: return words (approximate)
    return text.split()


def detokenize(tokens: List[Union[int, str]]) -> str:
    if not tokens:
        return ''
    if isinstance(tokens[0], int):
        try:
            import tiktoken
            enc = tiktoken.get_encoding('gpt2')
            return enc.decode(tokens)
        except Exception:
            return ' '.join(str(t) for t in tokens)
    else:
        return ' '.join(tokens)


def chunk_tokens(tokens: List[Union[int, str]], chunk_size: int, overlap: int) -> List[List[Union[int, str]]]:
    stepsize = max(1, chunk_size - overlap)
    chunks = []
    for i in range(0, len(tokens), stepsize):
        chunk = tokens[i:i+chunk_size]
        if not chunk:
            break
        chunks.append(chunk)
        if i + chunk_size >= len(tokens):
            break
    return chunks

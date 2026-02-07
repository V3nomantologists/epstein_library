from typing import List

from core import chunking as core_chunking


def chunk_text(text: str, chunk_size: int, overlap: int) -> List[str]:
    """Chunk text into overlapping windows using existing token utilities.

    This is a thin wrapper around core.chunking so we reuse existing,
    tested logic while keeping the new batch pipeline isolated under utils/.
    """
    tokens = core_chunking.tokenize_text(text)
    token_chunks = core_chunking.chunk_tokens(tokens, chunk_size=chunk_size, overlap=overlap)
    return [core_chunking.detokenize(c) for c in token_chunks]

"""Load the tokenizer on first use."""
from functools import lru_cache
import tiktoken


@lru_cache(maxsize=1)
def _encoding():
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text):
    return len(_encoding().encode(text))

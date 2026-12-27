"""Bound background evidence before sending it to a model."""


def bound_evidence(text, context_tokens=16324, output_tokens=1024, instruction_tokens=2048):
    # UTF-8 bytes provide a conservative limit across tokenizers. Leave room
    # for instructions, output and the model's chat template.
    limit = max(0, context_tokens - output_tokens - instruction_tokens - 256)
    return text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")

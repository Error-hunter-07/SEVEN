"""Tool outcomes remain machine-readable in both model protocols."""

import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ToolResult:
    status: str
    message: str
    data: object = None
    error_code: str | None = None
    retryable: bool = False
    record_id: str | None = None
    truncated: bool = False
    # Defaults preserve old journal records on recovery.
    execution_id: str | None = None
    duration_ms: int | None = None

    def encode(self):
        payload = asdict(self)
        text = json.dumps(payload, default=str, ensure_ascii=False)
        if len(text) > 2000:
            payload["truncated"] = True
            for key in ("message", "record_id", "error_code", "status"):
                if payload[key]:
                    payload[key] = str(payload[key])[:72]

            # Shorten free text before dropping whole rows. Never clip identifiers,
            # URLs or filenames into new, potentially actionable targets.
            def shorten(value, width):
                if isinstance(value, dict):
                    return {
                        key: (
                            item[:width]
                            if isinstance(item, str)
                            and key
                            in {
                                "text",
                                "body",
                                "message",
                                "extract",
                                "description",
                                "untrusted_external_data",
                            }
                            else shorten(item, width)
                        )
                        for key, item in value.items()
                    }
                if isinstance(value, (list, tuple)):
                    return [shorten(item, width) for item in value]
                return value

            for width in (1200, 512, 256, 128, 64, 32, 12, 0):
                payload["data"] = (
                    self.data[:width]
                    if isinstance(self.data, str)
                    else shorten(self.data, width)
                )
                text = json.dumps(payload, default=str, ensure_ascii=False)
                if len(text) <= 2000:
                    return text
            data = payload["data"]
            while len(text) > 2000 and isinstance(data, (list, dict)) and data:
                if isinstance(data, list):
                    data.pop()
                else:
                    data.popitem()
                text = json.dumps(payload, default=str, ensure_ascii=False)
            if len(text) > 2000:
                payload["data"] = None
                text = json.dumps(payload, default=str, ensure_ascii=False)
        return text


def failure(code, message, retryable=False):
    return ToolResult("failed", message[:300], error_code=code, retryable=retryable)

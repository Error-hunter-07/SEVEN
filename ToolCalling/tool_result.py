"""Tool outcomes remain machine-readable in both model protocols."""
from dataclasses import asdict, dataclass
import json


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
            if isinstance(self.data,list):
                for width in (128,64,32,12,0):
                    payload["data"] = [{k:(v[:width] if isinstance(v,str) and k not in ("id","state","kind") else v)
                                       for k,v in row.items()} if isinstance(row,dict) else row for row in self.data]
                    if len(json.dumps(payload,default=str,ensure_ascii=False))<=2000:
                        return json.dumps(payload,default=str,ensure_ascii=False)
                while payload["data"] and len(json.dumps(payload,default=str,ensure_ascii=False))>2000:
                    payload["data"].pop()
                return json.dumps(payload,default=str,ensure_ascii=False)
            payload["data"] = str(self.data)[:1400]
            while len(json.dumps(payload, ensure_ascii=False)) > 2000 and payload["data"]:
                payload["data"] = payload["data"][:-100]
            text = json.dumps(payload, ensure_ascii=False)
        return text


def failure(code, message, retryable=False):
    return ToolResult("failed", message[:300], error_code=code, retryable=retryable)

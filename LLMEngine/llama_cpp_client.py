"""Translate the local OpenAI-compatible HTTP protocol into model results."""
import requests

from .completion_client import CompletionClient, CompletionError, CompletionResult, CompletionTimeout
from .request_scheduler import request_slot


class LlamaCppClient:
    def complete(self, payload: dict, *, role: str = "main",
                 timeout: float = 120.0, on_preview=None) -> CompletionResult:
        try:
            with request_slot(payload, role) as (url, body):
                from GlobalHelpers.token_counter import validate_payload
                validate_payload(body, "background" if ":8082/" in url else "main")
                # Keep the scheduler slot until the stream finishes or closes.
                if on_preview is not None:
                    from .chat_stream import collect
                    with requests.post(url, json={**body, "stream": True},
                                       stream=True, timeout=timeout) as response:
                        response.raise_for_status()
                        data = collect(response, on_preview)
                else:
                    response = requests.post(url, json=body, timeout=timeout)
                    response.raise_for_status()
                    data = response.json()
            choice = data["choices"][0]
            message = choice["message"]
            content = message.get("content") or ""
            from .chat_stream import _HIDDEN
            if isinstance(content,str):
                content = _HIDDEN.sub("", content)
            calls = message.get("tool_calls") or []
            if not isinstance(content, str) or not isinstance(calls, list):
                raise ValueError("Invalid completion fields")
            for call in calls:
                if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                    raise ValueError("Malformed native tool call")
                if not isinstance(call["function"].get("name"), str) or not call["function"]["name"]:
                    raise ValueError("Missing tool name")
            return CompletionResult(content, calls, choice.get("finish_reason"), data.get("usage") or {})
        except requests.Timeout as error:
            raise CompletionTimeout() from error
        except requests.RequestException as error:
            status = error.response.status_code if error.response is not None else None
            retryable = status is None or status in (408, 429) or status >= 500
            raise CompletionError("Completion request failed", retryable=retryable) from error
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as error:
            raise CompletionError("Malformed completion response") from error


client: CompletionClient = LlamaCppClient()

"""Run the desktop-owned session until the parent closes its input pipe."""

import json
import os
import sys


def serve(application, commands, events):
    with application(require_chroma=True) as service:
        print("SEVEN_READY", file=events, flush=True)
        for line in commands:
            try:
                query = json.loads(line)
                if not isinstance(query, str) or not query.strip():
                    raise ValueError("Expected a message")
                result = service.ask_result(query)
                text = result.text or "No response returned."
                if result.status != "completed":
                    text = f"[{result.status}] {text}"
            except Exception:
                text = "SEVEN could not complete this turn. Check the application logs."
            print(json.dumps(text), file=events, flush=True)


def main():
    # Reserve the original pipe before importing noisy Python/native libraries.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="ascii") as events:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        from Runtime.application import application

        sys.stdin.reconfigure(encoding="utf-8")
        serve(application, sys.stdin, events)


if __name__ == "__main__":
    main()

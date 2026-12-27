"""Run the desktop-owned session until the parent closes its input pipe."""

import os
import sys


def serve(application, commands, events):
    with application(require_chroma=True):
        print("SEVEN_READY", file=events, flush=True)
        commands.readline()  # EOF also covers an unexpected parent exit.


def main():
    # Reserve the original pipe before importing noisy Python/native libraries.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="ascii") as events:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        from Runtime.application import application

        serve(application, sys.stdin, events)


if __name__ == "__main__":
    main()

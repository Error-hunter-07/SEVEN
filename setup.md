# SEVEN — Setup

## Background routing and tests

When no background model path is configured, background requests use the main
model and its request lock. Chat can wait for background work. A configured
background server that fails to start does not automatically fall back.

Reflection starts with the application. Completed five-turn summaries schedule
reflection jobs, and sessions with at least two turns schedule a final pass.

Run `python -m pytest -q -p no:cacheprovider` from the project root. Tests use
temporary SQLite storage and a Chroma stub. Live model and embedding
integration require separate verification. GitHub Actions runs tests on pushes
and pull requests.

## Requirements

- Python 3.13+ (developed on 3.13.5)
- llama.cpp `llama-server` binary — download from https://github.com/ggerganov/llama.cpp/releases
- A GGUF model file (main chat model + optional smaller background model)

---

## 1. Create a virtual environment

```bash
# From the project root (Seven/)
python -m venv .venv
```

Activate it:

```bash
# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate
```

You should see `(.venv)` in your prompt. **Always activate the venv before running or installing anything.**

---

## 2. Install dependencies

```bash
pip install -r requirements.txt
```

Embedding downloads require explicit opt-in. Set `SEVEN_ALLOW_MODEL_DOWNLOAD=1`
for the initial model download and return it to `0` afterward. Chat token counts
come from the running llama.cpp server. When tokenization is unavailable SEVEN
uses a conservative UTF-8 byte count. This may reduce available context.

---

## 3. Configure `.env`

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

Required fields:

```env
# Main chat model (GPU-accelored)
LLM_MODEL=your-model-name
LLM_MODEL_PATH=C:/path/to/model.gguf
LLM_CLI_PATH=C:/path/to/llama-server.exe
MMPROJ_PATH=

# ChromaDB persistence
DEFAULT_PERSIST_DIR=./data/chroma
DEFAULT_EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2

# SQLite (embedded — these fields exist for compatibility, any value works)
DB_USER=ignored
DB_PASSWORD=ignored
DB_NAME=ignored

# Background mini-LLM (optional — for semantic extraction + summarization)
# A smaller CPU-only model that runs alongside the main GPU model.
# If not set, background work falls back to the main model.
BACKGROUND_LLM_MODEL_PATH=C:/path/to/small-model.gguf
BACKGROUND_LLM_MODEL=your-background-model-name
# BACKGROUND_LLM_CLI_PATH=C:/path/to/llama-server.exe  # only if different binary
```

### Background model (optional)

The background model is a smaller, CPU-only LLM that handles:
- Semantic memory extraction (five eligible turns or a flush)
- Episodic/chunk summarization (every 5 turns)
- Reflection generation (every 5 turns + session end)

This lets background work run **concurrently** with the main chat turn instead of queuing behind it. If not configured, all background work uses the main GPU model (slower, blocks chat turns).

Recommended: a 1-3B parameter GGUF quantized model with `gpu_layers=0` (CPU-only).

---

## 4. Run

```bash
python -m LLMEngine.cli
```

### CLI commands

| Command | Description |
|---------|-------------|
| `/jobs` | Inspect dead-letter job IDs, attempts and error types |
| `/jobs retry ID` | Requeue a failed job after correcting its cause |
| `/resume [ID]` | Inspect an interrupted persistent action, including from previous CLI sessions |
| `/stop` | Flush pending work, write episodic memory, exit |
| `/sleep` | Run KG sleep pipeline (up to 20 sessions) |
| `/sleep N` | Run KG sleep pipeline for up to N sessions |
| `/sleep status` | Show how many sessions are pending in the queue |

---

## 5. First run behavior

On the first startup:
1. The embedding model loads from cache or downloads when explicitly enabled
2. The SQLite database initializes at `data/seven_local.db`
3. ChromaDB initializes at `data/chroma/`
4. The main LLM server starts and blocks until ready
5. A configured background server passes readiness before queued work starts
6. Background workers (extraction, chunk summary, reflection) start

Embedding initialization loads the local cache by default. For the first download, set `SEVEN_ALLOW_MODEL_DOWNLOAD=1` explicitly, then return it to 0 for offline use.

---

## venv notes

- The `.venv` folder belongs in the project root and is already in `.gitignore` (or should be — never commit it)
- If you see `ModuleNotFoundError` after pulling new code, re-run `pip install -r requirements.txt` inside the activated venv
- If you ever need a clean slate: delete `.venv` and repeat steps 1–2
- Do **not** use `pip install` outside the venv — it installs into your system Python and will conflict with other projects


## Embeddings and logging

The embedding model is loaded from the local cache by default. Set
`SEVEN_ALLOW_MODEL_DOWNLOAD=1` to permit an initial download. Set
`SEVEN_LOG_MODE=production` to suppress free-form diagnostic messages and
exception details. Development mode retains detailed logs and should be
used with care when conversations contain personal information.


## Upgrading from the original turn schema

Back up the SQLite and Chroma stores together while SEVEN is closed. Startup adds
a nullable turn ID and a unique index to the existing turn table. Existing rows keep
their original session and turn numbers. A separate SQLite journal tracks semantic
writes. Startup retries incomplete operations without rewriting historical versions.
It does not repair pre-existing conflicting memories automatically.

Only one application can own a SQLite data directory at a time. A failed chunk can
be reconstructed from saved turn rows. Failed extraction retains the session until
its job is resolved. After requeueing a failed extraction, a later startup can
finish the deferred recovery. Project reflections stay within the originating
session until the application has explicit project identities.

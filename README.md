# SEVEN

SEVEN is a locally-run AI assistant with a six-layer cognitive memory architecture that persists knowledge across sessions. Inference runs on your hardware. An initial embedding download is available only when explicitly enabled. Built on llama.cpp for inference and ChromaDB + SQLite for storage.

![SEVEN system overview](Docs/SystemOverview.png)

[Browse all architecture diagrams](Docs/README.md)

---

## What it does

SEVEN is not a chat wrapper. It is a full agent loop with persistent memory that learns about you over time. Every conversation is automatically distilled into durable facts, session summaries, and structured relationships — all without manual intervention.

The assistant remembers who you are, what you've discussed, what decisions were made, and why. It proactively uses this context on future turns without being asked.

---

## How it works

SEVEN uses a main model and can optionally start a separate background model:

- **Main model** (GPU-accelerated) — handles your conversation directly
- **Background model** (CPU-only, optional) — handles extraction, summarization and reflection. When unconfigured, background requests share the main model and its request lock.

Each turn retrieves relevant context, runs the bounded agent loop and persists the completed turn. Eligible turns extend a durable SQLite extraction batch. Five turns release the batch for background extraction. Chunk summaries and reflections are queued at five-turn boundaries. Shutdown flushes partial batches and attempts session finalization. The manual /sleep command processes the global knowledge graph queue.

---

## Memory architecture

The scratchpad and conversation history hold runtime state. SQLite stores working notes, reflections, active sessions, turn records, jobs and the global knowledge graph. Chroma stores semantic facts and episodic summaries.

![Memory classification](Docs/MemoryClassification.png)

The [memory guide](Docs/MemoryArchitecture.md) describes storage boundaries and lifecycle. The [session guide](Docs/SessionFlow.md) covers startup, recovery and shutdown. The [tool guide](Docs/ToolArchitecture.md) covers execution and results. See [optional Chromium setup](Docs/BrowserTools.md) for JavaScript-rendered pages.

---

## Features

### Memory system
- **Automatic fact extraction** — eligible turns are collected in durable five-turn batches for extraction
- **Deduplication** — similarity finds candidates; claim comparison handles duplicates, corrections and ambiguous reviews
- **Negation detection** — polarity and structured claim fields help distinguish corrections and independent facts
- **Decay and pruning** — memories lose importance over time and are pruned when the store grows too large (500 max, pruned to 400)
- **Episodic decay-by-summarization** — eligible batches of 20 summaries are consolidated at escalating 180-, 365- and 730-day thresholds

### Knowledge Graph
- **Entity extraction** — the manual /sleep pipeline uses the main model to extract entities from queued sessions
- **Entity resolution** — name, alias and keyword matching checks entity type before reusing a node
- **Relationship proposals** — the model proposes edges from the resolved graph context
- **Deterministic validation** — all proposed graph operations are validated before writing (no blind LLM writes)
- **Query service** — exact matches are prioritized and remaining candidates are ranked using Reciprocal Rank Fusion and graph priors
- **Audit trail** — every graph mutation is logged in an append-only table

### Self-improvement
- **Reflection worker** — produces behavioral directives every 5 turns (e.g. "be more concise about technical topics")
- **5-criteria scoring** — each directive is scored on scope, specificity, confidence, actionability, and novelty
- **Reflection consolidation** — at session end, an LLM pass judges which reflections to keep, delete, or promote to semantic memory
- **Cross-session persistence** — global directives can be reused across sessions; session directives remain scoped

### Crash recovery
- **Durable session markers** — active session markers and completed turns are persisted in SQLite
- **Rolling chunk summaries** — every 5 turns, the last 5 turns are summarized and stored
- **Full conversation backup** — raw messages are saved every turn as a last resort
- **Automatic recovery** — startup attempts recovery of stale sessions; pending chunk jobs can defer recovery

### Prompt engineering
- **Dynamic context injection** — semantic memory, episodic context, and reflections are assembled per-turn based on the current query
- **Deterministic episodic trigger** — regex patterns ("last time", "we discussed") automatically inject episodic context before the LLM sees the message
- **Token budget management** — configured context budget capped at 32,000 tokens before output and safety reserves
- **KV cache optimization** — system prompt is set once per session for llama-server prompt caching

### Dual-model architecture
- **Main model** — GPU-accelerated, handles conversation, tool calls, and knowledge graph pipeline
- **Background model** — CPU-only, handles memory extraction, summarization, and reflection generation
- **Independent locks** — separate configured servers have independent request locks; fallback shares the main lock
- **Graceful fallback** — if background model is not configured, all work falls back to the main model

---

## Tech stack

- **Inference**: llama.cpp (`llama-server` with `--parallel 1`)
- **Embeddings**: sentence-transformers (`all-MiniLM-L6-v2`)
- **Vector store**: ChromaDB (semantic + episodic memory)
- **Structured storage**: SQLite (working memory, active sessions, knowledge graph)
- **Language**: Python 3.13+

---

## Getting started

See [setup.md](setup.md) for installation and configuration.

```bash
python -m LLMEngine.cli
```

---

## Project structure

```
Seven/
├── LLMEngine/              Core LLM interaction (client, workers, history)
├── MemoryManagement/       All memory layers (short-term, working, episodic, semantic)
├── KnowledgeGraph/         Sleep pipeline + query service
├── SessionManager/         Session lifecycle + crash recovery
├── PromptBuilder/          Per-turn context assembly
├── Database/               SQLite + ChromaDB clients
├── Tools/                  LLM-facing tool bridges
├── ToolCalling/            Tool parsing, execution, registration
├── Runtime/                llama-server process management
├── GlobalHelpers/          Config, logging, token counting
├── data/                   SQLite DB + ChromaDB persistence
└── logs/                   Application + session logs
```

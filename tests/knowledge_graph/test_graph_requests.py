from types import SimpleNamespace


def test_graph_proposal_timeout_returns_none(monkeypatch):
    from KnowledgeGraph import operation_proposer as proposer
    from KnowledgeGraph.entity_resolver import ResolutionResult
    from KnowledgeGraph.subgraph_retriever import Subgraph

    entity = SimpleNamespace(type="Concept", heading="test")
    resolved = [ResolutionResult(entity, "node-1", True, "created", 1.0, "Node")]
    monkeypatch.setattr(
        proposer.completion_client,
        "complete",
        lambda *args, **kwargs: (_ for _ in ()).throw(proposer.CompletionTimeout()),
    )

    assert proposer.propose_operations(resolved, Subgraph(text=""), []) is None


def test_queue_status_reports_total_and_pending(monkeypatch):
    from KnowledgeGraph import memory_selector

    monkeypatch.setattr(memory_selector, "count_total", lambda: 12)
    monkeypatch.setattr(memory_selector, "count_pending", lambda: 4)

    assert memory_selector.get_queue_status() == (12, 4)

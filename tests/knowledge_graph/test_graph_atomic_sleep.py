"""Exercise the sleep pipeline against an isolated SQLite database."""
import uuid
from types import SimpleNamespace

import pytest


@pytest.fixture
def graph_session(monkeypatch):
    from Database.knowledge_graph import kg_sleep_queue_db_client
    from KnowledgeGraph import sleep_scheduler as sleep
    from KnowledgeGraph.entity_extractor import ExtractedEntity, ExtractionResult
    from KnowledgeGraph.operation_proposer import ProposedOperation

    sid = uuid.uuid4().hex
    names = ["Project " + sid, "Database " + sid]
    entities = [ExtractedEntity(name=n, type="Concept", heading="", confidence=0.9)
                for n in names]
    bundle = SimpleNamespace(session_id=sid, episodic_memory_id="episode-" + sid,
                             semantic_memory_ids=[], semantic_texts=[], episode_text=" ".join(names))
    assert kg_sleep_queue_db_client.enqueue_session(sid, bundle.episodic_memory_id)
    monkeypatch.setattr(sleep, "extract_entities_from_bundle",
                        lambda _: ExtractionResult(entities=entities, session_id=sid))

    def propose(resolved, *args):
        # The model sees IDs from the preview. The live commit must use
        # those same IDs, and the model call must be outside its write lock.
        return [ProposedOperation(op_type="insert_edge", source_id=resolved[0].node_id,
                                  target_id=resolved[1].node_id, relation="uses", confidence=0.9)]

    monkeypatch.setattr(sleep, "propose_operations", propose)
    return sleep, bundle, names


def test_graph_and_acknowledgement_commit_together(graph_session):
    from Database.knowledge_graph import kg_db_client as kg, kg_sleep_queue_db_client as queue

    sleep, bundle, names = graph_session
    report = sleep.SleepReport()
    assert sleep._process_bundle(bundle, report)
    nodes = [kg.get_node_by_name(name) for name in names]
    assert all(nodes)
    assert kg.get_edge_between(nodes[0]["id"], nodes[1]["id"], relation="uses")
    assert queue.get_session_entry(bundle.session_id)["processed_at"]
    assert report.nodes_created == 2
    assert report.edges_inserted == 1
    # A second worker seeing an already acknowledged session is a no-op.
    assert sleep._process_bundle(bundle, report)
    assert report.nodes_created == 2


def test_failed_ack_rolls_back_all_graph_writes(graph_session, monkeypatch):
    from Database.knowledge_graph import kg_db_client as kg, kg_sleep_queue_db_client as queue

    sleep, bundle, names = graph_session
    report = sleep.SleepReport()
    with monkeypatch.context() as failure:
        failure.setattr(sleep, "mark_processed", lambda _: False)
        with pytest.raises(RuntimeError, match="acknowledge"):
            sleep._process_bundle(bundle, report)
    # Nodes, edges, links and audit entries were written before the failed
    # acknowledgement. None should survive the outer rollback.
    assert all(kg.get_node_by_name(name) is None for name in names)
    assert queue.get_session_entry(bundle.session_id)["processed_at"] is None
    assert report.nodes_created == report.edges_inserted == report.memories_linked == 0
    assert sleep._process_bundle(bundle, report)


def test_swallowed_sql_error_aborts_transaction(graph_session, monkeypatch):
    from Database import local_db
    from Database.knowledge_graph import kg_db_client as kg, kg_sleep_queue_db_client as queue

    sleep, bundle, names = graph_session

    def fail_link(*args, **kwargs):
        try:
            local_db.get_connection().execute("INSERT INTO missing_table VALUES (1)")
        except Exception:
            pass
        return "pretend-success"

    monkeypatch.setattr(kg, "link_memory_to_node", fail_link)
    with pytest.raises(RuntimeError, match="rollback"):
        sleep._process_bundle(bundle, sleep.SleepReport())
    assert all(kg.get_node_by_name(name) is None for name in names)
    assert queue.get_session_entry(bundle.session_id)["processed_at"] is None


def test_failed_proposal_leaves_live_graph_untouched(graph_session, monkeypatch):
    from Database.knowledge_graph import kg_db_client as kg, kg_sleep_queue_db_client as queue

    sleep, bundle, names = graph_session
    # Preview nodes exist only in the snapshot if the model cannot plan.
    monkeypatch.setattr(sleep, "propose_operations", lambda *args: None)
    assert not sleep._process_bundle(bundle, sleep.SleepReport())
    assert all(kg.get_node_by_name(name) is None for name in names)
    assert queue.get_session_entry(bundle.session_id)["processed_at"] is None

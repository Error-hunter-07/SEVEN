from KnowledgeGraph.entity_extractor import _parse_response
from KnowledgeGraph.operation_proposer import _parse_response as parse_operations
from KnowledgeGraph.subgraph_retriever import _bfs
from Database.knowledge_graph import kg_db_client as kg
from GlobalHelpers.token_counter import count_tokens


def test_invalid_shapes_are_not_empty_success():
    for text in ('{}', '{"entities":[7],"candidate_relations":[]}'):
        assert _parse_response(text, "s", []) is None
    assert parse_operations('{"operations":[{}]}', None, set()) is None


def test_strict_graph_bound():
    ids = [kg.insert_node(f"Bound {i}") for i in range(8)]
    for target in ids[1:]:
        kg.insert_edge(ids[0], target, "uses")
    nodes, edges = _bfs(ids[:1], 1, 2)
    assert len(nodes) == 2
    assert all(e["target_id"] in nodes for e in edges)


def test_offline_special_tokens():
    assert count_tokens("<|endoftext|>") > 0

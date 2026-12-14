from tools.agent.memory import StructuredMemory


def test_find_by_source_returns_all_matching_records_in_insertion_order():
    memory = StructuredMemory()
    memory.add(record_type="answer", data={"n": 0}, evidence="tool_verified",
               source={"kind": "user"})
    first = memory.add(record_type="answer", data={"n": 1}, evidence="tool_verified",
                       source={"kind": "mcp", "tool": "read"})
    second = memory.add(record_type="answer", data={"n": 2}, evidence="calculated",
                        source={"kind": "mcp", "tool": "read"})
    memory.add(record_type="answer", data={"n": 3}, evidence="tool_verified",
               source={"kind": "mcp", "tool": "other"})

    assert memory.find_by_source(kind="mcp", tool="read") == [first, second]


def test_find_by_source_returns_empty_list_when_nothing_matches():
    memory = StructuredMemory()
    memory.add(record_type="answer", data=1, evidence="user_provided",
               source={"kind": "user"})

    assert memory.find_by_source(kind="mcp", tool="read") == []


def test_find_by_source_without_filters_returns_all_records():
    memory = StructuredMemory()
    first = memory.add(record_type="answer", data=1, evidence="user_provided")
    second = memory.add(record_type="answer", data=2, evidence="unknown")

    assert memory.find_by_source() == [first, second]

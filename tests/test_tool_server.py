import asyncio

from tools.server import server


def test_server_offers_the_tools_without_the_context_argument():
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    assert set(tools) == {
        "send_message",
        "set_followup",
        "create_schedule",
        "list_timers",
        "cancel_timer",
        "read_note",
        "write_note",
        "delete_note",
    }
    assert set(tools["set_followup"].input_schema["properties"]) == {"minutes", "note"}
    assert set(tools["write_note"].input_schema["properties"]) == {"name", "content", "summary"}

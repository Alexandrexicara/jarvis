from pathlib import Path
from browser_controller import BrowserController
from browser_agent_tools import BrowserAgentTools

def test_submit_requires_explicit_confirmation():
    tools = BrowserAgentTools(BrowserController(Path(".jarvis-test-browser-agent")))
    result = tools.submit(confirmed=False)
    assert result["success"] is False
    assert "confirmação explícita" in result["message"]

def test_tool_schemas_are_exposed():
    tools = BrowserAgentTools(BrowserController(Path(".jarvis-test-browser-agent")))
    names = {item["name"] for item in tools.tool_schemas()}
    assert {"browser_inspect_page", "browser_fill", "browser_submit"} <= names

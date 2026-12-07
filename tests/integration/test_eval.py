"""The run-GDScript escape hatch against a real Pixelorama started with it turned on.

Run on its own: `uv run pytest -m integration_eval -q`. The session sets the bridge's settings
file to {"allow_eval": true} for its launch and puts it back afterwards (conftest.bridge_eval).
The check that it is refused when off lives in test_session.py (the normal session).
"""

from typing import Any

import anyio
import pytest
from mcp import Client

from pixelorama_mcp import server
from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError

pytestmark = pytest.mark.integration_eval


def run(bridge: BridgeClient, code: str) -> dict[str, Any]:
    return bridge.call("debug.eval", {"code": code})


def test_hello_and_info_report_eval_enabled(bridge_eval):
    assert bridge_eval.hello_info["eval_enabled"] is True
    assert bridge_eval.call("app.info")["eval_enabled"] is True


def test_returns_a_value_as_text(bridge_eval):
    assert run(bridge_eval, "return 1 + 1")["result"] == "2"
    assert run(bridge_eval, 'var s = "pixel"\nreturn s.length()')["result"] == "5"
    assert run(bridge_eval, "pass")["result"] == "null"


def test_reads_the_running_app(bridge_eval):
    described = bridge_eval.call("project.describe")
    expected = f"Vector2i({described['width']}, {described['height']})"
    assert run(bridge_eval, "return Global.current_project.size")["result"] == expected


def test_a_snippet_may_await(bridge_eval):
    code = "var before = Engine.get_process_frames()\nawait Engine.get_main_loop().process_frame\nreturn Engine.get_process_frames() > before"
    assert run(bridge_eval, code)["result"] == "true"


@pytest.mark.parametrize("indent", ["\t", "    "])
def test_nested_blocks_indented_with_tabs_or_spaces(bridge_eval, indent):
    code = f"var total = 0\nfor i in 4:\n{indent}if i % 2 == 0:\n{indent}{indent}total += i\nreturn total"
    assert run(bridge_eval, code)["result"] == "2"


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("var a = 1\n\nvar b = 2\n\nreturn a + b", "3"),  # blank lines
        ("var n = 0\nfor i in 3:\n\tn += i\n\n\tn += 1\nreturn n", "6"),  # a blank line inside a block
        ("var a = [1,\n 2]\nvar t = 0\nfor x in a:\n\tt += x\nreturn t", "3"),  # space-led line, tab blocks
        ("var unused = 5", "null"),  # no return
        ("\tvar x = 4\n\treturn x", "4"),  # every line tab-indented
    ],
)
def test_snippet_shapes(bridge_eval, code, expected):
    assert run(bridge_eval, code)["result"] == expected


def test_a_syntax_error_is_bad_params_with_the_log_tail(bridge_eval):
    with pytest.raises(BridgeError) as error:
        run(bridge_eval, "return (1 +")
    assert error.value.code == "BAD_PARAMS"
    assert "did not compile" in error.value.message
    assert "Parse Error" in error.value.data["log_tail"]
    assert error.value.data["line_offset"] == 2
    assert run(bridge_eval, "return 3")["result"] == "3"  # the bridge carries on


@pytest.mark.parametrize("params", [{}, {"code": ""}, {"code": "   "}, {"code": 5}, {"code": "x" * 70000}])
def test_bad_code_parameters_are_refused(bridge_eval, params):
    with pytest.raises(BridgeError) as error:
        bridge_eval.call("debug.eval", params)
    assert error.value.code == "BAD_PARAMS"


def test_a_runtime_error_does_not_stop_the_bridge(bridge_eval):
    """Release builds carry on past a null member access; the call still answers."""
    result = run(bridge_eval, "var missing = null\nvar size = missing.size\nreturn [size, 7]")
    assert result["result"].endswith("7]")
    assert run(bridge_eval, "return 4")["result"] == "4"


def test_errors_logged_during_the_call_come_back_as_log(bridge_eval):
    result = run(bridge_eval, 'push_error("pytest probe error")\nreturn 1')
    assert result["result"] == "1"
    assert result["log"].startswith("ERROR: pytest probe error")
    assert "log" not in run(bridge_eval, "return 2")


def test_the_mcp_tool_end_to_end(bridge_eval):
    client = BridgeClient()

    async def scenario() -> Any:
        async with Client(server.create_app(client, allow_eval=True)) as mcp_client:
            return await mcp_client.call_tool("pixelorama_run_gdscript", {"code": "return 6 * 7"})

    try:
        result = anyio.run(scenario)
    finally:
        client.close()
    assert not result.is_error
    assert result.structured_content["result"] == "42"

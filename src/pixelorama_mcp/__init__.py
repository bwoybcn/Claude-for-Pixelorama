"""pixelorama-mcp: MCP server for the ClaudeBridge Pixelorama extension."""

from pixelorama_mcp.client import BridgeClient
from pixelorama_mcp.errors import BridgeError

__all__ = ["BridgeClient", "BridgeError", "__version__"]

# Kept equal to EXTENSION_VERSION in util.gd, extension.json and pyproject.toml (a unit test
# checks); pixelorama_status and doctor warn when the running extension reports another.
__version__ = "0.1.0"

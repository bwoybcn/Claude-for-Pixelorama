"""Console entry point for `pixelorama-mcp`: serve MCP over stdio."""

import sys

from pixelorama_mcp.server import main

if __name__ == "__main__":
    sys.exit(main())

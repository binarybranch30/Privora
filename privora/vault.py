"""Private document vault, served over MCP stdio to the gateway only.

The gateway asks for a registered path and the exact content hash it expects. The vault
returns the text only when both match, so a changed file cannot be sent under an old
classification decision.
"""
import argparse
import hashlib
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel

from .registry import MAX_VAULT_BYTES, vault_path


class VaultDocument(BaseModel):
    path: str
    sha1: str
    text: str


def vault_server(root):
    server = FastMCP("Privora vault")

    @server.tool()
    def get_document(path: str, sha1: str) -> VaultDocument:
        """Return a registered vault document if its content still matches the expected hash."""
        data = vault_path(root, path).read_bytes()
        if not data.strip() or len(data) > MAX_VAULT_BYTES or b"\x00" in data:
            raise ValueError("Document is empty, binary or too large")
        actual = hashlib.sha1(data).hexdigest()
        if actual != sha1:
            raise ValueError("Document changed since it was registered")
        return VaultDocument(path=path, sha1=actual, text=data.decode("utf-8"))

    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    args = parser.parse_args()
    root = Path(args.root)
    if not root.is_dir():
        raise SystemExit("Vault root not found")
    vault_server(root).run(transport="stdio")


if __name__ == "__main__":
    main()

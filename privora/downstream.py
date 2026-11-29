"""Receiving service process. One instance runs per provider, launched by the gateway over stdio.

It performs the provider's processing on content the gateway has already authorized and
records an independent receipt (request ID, bytes, input hash and result).
"""
import argparse
import hashlib
import re
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel
from sqlalchemy import insert, select

from . import processors
from .db import Receipt, sessions


class AnalysisReceipt(BaseModel):
    word_count: int
    request_id: str


class ProcessReceipt(BaseModel):
    request_id: str
    receiver: str
    processor: str
    byte_count: int
    input_sha256: str
    result: dict


def analyzer_server(db_factory, receiver=None, allowed_processors=None):
    server = FastMCP("Privora receiver")

    @server.tool()
    def analyze_content(content: str, request_id: UUID, record_byte_count: bool = False) -> AnalysisReceipt:
        """Record a transfer receipt and return a word count."""
        with db_factory.begin() as db:
            existing = db.scalar(select(Receipt.request_id).where(Receipt.request_id == str(request_id)))
            if existing is None:
                values = {"request_id": str(request_id),
                          "byte_count": len(content.encode("utf-8")) if record_byte_count else None}
                if receiver:
                    values["receiver"] = receiver
                db.execute(insert(Receipt.__table__).values(**values))
        return AnalysisReceipt(word_count=len(content.split()), request_id=str(request_id))

    @server.tool()
    def process(content: str, request_id: UUID, processor: str) -> ProcessReceipt:
        """Process authorized content and record the receipt. Repeating a request ID returns the stored receipt."""
        if allowed_processors is not None and processor not in allowed_processors:
            raise ValueError("This receiver does not offer that processor")
        data = content.encode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        with db_factory.begin() as db:
            existing = db.get(Receipt, str(request_id))
            if existing is not None and existing.result is not None:
                if existing.input_sha256 != digest:
                    raise ValueError("Request ID already used for different content")
                return ProcessReceipt(request_id=str(request_id), receiver=existing.receiver or "", processor=existing.processor or processor,
                                      byte_count=existing.byte_count or len(data), input_sha256=digest, result=existing.result)
            result = processors.run(processor, content)
            db.execute(insert(Receipt.__table__).values(
                request_id=str(request_id), receiver=receiver, byte_count=len(data),
                processor=processor, input_sha256=digest, result=result,
            ))
        return ProcessReceipt(request_id=str(request_id), receiver=receiver or "", processor=processor,
                              byte_count=len(data), input_sha256=digest, result=result)

    return server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("server", choices=["analyzer"])
    parser.add_argument("--receiver", required=True)
    parser.add_argument("--processors", default="")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,79}", args.receiver):
        raise SystemExit("Invalid receiver ID")
    allowed = {item for item in args.processors.split(",") if item} or None
    if allowed and allowed - set(processors.PROCESSORS):
        raise SystemExit("Unknown processor")
    analyzer_server(sessions(), args.receiver, allowed).run(transport="stdio")


if __name__ == "__main__":
    main()

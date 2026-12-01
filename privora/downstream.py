"""Receiving service process. One instance runs per provider, launched by the gateway over stdio.

It performs the provider's processing on content the gateway has already authorized and
records an independent receipt (request ID, bytes, input hash and result).
"""
import argparse
import hashlib
import os
import re
from uuid import UUID

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel
from sqlalchemy import insert, select

from . import processors
from .anthropic_receiver import DEFAULT_MODEL, AnthropicUnavailable, anthropic_process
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


def analyzer_server(db_factory, receiver=None, allowed_processors=None, remote=None):
    """`remote`, when set, is an async callable (content, processor) -> result that sends the work to the
    provider's real API. If it fails, the local processor does the work and the result says so."""
    server = FastMCP("Privora receiver")
    in_flight = set()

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
    async def process(content: str, request_id: UUID, processor: str) -> ProcessReceipt:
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
        # A stored receipt is returned above, and a request already in progress is refused, so a retried
        # request ID never reaches the provider twice.
        if str(request_id) in in_flight:
            raise ValueError("This request ID is already being processed")
        in_flight.add(str(request_id))
        try:
            result = await run(processor, content)
            with db_factory.begin() as db:
                db.execute(insert(Receipt.__table__).values(
                    request_id=str(request_id), receiver=receiver, byte_count=len(data),
                    processor=processor, input_sha256=digest, result=result,
                ))
        finally:
            in_flight.discard(str(request_id))
        return ProcessReceipt(request_id=str(request_id), receiver=receiver or "", processor=processor,
                              byte_count=len(data), input_sha256=digest, result=result)

    async def run(processor, content):
        if remote is None:
            return processors.run(processor, content)
        try:
            return await remote(content, processor)
        except AnthropicUnavailable as problem:
            reason = str(problem)
        except Exception as error:  # noqa: BLE001 - any API failure falls back to the local stand-in
            reason = f"unexpected error ({type(error).__name__})"
        return processors.run(processor, content) | {"handled_by": "LOCAL_FALLBACK", "fallback_reason": reason}

    return server


def anthropic_remote(key, model, transport=None):
    async def call(content, processor):
        return await anthropic_process(content, processor, key=key, model=model, transport=transport)
    return call


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("server", choices=["analyzer"])
    parser.add_argument("--receiver", required=True)
    parser.add_argument("--processors", default="")
    parser.add_argument("--remote", choices=["anthropic"], default=None)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,79}", args.receiver):
        raise SystemExit("Invalid receiver ID")
    allowed = {item for item in args.processors.split(",") if item} or None
    if allowed and allowed - set(processors.PROCESSORS):
        raise SystemExit("Unknown processor")
    remote = None
    if args.remote == "anthropic":
        # The key reaches this process only through its environment, set by the gateway from the workspace env file.
        remote = anthropic_remote(os.environ.get("ANTHROPIC_API_KEY", ""), os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL)
    analyzer_server(sessions(), args.receiver, allowed, remote=remote).run(transport="stdio")


if __name__ == "__main__":
    main()

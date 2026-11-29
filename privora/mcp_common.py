"""MCP helpers shared by the gateway, the protected queue and the downstream receivers."""
import sys
from contextlib import asynccontextmanager

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import BaseModel
from sqlalchemy import select

from .db import Service


class Analysis(BaseModel):
    request_id: str
    word_count: int


class ToolDecision(BaseModel):
    request_id: str
    decision: str
    reason: str
    classification: str | None
    policy_version: int | None
    delivery: str
    analysis: Analysis | None = None


async def invoke(session, name, arguments):
    result = await session.call_tool(name, arguments)
    if result.isError or result.structuredContent is None:
        raise RuntimeError("MCP downstream did not return a successful structured response")
    return result.structuredContent


@asynccontextmanager
async def subprocess_session(server, database_url, *, receiver=None):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "privora.downstream", server] + (["--receiver", receiver] if receiver else []),
        env={"DATABASE_URL": database_url},
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        yield session


def locked_service(db, service_id):
    return db.scalar(select(Service).where(Service.id == service_id).with_for_update())

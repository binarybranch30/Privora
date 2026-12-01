"""NOT VERIFIED. A LangGraph agent whose only tools are Privora's, through langchain-mcp-adapters.

    pip install langchain-mcp-adapters langgraph langchain-anthropic
    PRIVORA_TOKEN=<actor token> ANTHROPIC_API_KEY=... python langchain_privora.py

These packages are not Privora dependencies and were not installed when this was written.
"""
import asyncio
import os

from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent


async def main():
    client = MultiServerMCPClient({"privora": {
        "transport": "streamable_http", "url": os.environ.get("PRIVORA_MCP_URL", "http://127.0.0.1:8001/mcp/"),
        "headers": {"Authorization": f"Bearer {os.environ['PRIVORA_TOKEN']}"}}})
    tools = await client.get_tools()
    agent = create_react_agent("anthropic:claude-sonnet-5-5", tools)
    result = await agent.ainvoke({"messages": [("user", "List my Privora workflows, submit the first registered document of "
                                                        "the first one with client_task_id lc-1, and report its status.")]})
    print(result["messages"][-1].content)


if __name__ == "__main__":
    asyncio.run(main())

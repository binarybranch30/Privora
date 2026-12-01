"""NOT VERIFIED. An OpenAI Agents SDK agent using Privora as its MCP server (Streamable HTTP).

    pip install openai-agents
    PRIVORA_TOKEN=<actor token> OPENAI_API_KEY=... python openai_agents_privora.py

Not a Privora dependency; not installed or run when this was written.
"""
import asyncio
import os

from agents import Agent, Runner
from agents.mcp import MCPServerStreamableHttp


async def main():
    async with MCPServerStreamableHttp(name="privora", params={
            "url": os.environ.get("PRIVORA_MCP_URL", "http://127.0.0.1:8001/mcp/"),
            "headers": {"Authorization": f"Bearer {os.environ['PRIVORA_TOKEN']}"}}) as privora:
        agent = Agent(name="Reviewer", instructions="Send documents only through Privora's tools, by ID.", mcp_servers=[privora])
        result = await Runner.run(agent, "List my Privora workflows, submit the first document of the first one with "
                                         "client_task_id oa-1, and report its status.")
        print(result.final_output)


if __name__ == "__main__":
    asyncio.run(main())

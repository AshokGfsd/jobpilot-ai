"""Private application-to-tool transport. Remote content cannot choose a tool or target URL."""
import asyncio
import json
import os
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def _discover(provider, board):
    headers = {"Authorization": "Bearer " + os.environ["MCP_TOKEN"]}
    async with streamablehttp_client(os.environ["MCP_URL"], headers=headers, timeout=30) as (reader, writer, _):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            result = await session.call_tool("search_jobs", {"config": {"provider":provider, "board":board}})
            if result.isError:
                raise ValueError("Job board tool failed")
            if result.structuredContent is not None:
                return result.structuredContent["result"]
            return [json.loads(item.text) for item in result.content if item.type == "text"]


def discover(provider, board):
    try:
        return asyncio.run(_discover(provider, board))
    except Exception as exc:
        raise ValueError("Private discovery tool unavailable") from exc

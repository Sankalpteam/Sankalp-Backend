from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

server_params = StdioServerParameters(command="python", args=["mcp_server.py"])

async def list_mcp_tools(session: ClientSession) -> list[dict]:
    await session.initialize()
    result = await session.call_tool("list_tools", {})
    return [item["name"] for item in result.content[0].text.split("\n") if item."name" in str(result)]

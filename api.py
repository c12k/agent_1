from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.prebuilt import create_react_agent
from langchain_openai import ChatOpenAI
from langchain_core.messages import AIMessage
from langchain_core.messages import AIMessage, ToolMessage
from langfuse import Langfuse, observe
from langfuse.langchain import CallbackHandler

from models import QueryResponse, ErrorResponse
import uvicorn
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
import os
import re
import time
import json
from dotenv import load_dotenv
from contextlib import asynccontextmanager

load_dotenv()

model_key = "abc123"  # type: ignore
LLM_URL = os.getenv("LLM_URL", "http://localhost:11434")
LANGFUSE_URL = os.getenv("LANGFUSE_URL", "")
LANGFUSE_SECRET_KEY = os.getenv("LANGFUSE_SECRET_KEY")
LANGFUSE_HOST = os.getenv("LANGFUSE_HOST")
LANGFUSE_PUBLIC_KEY = os.getenv("LANGFUSE_PUBLIC_KEY")

# Initialize Langfuse client
langfuse = Langfuse(public_key=LANGFUSE_PUBLIC_KEY, secret_key=LANGFUSE_SECRET_KEY, host=LANGFUSE_URL)
langfuse_handler = CallbackHandler()

llm_model = "qwen3:4b"
print(f"Using LLM URL: {LLM_URL}")
print(f"Using Langfuse URL: {LANGFUSE_URL}")
print(f"Using model: {llm_model}")

default_prompt = """
You are an expert product manager in healthcare and the Midnight health system.  
You have access to their github repos and tools to access them. 
You are provided with a query. Use your skills and tools to respond to the query.
"""

# Initialize model
model = ChatOpenAI(model=llm_model, temperature=0, api_key=model_key, base_url=LLM_URL + "/v1")

# Global variable to store tools
tools = []
client = MultiServerMCPClient(
    {"search_services": {"url": os.getenv("MCP_SERVER_URL", "http://mcp-server:3001") + "/sse", "transport": "sse"}}
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    This is the lifespan of the app.
    we want to get the tool list and client once at app startup and 
    clean up the client when the app shuts down.
    """
    global tools, client
    try:
        # Initialize the client connection
        await client.__aenter__()
        tools = client.get_tools()
        if tools:
            print(f"Loaded {len(tools)} tools on startup")
        else:
            print("No tools returned from MCP client")
    except Exception as e:
        print(f"Error loading tools: {e}")
        tools = []
    yield
    # Clean up the connection when the app shuts down
    try:
        await client.__aexit__(None, None, None)
    except:
        pass


app = FastAPI(title="Github Search Agent with MCP tools", lifespan=lifespan)


@app.get("/api/tools")
@observe()
async def get_tools():
    if not tools:
        return {"tools": [], "error": "Tools not loaded"}

    tools_info = []
    for tool in tools:
        tool_info = {"name": tool.name, "description": tool.description}
        tools_info.append(tool_info)
    return {"tools": tools_info}


@app.post("/api/agent")
@observe()
async def agent1(query_text: str) -> QueryResponse:
    start_time = time.time()

    if not tools:
        return ErrorResponse(content="Error: Tools not loaded. Please restart the API.")

    graph = create_react_agent(model, tools, debug=False)
    graph = graph.with_config({"run_name": "agent_1", "recursion_limit": 8, "callbacks": [langfuse_handler]})
    inputs = {"messages": [("system", default_prompt), ("user", query_text)]}
    thinking_process = []
    final_message = ""
    try:
        result = await graph.ainvoke(inputs)
        message = result["messages"][-1]
    except Exception as e:
        return ErrorResponse(content=f"API error: {str(e)}")

    message = result["messages"][-1]

    if isinstance(message, AIMessage):
        content = str(message.content)

        think_matches = re.findall(r"<think>(.*?)</think>", content, re.DOTALL)
        if think_matches:
            thinking_process.extend(think_matches)
            content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()

        final_message = content

    end_time = time.time()
    response_time = round(end_time - start_time, 2)

    metadata = {
        "tokens_used": (
            message.response_metadata.get("token_usage", {}).get("total_tokens")
            if hasattr(message, "response_metadata") and message.response_metadata
            else "Unknown"
        ),
        "model": llm_model,
        "response_time": f"{response_time}s",
        "query_text": query_text,
    }

    return QueryResponse(
        type="Final",
        content=final_message,
        thinking="\n".join(thinking_process) if thinking_process else "No thinking process captured",
        metadata=metadata,
    )


@app.post("/api/agent/stream")
@observe()
async def agent2(query_text: str):
    """Streaming endpoint that returns results as they come through"""

    if not tools:
        return ErrorResponse(content="Error: Tools not loaded. Please restart the API.")

    def handle_event(event):
        """Handle all types of messages from the event and yield appropriate responses."""
        tokens_used = 0
        # Extract token usage from LLM responses
        if "agent" in event and "messages" in event["agent"]:
            for message in event["agent"]["messages"]:
                if (
                    isinstance(message, AIMessage)
                    and hasattr(message, "response_metadata")
                    and message.response_metadata
                ):
                    token_usage = message.response_metadata.get("token_usage", {})
                    if token_usage:
                        tokens_used = token_usage.get("total_tokens", 0)

        # Handle agent messages (AIMessage)
        if "agent" in event and "messages" in event["agent"]:
            for message in event["agent"]["messages"]:
                if isinstance(message, AIMessage):
                    content = str(message.content)

                    think_matches = re.findall(r"<think>(.*?)</think>", content, re.DOTALL)
                    clean_content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()

                    return QueryResponse(
                        thinking=f"🤔 **Thinking**: {think_matches[0].strip()}",
                        content=clean_content,
                        metadata={"tokens_used": tokens_used if tokens_used > 0 else "Unknown"},
                    )

        # Handle tool messages (ToolMessage)
        if "tools" in event and "messages" in event["tools"]:
            for tool_msg in event["tools"]["messages"]:
                if isinstance(tool_msg, ToolMessage):
                    tool_name = getattr(tool_msg, "name", "Unknown")
                    tool_content = getattr(tool_msg, "content", "")

                    # Truncate long tool content for display
                    display_content = tool_content[:50] + "..." if len(tool_content) > 50 else tool_content
                    return QueryResponse(
                        content=f"🔧 **Tool {tool_name}**: {display_content}",
                        metadata={"tokens_used": tokens_used if tokens_used > 0 else "Unknown"},
                    )

        # Handle tool calls (when tools are being invoked)
        if "tools" in event and "calls" in event["tools"]:
            for tool_call in event["tools"]["calls"]:
                tool_name = getattr(tool_call, "name", "Unknown")
                return QueryResponse(
                    content=f"⚡ **Calling tool**: {tool_name}",
                    metadata={"tokens_used": tokens_used if tokens_used > 0 else "Unknown"},
                )

        # Handle any other event types
        return QueryResponse(
            content="unknown event", metadata={"tokens_used": tokens_used if tokens_used > 0 else "Unknown"}
        )

    async def generate_stream():
        start_time = time.time()
        tokens_used = 0

        graph = create_react_agent(model, tools, debug=False)
        graph = graph.with_config({"run_name": "agent_2", "recursion_limit": 8, "callbacks": [langfuse_handler]})
        inputs = {"messages": [("system", default_prompt), ("user", query_text)]}

        response = QueryResponse(content="Starting agent...")
        try:
            # Stream the graph execution
            async for event in graph.astream(inputs):
                response = handle_event(event)
                if response:
                    # Accumulate tokens from response metadata
                    if response.metadata and "tokens_used" in response.metadata:
                        token_count = response.metadata["tokens_used"]
                        if isinstance(token_count, int):
                            tokens_used += token_count

                    yield response.model_dump_json() + "\n"
                    if response.type == "Error" or response.content == "[DONE]":
                        break

        except Exception as e:
            error_response = ErrorResponse(content=f"API error: {str(e)}")
            yield error_response.model_dump_json() + "\n"
            return

        end_time = time.time()
        response_time = round(end_time - start_time, 2)

        # Build metadata from the last response processed
        metadata = {
            "tokens_used": tokens_used if tokens_used > 0 else "Unknown",
            "model": llm_model,
            "response_time": f"{response_time}s",
            "query_text": query_text,
        }

        final_response = QueryResponse(
            type="Final", content=response.content, thinking=response.thinking, metadata=metadata
        )

        yield json.dumps(final_response.model_dump()) + "\n"

    return StreamingResponse(
        content=generate_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
        },
    )


if __name__ == "__main__":
    uvicorn.run("api:app", host="0.0.0.0", port=3002, reload=True)

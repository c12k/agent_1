import streamlit as st
import requests
import os
import json
from dotenv import load_dotenv
from models import QueryResponse, ErrorResponse


load_dotenv()

st.set_page_config(page_title="Github agent", page_icon="🤖", layout="centered")

# Initialize session state
if "messages" not in st.session_state:
    st.session_state.messages = []
if "api_responses" not in st.session_state:
    st.session_state.api_responses = []

st.title("🤖 Agent 007")
st.markdown(
    """
This is a chat application that helps you search github using natural language.
You can ask questions about prs and save stuff to file.
You need config in a .env file, including github token and langfuse keys.
"""
)
# Chat input
prompt = st.text_input("Ask about Github PR's...")

api_url = os.getenv("API_SERVER_URL", "http://localhost:3002")
REPO_LIST = json.loads(os.getenv("REPO_LIST", "[]"))


def list_ollama_models():
    try:
        response = requests.get("http://host.docker.internal:11434/api/tags")
        response.raise_for_status()
        data = response.json()
        return [m["name"] for m in data.get("models", [])]
    except Exception as e:
        st.warning(f"⚠️ **Ollama Error**: Could not fetch Ollama models: {str(e)}")
        return []


with st.sidebar:
    st.header("Configuration")
    ollama_models = list_ollama_models()
    model = st.selectbox("Choose a model", ollama_models, index=0)

    use_streaming = st.checkbox("Enable Streaming", value=True, help="Stream responses in real-time")

    st.markdown("MCP tools available:")
    if "tool_names" not in st.session_state:
        try:
            tools_resp = requests.get(f"{api_url}/api/tools")
            tools_resp.raise_for_status()
            st.session_state.tool_names = [tool["name"] for tool in tools_resp.json().get("tools", [])]
        except Exception as e:
            st.error(f"❌ **Tool Loading Error**: Could not load tools from API: {str(e)}")
            st.session_state.tool_names = []
    tool_names = st.session_state.tool_names
    if tool_names:
        st.markdown("".join(f"- {tool}\n" for tool in tool_names))
    else:
        st.warning("⚠️ No tools available")
    st.markdown("Repo list:")
    st.markdown("".join(f"- {repo}\n" for repo in REPO_LIST))

tab1, tab2 = st.tabs(["💬 Chat", "🔍 API metadata"])

with tab1:
    if prompt:
        # Show only the current conversation ie no history
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant"):
            if use_streaming:
                # Use streaming response
                try:
                    response = requests.post(f"{api_url}/api/agent/stream", params={"query_text": prompt}, stream=True)
                    response.raise_for_status()
                    stream_container = st.empty()
                    query_response = QueryResponse(content="")
                    with stream_container.container():
                        with st.spinner("Agent is thinking..."):
                            try:
                                # the api streams a QueryResponse object on each line with a type=Final on the last line
                                for line in response.iter_lines():
                                    if line:
                                        data = json.loads(line.decode("utf-8"))
                                        query_response = QueryResponse(**data)

                                        if query_response.type == "Final":
                                            break
                                        elif query_response.type == "Content":
                                            if query_response.content:
                                                st.markdown(query_response.content)
                                            else:
                                                st.markdown(query_response.thinking)
                                        elif query_response.type == "Error":
                                            st.error(f"🚨 **API Error**: {query_response.content}")
                                            break
                                        else:
                                            st.info(f"ℹ️ **{query_response.type}**: {query_response.content}")
                            except json.JSONDecodeError as e:
                                st.error(f"🚨 **JSON Decode Error**: {str(e)}")
                            except Exception as e:
                                st.error(f"🚨 **Stream Processing Error**: {str(e)}")

                            st.session_state.api_responses.append(query_response)
                    stream_container.empty()
                    st.markdown(query_response.content)

                except Exception as e:
                    st.error(f"❌ **Unexpected Error**: {str(e)}")
                    query_response = ErrorResponse(content=str(e))
            else:
                # Use regular response
                with st.spinner("Agent is thinking..."):
                    try:
                        resp = requests.post(f"{api_url}/api/agent", params={"query_text": prompt})
                        resp.raise_for_status()
                        response_data = resp.json()
                        query_response = QueryResponse(**response_data)
                        st.session_state.api_responses.append(query_response)

                    except Exception as e:
                        st.error(f"❌ **Unexpected Error**: {str(e)}")
                        response_content = f"Unexpected error occurred: {str(e)}"

# Tab 2: API Response Details
with tab2:
    st.header("API Response Analysis")

    if not st.session_state.api_responses:
        st.info("No API responses yet. Start a conversation in the Chat tab to see details here.")
    else:
        # Show the most recent response by default
        latest_response = st.session_state.api_responses[-1]

        # Create expandable sections for each response
        for i, query_response in enumerate(reversed(st.session_state.api_responses)):
            with st.expander(
                f"Response {len(st.session_state.api_responses) - i}: {query_response.content[:50]}...",
                expanded=(i == 0),
            ):
                st.subheader("📊 Metadata")
                metadata = query_response.metadata
                col1, col2, col3 = st.columns(3)
                with col1:
                    st.metric("Tokens Used", metadata["tokens_used"])
                with col2:
                    st.metric("Model", metadata["model"])
                with col3:
                    st.metric("Response Time", metadata["response_time"])

                st.subheader("🤔 Thinking Process")
                st.markdown(query_response.thinking)
https://url.au.m.mimecastprotect.com/s/Wwb_CjZ1KAcwrpLcWf3sm28su?domain=go.cloudplatformonline.com
import streamlit as st
import requests

st.set_page_config(page_title="MCP Client Chat", layout="wide")

API_BASE = "http://localhost:8000"

# Initialize session state
if "messages" not in st.session_state:
    st.session_state.messages = []  # list of {role, content}
if "tools" not in st.session_state:
    st.session_state.tools = []
if "typing" not in st.session_state:
    st.session_state.typing = False

# Load tools once
def load_tools():
    try:
        resp = requests.get(f"{API_BASE}/tools", timeout=10)
        resp.raise_for_status()
        st.session_state.tools = resp.json().get("tools", [])
    except requests.RequestException as e:
        st.sidebar.error(f"Failed to load tools: {e}")

if not st.session_state.tools:
    load_tools()

# Sidebar
with st.sidebar:
    st.header("Available Tools")
    if st.session_state.tools:
        for tool in st.session_state.tools:
            st.subheader(tool.get("name", "Unnamed Tool"))
            if tool.get("description"):
                st.caption(tool["description"])
            with st.expander("Input schema", expanded=False):
                st.json(tool.get("input_schema", {}))
    else:
        st.info("No tools available or backend not reachable.")

st.title("MCP Chatbot")

# Chat history renderer
chat_container = st.container()
with chat_container:
    for msg in st.session_state.messages:
        if msg.get("role") == "user":
            st.chat_message("user").markdown(str(msg.get("content", "")))
        else:
            st.chat_message("assistant").markdown(str(msg.get("content", "")))

# User input
prompt = st.chat_input("Ask something...")

def append_messages_from_backend(messages_json):
    # Backend returns a list of messages of form {role, content}
    # But may also contain system with list content; flatten for display
    for m in messages_json:
        role = m.get("role", "assistant")
        content = m.get("content", "")
        if isinstance(content, list):
            # Convert structured content items to text
            parts = []
            for item in content:
                if isinstance(item, dict) and "text" in item:
                    parts.append(str(item["text"]))
                else:
                    parts.append(str(item))
            content = "\n".join(parts)
        st.session_state.messages.append({"role": role, "content": content})

def call_backend(query: str):
    resp = requests.post(f"{API_BASE}/query", json={"query": query}, timeout=60)
    resp.raise_for_status()
    return resp.json().get("messages", [])

if prompt:
    # Optimistically append user message
    st.session_state.messages.append({"role": "user", "content": prompt})
    st.chat_message("user").markdown(prompt)

    # Assistant typing placeholder
    with st.chat_message("assistant"):
        placeholder = st.empty()
        st.session_state.typing = True
        try:
            # Call backend (non-streaming); emulate typing effect
            backend_messages = call_backend(prompt)

            # Find the last assistant message from backend to animate
            last_assistant = ""
            for m in backend_messages[::-1]:
                if m.get("role") == "assistant":
                    content = m.get("content", "")
                    if isinstance(content, list):
                        content = "\n".join(
                            [i.get("text", str(i)) if isinstance(i, dict) else str(i) for i in content]
                        )
                    last_assistant = str(content)
                    break

            # Type out the assistant response
            typed = ""
            for ch in last_assistant:
                typed += ch
                placeholder.markdown(typed)
            st.session_state.typing = False

            # Append full conversation from backend to stay in sync
            append_messages_from_backend(backend_messages)
        except requests.RequestException as e:
            st.session_state.typing = False
            placeholder.error(f"Backend error: {e}")

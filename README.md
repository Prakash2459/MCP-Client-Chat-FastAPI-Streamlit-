# MCP Client Chat (FastAPI + Streamlit)

### Overview
This project is a minimal but capable MCP (Model Context Protocol) client with:
- Backend: FastAPI service that connects to an MCP server over stdio, exposes simple REST endpoints, and orchestrates a chat flow using an LLM (LM Studio by default). It can inspect and call MCP tools once per query.
- Frontend: Streamlit chat UI that talks to the backend, maintains chat history, shows available MCP tools, and animates assistant responses.

The flow:
1) The user sends a query from the Streamlit chat UI.
2) The FastAPI backend forwards the conversation to an LLM (LM Studio) with a system message listing available MCP tools.
3) If the LLM responds with a function-call style JSON indicating a tool to call, the backend calls that MCP tool once and appends its result into the conversation.
4) The backend queries the LLM again for a final answer, then returns the complete message history to the frontend for rendering.

### Tech Stack
- FastAPI for the backend API
- MCP Python client for stdio connections and tool invocation
- LM Studio (local) for chat completions
- Streamlit for the chat-based frontend
- uv for environment and dependency management

---

### Prerequisites
- Python 3.10+
- uv installed (see `https://docs.astral.sh/uv/`)
- LM Studio (or compatible OpenAI-style server) running locally on `http://localhost:1234` with model `qwen/qwen3-8b` (configurable in `api/mcp_client.py`)
- An MCP server accessible via stdio and configured in `api/main.py -> Settings.server_command` and `Settings.server_args`

---

### Setup
Run these commands from the project root unless specified.

1) Create and activate a virtual environment with uv:
```bash
uv venv
```

2) Sync dependencies:
```bash
uv sync
```

3) (Optional) Verify installation:
```bash
uv run python -V
uv run pip list | cat
```

---

### Run the Backend (FastAPI)
From the project root, go to the `api` folder and start the server with Uvicorn:
```bash
cd api
uv run uvicorn main:app --host 0.0.0.0 --port 8000
```

Notes:
- On startup, the app connects to your MCP server using `Settings.server_command` and `Settings.server_args` in `api/main.py`. Adjust those to match your MCP server.
- CORS is open by default for ease of local development.

#### API Endpoints
- `GET /tools`: Returns the list of MCP tools (name, description, input schema) detected from the server.
- `POST /query` with body `{ "query": "..." }`: Runs the chat orchestration flow described above and returns the full message history list.

Example request:
```bash
curl -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{"query":"List available tools and use one if relevant."}' | cat
```

---

### Run the Frontend (Streamlit)
In a separate terminal from the project root, start Streamlit:
```bash
uv run streamlit run frontend/app.py
```

The app will:
- Load available tools from `GET /tools` and display them in the sidebar.
- Provide a chat interface that sends prompts to `POST /query` and renders role-based messages.
- Show a simple typing animation for assistant replies.

Make sure the backend is running at `http://localhost:8000` (default). You can change the API base in `frontend/app.py` if needed.

---

### Configuration
- Backend LLM settings: `api/mcp_client.py`
  - `self.lmstudio_url`: default `http://localhost:1234/v1/chat/completions`
  - `self.lmstudio_model`: default `qwen/qwen3-8b`
- MCP server settings: `api/main.py`
  - `Settings.server_command`: default `"uv"`
  - `Settings.server_args`: default directory and `run main.py` for an example server; update to your MCP server command and args.

You can also use environment variables via `.env` to override values exposed by `pydantic-settings`.

---

### How It Works (Detailed)
1) FastAPI uses a lifespan context to initialize a long-lived `MCPClient` that manages the MCP session and tracks full conversation state.
2) `MCPClient.process_query()` appends the user message and calls the LLM once. The LLM receives a system instruction that lists available MCP tools and asks it to return JSON when a tool call is appropriate.
3) If the response parses as JSON with a `tool` field, the client calls that MCP tool exactly once and captures its result into the conversation as a system tool_result.
4) The client calls the LLM again to produce a final assistant response using the tool output.
5) The full conversation is returned to the frontend and also recorded as JSON files under `api/conversations/` for traceability.

Design choices:
- Exactly-once tool call per query to keep the flow predictable.
- LM output is sanitized to remove `<think>` traces and to normalize content.
- Messages are serialized into OpenAI-style `[{role, content: [{type: "text", text: "..."}]}]` before sending to LM Studio.

---

### Troubleshooting
- Backend cannot connect to MCP server
  - Check `Settings.server_command` and `Settings.server_args` in `api/main.py`.
  - Try running your MCP server manually with the same command to confirm it starts.

- LM Studio errors (non-200)
  - Ensure LM Studio server is running at `http://localhost:1234`.
  - Confirm the model name in `api/mcp_client.py` is available.

- CORS or connection errors from Streamlit
  - Ensure the FastAPI backend is reachable at `http://localhost:8000`.
  - Firewalls or VPNs can block localhost ports on some systems.

- No tools shown in sidebar
  - Verify your MCP server actually exposes tools.
  - Check backend logs in `mcp_client.log` for any errors.

---

### Project Structure
```
api/
  main.py                # FastAPI app, lifespan connects to MCP server
  mcp_client.py          # MCPClient: LLM calls, tool invocation, logging
  conversations/         # JSON logs of each conversation
  utils/logger.py        # Unified file+console logging
frontend/
  app.py                 # Streamlit chat UI
pyproject.toml           # Dependencies managed by uv
uv.lock                  # Resolved lockfile
```

---

### License
MIT (or your preferred license)


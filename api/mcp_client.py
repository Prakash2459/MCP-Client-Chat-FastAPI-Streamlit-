from typing import Optional, Any
from contextlib import AsyncExitStack
import traceback
import os
import json
from datetime import datetime
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from dotenv import load_dotenv
import httpx
import re
from utils.logger import logger

load_dotenv()


class MCPClient:
    def __init__(self):
        self.session: Optional[ClientSession] = None
        self.exit_stack = AsyncExitStack()
        self.lmstudio_url = "http://localhost:1234/v1/chat/completions"
        self.lmstudio_model = "qwen/qwen3-8b"
        self.tools = []
        self.messages = []
        self.logger = logger

    # ------------------ Connect to MCP Server ------------------ #
    async def connect_to_server(self, command: str, args: list) -> bool:
        if not command or not isinstance(args, list):
            raise ValueError("Must provide command and args as a list")
        try:
            server_params = StdioServerParameters(command=command, args=args)
            stdio_transport = await self.exit_stack.enter_async_context(
                stdio_client(server_params)
            )
            self.stdio, self.write = stdio_transport
            self.session = await self.exit_stack.enter_async_context(
                ClientSession(self.stdio, self.write)
            )
            await self.session.initialize()
            self.logger.info("Connected to MCP server")

            mcp_tools = await self.get_mcp_tools()
            self.tools = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.inputSchema,
                    },
                }
                for tool in mcp_tools
            ]
            self.logger.info(f"Available tools: {[t['function']['name'] for t in self.tools]}")
            return True
        except Exception as e:
            self.logger.error(f"Error connecting to MCP server: {e}")
            traceback.print_exc()
            raise

    # ------------------ Get MCP Tools ------------------ #
    async def get_mcp_tools(self):
        if not self.session:
            raise RuntimeError("MCP session is not initialized")
        try:
            response = await self.session.list_tools()
            return response.tools
        except Exception as e:
            self.logger.error(f"Error getting MCP tools: {e}")
            raise

    # ------------------ Process Query ------------------ #
    async def process_query(self, query: str):
        if not self.session:
            raise RuntimeError("MCP session is not initialized")

        self.logger.info(f"Processing query: {query}")
        self.messages.append({"role": "user", "content": query})

        # Step 1: Ask LM
        response = await self.call_llm()
        content = response.get("content", "").strip()

        # Append LM response first
        if content:
            content = self.clean_content(content)
            self.messages.append({"role": "assistant", "content": content})
            await self.log_conversation()

        # Step 2: Parse tool call if present
        try:
            function_call = json.loads(content)
        except json.JSONDecodeError:
            function_call = None

        # Step 3: Call the tool once if requested
        if function_call and isinstance(function_call, dict) and "tool" in function_call:
            tool_name = function_call.get("tool")
            tool_args = function_call.get("arguments", {})
            if not isinstance(tool_args, dict):
                tool_args = {}

            self.logger.info(f"LLM requested tool: {tool_name} with args {tool_args}")
            try:
                # Call the MCP tool
                result = await self.session.call_tool(tool_name, tool_args)
                tool_result_content = getattr(result, "content", result)

                if isinstance(tool_result_content, list):
                    tool_result_content = " ".join(str(i) for i in tool_result_content)
                else:
                    tool_result_content = str(tool_result_content)

                # Append tool result as system message
                self.messages.append({
                    "role": "system",
                    "content": [{"type": "tool_result", "text": tool_result_content}]
                })
                await self.log_conversation()

                # Step 4: Ask LM again with tool result
                final_response = await self.call_llm()
                final_content = final_response.get("content", "").strip()
                if final_content:
                    final_content = self.clean_content(final_content)
                    self.messages.append({"role": "assistant", "content": final_content})
                    await self.log_conversation()

            except Exception as e:
                self.logger.error(f"Error calling tool {tool_name}: {e}")
                raise

        return self.messages

    # ------------------ Call LM Studio ------------------ #
    async def call_llm(self) -> dict:
        try:
            self.logger.info("Calling LM Studio LLM")
            tool_descriptions = "\n".join([
                f"- {tool['function']['name']}: {tool['function']['description']}"
                for tool in self.tools
            ])

            # Check if a tool_result exists
            tool_called = any(
                m.get("role") == "system" and isinstance(m.get("content"), list) and
                any(i.get("type") == "tool_result" for i in m["content"])
                for m in self.messages
            )

            if tool_called:
                system_content = (
                    "A tool has already been called for this query. "
                    "Do NOT call any tools again. "
                    "Provide a final answer based on the tool result."
                )
            else:
                system_content = (
                    "You have access to the following MCP tools:\n"
                    f"{tool_descriptions}\n\n"
                    "When a tool is relevant, respond ONLY in this JSON format:\n"
                    '{ "tool": "<tool_name>", "arguments": { ... } }'
                )

            system_message = {"role": "system", "content": system_content}
            messages_serializable = [self._sanitize_message(m) for m in [system_message] + self.messages]

            payload = {
                "model": self.lmstudio_model,
                "messages": messages_serializable,
                "temperature": 0.7,
                "max_tokens": 2048,
                "stream": False
            }

            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(
                    self.lmstudio_url,
                    json=payload,
                    headers={"Content-Type": "application/json"}
                )

            if resp.status_code != 200:
                self.logger.error(f"LM Studio error: {resp.status_code} - {resp.text}")
                raise ValueError(f"LM Studio error: {resp.status_code}")

            data = resp.json()
            if not data.get("choices"):
                raise ValueError("LM Studio response missing choices")

            message = data["choices"][0]["message"]
            filtered_content = self.clean_content(message.get("content", ""))

            return {"role": message["role"], "content": filtered_content}

        except Exception as e:
            self.logger.error(f"Error calling LM Studio LLM: {e}")
            traceback.print_exc()
            raise

    # ------------------ Clean LM output ------------------ #
    @staticmethod
    def clean_content(content: str) -> str:
        """
        Remove all <think>...</think> blocks, standalone <think> or </think> tags,
        and strip leading/trailing whitespace and leading newlines.
        """
        # Remove <think>...</think> blocks
        content = re.sub(r'<think>.*?</think>', '', content, flags=re.DOTALL)
        # Remove any remaining standalone <think> or </think> tags
        content = re.sub(r'</?think>', '', content)
        # Remove leading newlines first, then strip overall whitespace
        content = content.lstrip("\n").strip()
        return content


    # ------------------ Sanitize messages ------------------ #
    def _sanitize_message(self, message: dict) -> dict:
        content = message.get("content")
        if isinstance(content, str):
            sanitized = [{"type": "text", "text": content}]
        elif isinstance(content, list):
            sanitized = []
            for item in content:
                if isinstance(item, dict) and "type" in item and "text" in item:
                    sanitized.append(item)
                else:
                    sanitized.append({"type": "text", "text": str(item)})
        else:
            sanitized = [{"type": "text", "text": str(content)}]
        return {"role": message.get("role"), "content": sanitized}

    # ------------------ Cleanup ------------------ #
    async def cleanup(self):
        try:
            await self.exit_stack.aclose()
            self.logger.info("Disconnected from MCP server")
        except Exception as e:
            self.logger.error(f"Error during cleanup: {e}")
            traceback.print_exc()
            raise

    # ------------------ Log conversation ------------------ #
    async def log_conversation(self):
        os.makedirs("conversations", exist_ok=True)
        serializable_conversation = [self._sanitize_message(m) for m in self.messages]
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        filepath = os.path.join("conversations", f"conversation_{timestamp}.json")
        try:
            with open(filepath, "w") as f:
                json.dump(serializable_conversation, f, indent=2, default=str)
        except Exception as e:
            self.logger.error(f"Error writing conversation to file: {e}")
            traceback.print_exc()
            raise

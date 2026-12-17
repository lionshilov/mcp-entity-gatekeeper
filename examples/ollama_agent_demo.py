"""Интерактивный CLI-чат с локальной Ollama (Llama 3.1 / 3.3 / Qwen 2.5), подключённой к MCP Entity Gatekeeper.

Не требует дополнительных фреймворков — использует только `mcp` SDK и `httpx`
к OpenAI-совместимому API Ollama (`http://localhost:11434/v1/chat/completions`).

Запуск:
    ollama pull llama3.1:8b
    python examples/ollama_agent_demo.py

Переменные окружения:
    OLLAMA_URL=http://localhost:11434
    OLLAMA_MODEL=llama3.1:8b
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")


def _extract_system_prompt(repo_root: Path) -> str:
    raw = (repo_root / "prompts" / "llama_system_prompt.md").read_text(encoding="utf-8")
    if "```markdown" in raw:
        body = raw.split("```markdown", 1)[1].rsplit("```", 1)[0].strip()
        return body
    return raw


def _mcp_tools_to_openai_schema(tools: list[Any]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for tool in tools:
        converted.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": tool.inputSchema,
                },
            }
        )
    return converted


async def chat_loop() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "llama3.1:8b")

    system_prompt = _extract_system_prompt(repo_root)
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_entity_gatekeeper.server", "--transport", "stdio"],
        env=dict(os.environ, PYTHONIOENCODING="utf-8"),
    )

    print(f"Подключаемся к MCP Entity Gatekeeper и локальной Ollama ({model} @ {ollama_url})...")
    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            mcp_tools = (await session.list_tools()).tools
            openai_tools = _mcp_tools_to_openai_schema(mcp_tools)
            print(f"Готово! Подключено MCP-инструментов: {len(openai_tools)}.")
            print("Напишите запрос на русском (или 'выход' для завершения).\n")

            messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]

            async with httpx.AsyncClient(timeout=120.0) as client:
                while True:
                    try:
                        user_input = input("Вы > ").strip()
                    except (EOFError, KeyboardInterrupt):
                        print("\nЗавершение работы.")
                        break

                    if not user_input or user_input.lower() in {"exit", "quit", "выход"}:
                        break

                    messages.append({"role": "user", "content": user_input})

                    # Цикл обработки tool-вызовов локальной Llama
                    for _ in range(8):
                        resp = await client.post(
                            f"{ollama_url}/v1/chat/completions",
                            json={
                                "model": model,
                                "messages": messages,
                                "tools": openai_tools,
                                "temperature": 0.1,
                                "options": {"num_ctx": 16384},
                            },
                        )
                        resp.raise_for_status()
                        assistant_msg = resp.json()["choices"][0]["message"]
                        messages.append(assistant_msg)

                        tool_calls = assistant_msg.get("tool_calls") or []
                        if not tool_calls:
                            print(f"\nLlama > {assistant_msg.get('content', '').strip()}\n")
                            break

                        for tc in tool_calls:
                            fn_name = tc["function"]["name"]
                            raw_args = tc["function"].get("arguments", "{}")
                            parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                            print(f"  [MCP tool] {fn_name}({json.dumps(parsed_args, ensure_ascii=False)[:140]})")

                            tool_result = await session.call_tool(fn_name, parsed_args)
                            result_text = "\n".join(
                                item.text for item in tool_result.content if hasattr(item, "text")
                            )
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.get("id", fn_name),
                                    "name": fn_name,
                                    "content": result_text,
                                }
                            )


if __name__ == "__main__":
    _configure_stdio()
    asyncio.run(chat_loop())

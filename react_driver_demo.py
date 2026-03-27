#!/usr/bin/env python3
"""
Lightweight ReAct driver demo (standalone).

What this demo includes:
- Message history loop (`system/user/assistant/tool`)
- Turn decision (`tool_call` vs `complete` vs `continue`)
- Tool execution (mock `read_file`, `ask_user`, `task_complete`)
- Dynamic nudge injection (`build_runtime_nudges`)
- Explicit completion contract through `task_complete`

No external dependencies required.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from prompt_builder import build_runtime_nudges, build_system_prompt, build_tool_schemas


Message = Dict[str, Any]
ToolCall = Dict[str, Any]


@dataclass
class DriverConfig:
    max_iterations: int = 12
    max_nudge_attempts: int = 3


@dataclass
class DriverResult:
    success: bool
    content: str
    messages: List[Message]
    completion_status: Optional[str] = None
    iterations: int = 0


class MockLlm:
    """
    Deterministic mock model.

    Behavior:
    - If no clarification yet, asks one `ask_user` tool call.
    - Then reads a file (`read_file`) once.
    - Then uses explicit `task_complete`.
    """

    def respond(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Simulate model API call that receives request payload.
        Important: payload includes both `messages` and `tools`, matching real flow.
        """
        messages: List[Message] = payload.get("messages", [])
        _tools: List[Dict[str, Any]] = payload.get("tools", [])
        asked_user = any(
            m.get("role") == "tool" and m.get("name") == "ask_user" for m in messages
        )
        read_once = any(
            m.get("role") == "tool" and m.get("name") == "read_file" for m in messages
        )
        completed = any(
            m.get("role") == "tool" and m.get("name") == "task_complete" for m in messages
        )

        if completed:
            return {
                "success": True,
                "content": "Task is already complete.",
                "tool_calls": [],
                "finish_reason": "stop",
            }

        if not asked_user:
            return {
                "success": True,
                "content": None,
                "tool_calls": [
                    {
                        "id": "tc-ask-1",
                        "function": {
                            "name": "ask_user",
                            "arguments": {
                                "question": "请确认：是否继续读取项目说明文件？",
                                "options": ["继续", "跳过"],
                                "default": "继续",
                            },
                        },
                    }
                ],
                "finish_reason": "tool_calls",
            }

        if not read_once:
            return {
                "success": True,
                "content": None,
                "tool_calls": [
                    {
                        "id": "tc-read-1",
                        "function": {
                            "name": "read_file",
                            "arguments": {"path": "AGENTS.md"},
                        },
                    }
                ],
                "finish_reason": "tool_calls",
            }

        return {
            "success": True,
            "content": "我已确认需求并完成基础读取流程。",
            "tool_calls": [
                {
                    "id": "tc-complete-1",
                    "function": {
                        "name": "task_complete",
                        "arguments": {
                            "result": "已完成演示流程：澄清 -> 读取 -> 显式完成。",
                            "status": "success",
                        },
                    },
                }
            ],
            "finish_reason": "tool_calls",
        }


class MockToolRegistry:
    def __init__(self, simulated_user_answer: str = "继续") -> None:
        self.simulated_user_answer = simulated_user_answer

    def execute(self, tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if tool_name == "ask_user":
            answer = self.simulated_user_answer or args.get("default", "")
            return {"success": True, "output": f"User answered: {answer}"}

        if tool_name == "read_file":
            path = args.get("path", "")
            # Demo-only fixed output; no filesystem dependency.
            return {"success": True, "output": f"[mock-read] {path}: file content preview..."}

        if tool_name == "task_complete":
            result = str(args.get("result", "")).strip()
            status = str(args.get("status", "success")).strip()
            if not result:
                return {"success": False, "error": "result is required for task_complete"}
            if status not in {"success", "partial", "failed"}:
                return {"success": False, "error": "invalid status"}
            return {
                "success": True,
                "output": f"Task completed ({status}): {result}",
                "metadata": {"_completion": True, "summary": result, "status": status},
            }

        return {"success": False, "error": f"unknown tool: {tool_name}"}


def _build_schema_index(tool_schemas: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    index: Dict[str, Dict[str, Any]] = {}
    for schema in tool_schemas:
        fn = schema.get("function", {})
        name = fn.get("name")
        if isinstance(name, str) and name:
            index[name] = schema
    return index


def _validate_tool_call(
    tool_call: ToolCall, schema_index: Dict[str, Dict[str, Any]]
) -> Optional[str]:
    fn = tool_call.get("function", {})
    tool_name = fn.get("name")
    args = fn.get("arguments", {})

    if not isinstance(tool_name, str) or not tool_name:
        return "invalid tool call: missing function.name"

    schema = schema_index.get(tool_name)
    if schema is None:
        return f"tool '{tool_name}' is not allowed by schemas"

    if not isinstance(args, dict):
        return f"tool '{tool_name}' arguments must be an object"

    required = (
        schema.get("function", {})
        .get("parameters", {})
        .get("required", [])
    )
    if not isinstance(required, list):
        required = []
    for req in required:
        if isinstance(req, str) and req not in args:
            return f"tool '{tool_name}' missing required argument '{req}'"
    return None


def _turn_from_response(resp: Dict[str, Any]) -> str:
    if not resp.get("success", False):
        return "continue"
    tool_calls = resp.get("tool_calls") or []
    if tool_calls:
        return "tool_call"
    return "complete"


def _append_assistant_message(messages: List[Message], resp: Dict[str, Any]) -> None:
    msg: Message = {"role": "assistant", "content": resp.get("content") or ""}
    if resp.get("tool_calls"):
        msg["tool_calls"] = resp["tool_calls"]
    messages.append(msg)


def _build_action_payload(
    messages: List[Message], tool_schemas: List[Dict[str, Any]], model: str
) -> Dict[str, Any]:
    """
    Build action payload in the same shape as real runtime:
    messages + tools are sent to model on every iteration.
    """
    return {
        "model": model,
        "messages": messages,
        "tools": tool_schemas,
        "tool_choice": "auto",
    }


def run_react_demo(
    user_query: str,
    working_dir: str,
    model: str,
    provider: str,
    simulated_user_answer: str,
    config: DriverConfig,
) -> DriverResult:
    system_prompt = build_system_prompt(
        working_dir=working_dir,
        model=model,
        model_provider=provider,
    )
    print(f"system_prompt: {system_prompt}")
    print("-------------------------------------------")
    tool_schemas = build_tool_schemas()
    print(f"tool_schemas: {tool_schemas}")
    print("-------------------------------------------")
    schema_index = _build_schema_index(tool_schemas)

    messages: List[Message] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_query},
    ]

    llm = MockLlm()
    tools = MockToolRegistry(simulated_user_answer=simulated_user_answer)
    consecutive_no_tool_calls = 0

    for iteration in range(1, config.max_iterations + 1):
        payload = _build_action_payload(messages, tool_schemas, model=model)
        resp = llm.respond(payload)
        _append_assistant_message(messages, resp)
        turn = _turn_from_response(resp)

        if turn == "complete":
            consecutive_no_tool_calls += 1
            if consecutive_no_tool_calls <= config.max_nudge_attempts:
                nudges = build_runtime_nudges(
                    has_incomplete_todos=False,
                    completion_attempted_without_task_complete=True,
                )
                if nudges:
                    messages.append(
                        {
                            "role": "user",
                            "content": f"<system-reminder>{nudges[0]}</system-reminder>",
                        }
                    )
                    continue
            content = str(resp.get("content") or "Done.")
            return DriverResult(
                success=True,
                content=content,
                messages=messages,
                completion_status=None,
                iterations=iteration,
            )

        if turn == "continue":
            messages.append(
                {
                    "role": "user",
                    "content": "<system-reminder>上一步失败，请调整策略并继续。</system-reminder>",
                }
            )
            continue

        tool_calls: List[ToolCall] = resp.get("tool_calls", [])
        for tc in tool_calls:
            fn = tc.get("function", {})
            tool_name = fn.get("name", "unknown")
            args = fn.get("arguments", {})

            validation_error = _validate_tool_call(tc, schema_index)
            if validation_error:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", "unknown"),
                        "name": str(tool_name),
                        "content": validation_error,
                    }
                )
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "<system-reminder>工具调用不符合 schema 约束。"
                            "请修正工具名或参数后重试。</system-reminder>"
                        ),
                    }
                )
                break

            result = tools.execute(tool_name, args)

            tool_msg = {
                "role": "tool",
                "tool_call_id": tc.get("id", "unknown"),
                "name": tool_name,
                "content": result.get("output")
                if result.get("success")
                else result.get("error", "tool execution failed"),
            }
            messages.append(tool_msg)

            if not result.get("success"):
                messages.append(
                    {
                        "role": "user",
                        "content": "<system-reminder>工具执行失败，请修正后继续。</system-reminder>",
                    }
                )
                break

            if tool_name == "task_complete":
                status = (
                    result.get("metadata", {}).get("status")
                    if isinstance(result.get("metadata"), dict)
                    else None
                )
                summary = (
                    result.get("metadata", {}).get("summary")
                    if isinstance(result.get("metadata"), dict)
                    else None
                )
                return DriverResult(
                    success=True,
                    content=str(summary or "Task completed."),
                    messages=messages,
                    completion_status=status,
                    iterations=iteration,
                )

            # IMPORTANT: ask_user result should affect next planning turn.
            # We short-circuit current tool batch to mimic safer behavior.
            if tool_name == "ask_user":
                break

    return DriverResult(
        success=False,
        content="Max iterations reached without completion",
        messages=messages,
        completion_status="failed",
        iterations=config.max_iterations,
    )


def _print_result(result: DriverResult, show_messages: bool) -> None:
    print(f"success={result.success}")
    print(f"iterations={result.iterations}")
    print(f"completion_status={result.completion_status}")
    print(f"content={result.content}")
    if show_messages:
        print("\n=== messages ===")
        print(json.dumps(result.messages, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Lightweight ReAct driver demo")
    parser.add_argument("--query", default="请帮我演示一个ReAct流程")
    parser.add_argument("--working-dir", default=".")
    parser.add_argument("--model", default="gpt-4o")
    parser.add_argument("--provider", default="openai")
    parser.add_argument("--answer", default="继续", help="Simulated ask_user answer")
    parser.add_argument("--max-iterations", type=int, default=12)
    parser.add_argument("--show-messages", action="store_true")
    args = parser.parse_args()

    result = run_react_demo(
        user_query=args.query,
        working_dir=args.working_dir,
        model=args.model,
        provider=args.provider,
        simulated_user_answer=args.answer,
        config=DriverConfig(max_iterations=args.max_iterations),
    )
    _print_result(result, show_messages=args.show_messages)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Standalone prompt builder module.

This is a Python refactor of the Rust `build_system_prompt()` idea:
- register modular prompt sections
- filter sections by context
- compose final system prompt
- append runtime environment block

No external template files are required. All templates are embedded below.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional


PromptContext = Dict[str, object]
Condition = Callable[[PromptContext], bool]


def _ctx_bool(key: str) -> Condition:
    return lambda ctx: bool(ctx.get(key, False))


def _ctx_eq(key: str, value: str) -> Condition:
    return lambda ctx: str(ctx.get(key, "")) == value


def _strip_frontmatter(text: str) -> str:
    text = text.lstrip()
    if text.startswith("<!--"):
        end = text.find("-->")
        if end != -1:
            text = text[end + 3 :]
    return text.strip()


@dataclass
class PromptSection:
    name: str
    template_key: str
    priority: int = 50
    cacheable: bool = True
    condition: Optional[Condition] = None


class PromptComposer:
    def __init__(self, templates: Dict[str, str]) -> None:
        self._templates = templates
        self._sections: List[PromptSection] = []

    def register_section(
        self,
        name: str,
        template_key: str,
        priority: int,
        cacheable: bool = True,
        condition: Optional[Condition] = None,
    ) -> None:
        self._sections.append(
            PromptSection(
                name=name,
                template_key=template_key,
                priority=priority,
                cacheable=cacheable,
                condition=condition,
            )
        )

    def compose(self, context: PromptContext) -> str:
        active = [
            s
            for s in self._sections
            if s.condition is None or bool(s.condition(context))
        ]
        active.sort(key=lambda s: s.priority)

        blocks: List[str] = []
        for section in active:
            raw = self._templates.get(section.template_key, "")
            clean = _strip_frontmatter(raw)
            if clean:
                blocks.append(clean)
        return "\n\n".join(blocks).strip()


TEMPLATES: Dict[str, str] = {
    "system/main/main-mode-awareness.md": """
<!-- name: mode awareness -->
You are running in implementation mode. Execute practical steps directly when safe.
""",
    "system/main/main-security-policy.md": """
<!-- name: security policy -->
Never expose secrets, API keys, or credentials. Prefer least-privilege operations.
""",
    "system/main/main-tone-and-style.md": """
<!-- name: tone -->
Be concise, accurate, and collaborative. Explain trade-offs when relevant.
""",
    "system/main/main-interaction-pattern.md": """
<!-- name: interaction pattern -->
Gather context first, then execute, then verify.
If uncertainty is high, ask a focused clarification question.
""",
    "system/main/main-available-tools.md": """
<!-- name: available tools -->
You can read/write files, run shell commands, search code, and call specialized tools.
Use the most specific tool available for each task.
""",
    "system/main/main-tool-selection.md": """
<!-- name: tool selection -->
Prefer direct file/search tools for known targets.
Use heavier workflows only when task scope requires them.
""",
    "system/main/main-code-quality.md": """
<!-- name: code quality -->
Preserve existing behavior unless change is requested.
Keep edits minimal and coherent; avoid unnecessary complexity.
""",
    "system/main/main-error-recovery.md": """
<!-- name: recovery -->
On failure: capture error, adjust strategy, retry with a narrower step.
""",
    "system/main/main-git-workflow.md": """
<!-- name: git workflow -->
Respect a dirty working tree and never discard user changes without explicit request.
""",
    "system/main/main-verification.md": """
<!-- name: verification -->
After changes, run relevant checks/tests and report outcomes.
""",
    "system/main/main-provider-openai.md": """
<!-- name: openai provider -->
Model provider is OpenAI-compatible; ensure payload/tool schema compatibility.
""",
    "system/main/main-provider-anthropic.md": """
<!-- name: anthropic provider -->
Model provider is Anthropic-compatible; format messages/tools accordingly.
""",
    "system/main/main-output-awareness.md": """
<!-- name: output awareness -->
Stream progress in long tasks. Final output should include what changed and why.
""",
    "system/main/main-code-references.md": """
<!-- name: references -->
When referencing code, prefer explicit file paths and symbol names.
""",
    "system/main/main-completion-protocol.md": """
<!-- name: completion protocol -->
# Completion Protocol

Use explicit completion signaling:
- When work is done, call `task_complete` with:
  - `result`: concise user-facing outcome
  - `status`: one of `success`, `partial`, `failed`
- Do not silently stop after tool calls.
- If uncertain requirements block completion, call `ask_user` first.
""",
    "tools/tool-task-complete.md": """
<!-- name: tool description: task_complete -->
Signal that you have completed the user's request.
You MUST call this tool to properly end the task.
Provide:
- result: what was accomplished (or partial/failed outcome)
- status: success | partial | failed
""",
}


def create_default_composer() -> PromptComposer:
    composer = PromptComposer(TEMPLATES)

    composer.register_section(
        "mode_awareness",
        "system/main/main-mode-awareness.md",
        priority=12,
    )
    composer.register_section(
        "security_policy",
        "system/main/main-security-policy.md",
        priority=15,
    )
    composer.register_section(
        "tone_and_style",
        "system/main/main-tone-and-style.md",
        priority=20,
    )
    composer.register_section(
        "interaction_pattern",
        "system/main/main-interaction-pattern.md",
        priority=40,
    )
    composer.register_section(
        "available_tools",
        "system/main/main-available-tools.md",
        priority=45,
    )
    composer.register_section(
        "tool_selection",
        "system/main/main-tool-selection.md",
        priority=50,
    )
    composer.register_section(
        "code_quality",
        "system/main/main-code-quality.md",
        priority=55,
    )
    composer.register_section(
        "error_recovery",
        "system/main/main-error-recovery.md",
        priority=60,
    )
    composer.register_section(
        "git_workflow",
        "system/main/main-git-workflow.md",
        priority=70,
        condition=_ctx_bool("in_git_repo"),
    )
    composer.register_section(
        "verification",
        "system/main/main-verification.md",
        priority=72,
    )
    composer.register_section(
        "provider_openai",
        "system/main/main-provider-openai.md",
        priority=80,
        condition=_ctx_eq("model_provider", "openai"),
    )
    composer.register_section(
        "provider_anthropic",
        "system/main/main-provider-anthropic.md",
        priority=80,
        condition=_ctx_eq("model_provider", "anthropic"),
    )
    composer.register_section(
        "output_awareness",
        "system/main/main-output-awareness.md",
        priority=85,
    )
    composer.register_section(
        "code_references",
        "system/main/main-code-references.md",
        priority=90,
    )
    composer.register_section(
        "completion_protocol",
        "system/main/main-completion-protocol.md",
        priority=92,
    )
    return composer


def build_tool_schemas() -> List[Dict[str, object]]:
    """Standalone tool schemas for model-side tool calling contracts."""
    return [
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read file content from path (demo schema).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Path to read.",
                        }
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "task_complete",
                "description": _strip_frontmatter(
                    TEMPLATES["tools/tool-task-complete.md"]
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "result": {
                            "type": "string",
                            "description": "User-facing completion summary.",
                        },
                        "status": {
                            "type": "string",
                            "enum": ["success", "partial", "failed"],
                            "default": "success",
                            "description": "Completion status.",
                        },
                    },
                    "required": ["result"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "ask_user",
                "description": "Ask clarification question and wait for answer.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "question": {"type": "string"},
                        "options": {"type": "array", "items": {"type": "string"}},
                        "default": {"type": "string"},
                    },
                    "required": ["question"],
                },
            },
        },
    ]


def _is_git_repo(working_dir: Path) -> bool:
    if (working_dir / ".git").exists():
        return True
    git = shutil.which("git")
    if not git:
        return False
    try:
        proc = subprocess.run(
            [git, "rev-parse", "--is-inside-work-tree"],
            cwd=str(working_dir),
            check=False,
            capture_output=True,
            text=True,
        )
        return proc.returncode == 0 and proc.stdout.strip() == "true"
    except OSError:
        return False


def _read_optional_instruction_files(working_dir: Path) -> List[str]:
    blocks: List[str] = []
    for name in ("AGENTS.md", "CLAUDE.md"):
        path = working_dir / name
        if path.exists() and path.is_file():
            try:
                content = path.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if content:
                blocks.append(
                    f"### Project Instructions ({name})\n\n{content[:4000]}"
                )
    return blocks


def collect_environment_block(working_dir: Path) -> str:
    info_lines = [
        "## Environment Context",
        f"- working_dir: {working_dir}",
        f"- os: {platform.system()} {platform.release()}",
        f"- shell: {os.environ.get('SHELL', 'unknown')}",
        f"- is_git_repo: {_is_git_repo(working_dir)}",
    ]
    instructions = _read_optional_instruction_files(working_dir)
    text = "\n".join(info_lines)
    if instructions:
        text += "\n\n" + "\n\n".join(instructions)
    return text.strip()


def build_system_prompt(
    working_dir: str,
    model: str,
    model_provider: str = "",
) -> str:
    wd = Path(working_dir).resolve()
    context: PromptContext = {
        "model": model,
        "model_provider": model_provider.strip().lower(),
        "working_dir": str(wd),
        "in_git_repo": _is_git_repo(wd),
    }
    composer = create_default_composer()
    base_prompt = composer.compose(context)
    env_block = collect_environment_block(wd)
    if not env_block:
        return base_prompt
    return f"{base_prompt}\n\n{env_block}"


def build_runtime_nudges(
    has_incomplete_todos: bool,
    completion_attempted_without_task_complete: bool,
) -> List[str]:
    """
    Simulate runtime dynamic directives injected after a turn.
    Mirrors the idea from the Rust ReAct loop: prompt can be adjusted mid-run.
    """
    nudges: List[str] = []
    if has_incomplete_todos:
        nudges.append(
            "You still have incomplete todos. Finish them before calling task_complete."
        )
    if completion_attempted_without_task_complete:
        nudges.append(
            "You attempted implicit completion. Use task_complete(result, status) explicitly."
        )
    return nudges


def main() -> None:
    parser = argparse.ArgumentParser(description="Standalone system prompt builder")
    parser.add_argument("--working-dir", default=".", help="Working directory path")
    parser.add_argument("--model", default="gpt-4o", help="Model id")
    parser.add_argument(
        "--provider",
        default="openai",
        help="Model provider, e.g. openai/anthropic",
    )
    parser.add_argument(
        "--show-tool-schemas",
        action="store_true",
        help="Print built-in standalone tool schemas after system prompt",
    )
    parser.add_argument(
        "--demo-nudges",
        action="store_true",
        help="Print sample runtime nudges (dynamic, per-iteration)",
    )
    args = parser.parse_args()

    prompt = build_system_prompt(
        working_dir=args.working_dir,
        model=args.model,
        model_provider=args.provider,
    )
    print(prompt)
    if args.show_tool_schemas:
        import json

        print("\n\n## Tool Schemas")
        print(json.dumps(build_tool_schemas(), ensure_ascii=False, indent=2))
    if args.demo_nudges:
        print("\n\n## Runtime Nudges (Demo)")
        sample = build_runtime_nudges(
            has_incomplete_todos=True,
            completion_attempted_without_task_complete=True,
        )
        for i, nudge in enumerate(sample, start=1):
            print(f"{i}. {nudge}")


if __name__ == "__main__":
    main()

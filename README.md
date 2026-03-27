# 轻量 ReAct Driver Demo（Python）

本项目是一个**独立运行**的轻量 ReAct driver 演示：`react_driver_demo.py` 内置 Mock LLM，走完整消息循环（turn 决策、工具执行、动态 nudge、`task_complete` 显式完成），不调用真实大模型 API。

同仓库中的 `prompt_builder.py` 提供配套能力——模块化拼装系统提示词、内置工具 schema、运行环境块与 `build_runtime_nudges`，可单独当 CLI 使用，也可被 driver 与业务代码 `import`。整体拆分方式可参考常见 Rust 版「结构化提示词 + 工具协议」。

**依赖**：仅 Python 标准库，无需 `pip install`。建议 **Python 3.7+**（使用 `dataclasses` 与 `from __future__ import annotations`）。

## 参考

- [OpenDev（opendev-to/opendev）](https://github.com/opendev-to/opendev)：开源终端编程智能体（Rust），compound AI 架构、结构化工作流与多模型绑定。本仓库是独立的轻量演示，与 OpenDev 无代码从属关系，仅在「结构化提示词 + 工具协议」思路上可作对照阅读。

## 特性

- **Driver**：轻量 ReAct 循环、工具名校验与必填参数校验、按轮次注入 nudge
- **提示词侧**：不依赖外部模板文件（内嵌在代码中）；模块化 section 注册 + 按上下文条件加载；自动附加运行环境（工作目录、OS、shell、是否 git）
- 内置 `task_complete` 结束协议（system 文案 + tool schema 双层约束）
- `prompt_builder.py` 可直接当脚本跑；核心函数也可被其他模块 `import`

## 项目结构

仓库根目录即全部源码（无子包目录名 `python_prompt_runtime`）：

| 文件 | 说明 |
|------|------|
| `prompt_builder.py` | 内置模板、composer、tool schemas、runtime nudges、CLI |
| `react_driver_demo.py` | 轻量 ReAct 循环（turn 决策、工具执行、nudge 注入、显式完成）；内置工具名校验与必填参数校验 |
| `__init__.py` | 聚合导出 API，便于后续打成可安装包时使用 |

以下命令均在**项目根目录**（与 `prompt_builder.py` 同级）执行。

## 快速运行

主入口——轻量 ReAct driver（内置 Mock LLM，不调用真实 API）：

```bash
python3 react_driver_demo.py \
  --query "请帮我演示一个ReAct流程" \
  --answer "继续" \
  --show-messages
```

配套：单独查看拼装后的系统提示词，或打印 tool schema / nudge 示例：

```bash
python3 prompt_builder.py --working-dir . --model gpt-4o --provider openai
```

```bash
python3 prompt_builder.py \
  --working-dir . \
  --model gpt-4o \
  --provider openai \
  --show-tool-schemas \
  --demo-nudges
```

## 作为模块调用

将项目根目录加入 `PYTHONPATH`（或在该目录下启动解释器），与 `react_driver_demo.py` 中的导入方式一致：

```python
from prompt_builder import (
    build_runtime_nudges,
    build_system_prompt,
    build_tool_schemas,
)
from react_driver_demo import DriverConfig, run_react_demo

result = run_react_demo(
    user_query="请帮我演示一个ReAct流程",
    working_dir=".",
    model="gpt-4o",
    provider="openai",
    simulated_user_answer="继续",
    config=DriverConfig(max_iterations=8),
)
print(result.content, result.completion_status)

prompt = build_system_prompt(
    working_dir=".",
    model="gpt-4o",
    model_provider="openai",
)
print(prompt)

schemas = build_tool_schemas()
nudges = build_runtime_nudges(
    has_incomplete_todos=True,
    completion_attempted_without_task_complete=True,
)
```

可选一行式（仅测 `build_system_prompt` 片段，无冗长输出）：

```bash
PYTHONPATH=. python3 -c "from prompt_builder import build_system_prompt; print(build_system_prompt('.', 'gpt-4o', 'openai')[:200])"
```

以编程方式跑通完整 driver 时，内部会打印 system prompt / tool schema 等调试信息；若只要可读的端到端演示，优先用上一节 `python3 react_driver_demo.py`。

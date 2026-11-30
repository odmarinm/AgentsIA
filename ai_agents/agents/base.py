"""The agent loop, shared by every agent in this project.

An "agent" here is: a model + a system prompt (its role and rules) + a set of tools.
The loop is:

    1. Send the task and the tool definitions to Claude.
    2. Claude answers with text and/or tool calls ("run_behave with tags @store").
    3. The SDK's tool runner executes those Python functions and sends the results back.
    4. Repeat until Claude answers without calling any tool (task finished)
       or the iteration limit is reached.

`client.beta.messages.tool_runner` implements steps 2-4; this module adds what a QA
team needs around it: a cap on iterations (cost control), a trace of every decision
(auditability), token usage, and handling of the stop reasons.
"""
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import anthropic

from ai_agents.config import AGENT_REPORTS_DIR, MODELS_WITH_FALLBACKS, PROMPTS_DIR, AgentSettings

MAX_TOKENS_PER_TURN = 16000
MAX_LOGGED_INPUT_CHARS = 300


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


@dataclass
class AgentRun:
    agent: str
    final_text: str = ""
    stop_reason: str | None = None
    turns: int = 0
    tool_calls: int = 0
    usage: dict[str, int] = field(default_factory=dict)
    trace_file: Path | None = None
    seconds: float = 0.0


class Trace:
    """Markdown log of what the agent thought and did, step by step."""

    def __init__(self, agent: str) -> None:
        AGENT_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.file = AGENT_REPORTS_DIR / f"{agent}-{stamp}-trace.md"
        self.file.write_text(f"# Trace: {agent} ({stamp})\n\n", encoding="utf-8")

    def write(self, text: str) -> None:
        with self.file.open("a", encoding="utf-8") as handle:
            handle.write(text + "\n")


def _short(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= MAX_LOGGED_INPUT_CHARS else text[:MAX_LOGGED_INPUT_CHARS] + "...\""


def run_agent(
    agent: str,
    system_prompt: str,
    task: str,
    tools: list[Any],
    settings: AgentSettings,
) -> AgentRun:
    client = anthropic.Anthropic()
    trace = Trace(agent)
    trace.write(f"## Task\n\n{task}\n\n## Model\n\n{settings.model} (effort: {settings.effort})\n\n## Steps\n")
    run = AgentRun(agent=agent, trace_file=trace.file)
    usage: dict[str, int] = {}
    started = time.monotonic()

    # Refusal fallback: if a safety classifier declines a turn, the API retries it on
    # another model inside the same call. Only some models accept the parameter.
    fallback_kwargs: dict[str, Any] = {}
    if settings.model in MODELS_WITH_FALLBACKS:
        fallback_kwargs = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}

    runner = client.beta.messages.tool_runner(
        model=settings.model,
        max_tokens=MAX_TOKENS_PER_TURN,
        system=system_prompt,
        # Prompt caching: the system prompt, tool definitions and the conversation so far
        # are re-sent every turn; caching them makes later turns much cheaper.
        cache_control={"type": "ephemeral"},
        output_config={"effort": settings.effort},
        max_iterations=settings.max_iterations,
        tools=tools,
        messages=[{"role": "user", "content": task}],
        **fallback_kwargs,
    )

    print(f"\n>>> Agent '{agent}' started ({settings.model}). Trace: {trace.file}\n", flush=True)
    last_message = None
    for message in runner:
        last_message = message
        run.turns += 1
        for key in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
            usage[key] = usage.get(key, 0) + (getattr(message.usage, key, 0) or 0)

        for block in message.content:
            if block.type == "text" and block.text.strip():
                print(f"[{agent}] {block.text.strip()}\n", flush=True)
                trace.write(f"**Agent:** {block.text.strip()}\n")
            elif block.type == "tool_use":
                run.tool_calls += 1
                print(f"[{agent}] -> tool {block.name}({_short(block.input)})", flush=True)
                trace.write(f"- Tool call `{block.name}`: `{_short(block.input)}`")

        if message.stop_reason == "refusal":
            trace.write("\n**Stopped: the model declined the request (refusal).**")
            break
        if message.stop_reason == "max_tokens":
            trace.write("\n**Warning: a turn hit max_tokens and was truncated.**")

    run.seconds = time.monotonic() - started
    run.usage = usage
    if last_message is not None:
        run.stop_reason = last_message.stop_reason
        run.final_text = "\n".join(b.text for b in last_message.content if b.type == "text").strip()
        if run.stop_reason == "tool_use":
            run.final_text += f"\n\n(Stopped after the limit of {settings.max_iterations} iterations.)"

    trace.write(
        f"\n## Result\n\n{run.final_text}\n\n## Metrics\n\n"
        f"- Turns: {run.turns}\n- Tool calls: {run.tool_calls}\n- Seconds: {run.seconds:.0f}\n"
        f"- Tokens: {json.dumps(usage)}\n"
    )
    print(
        f"\n<<< Agent '{agent}' finished: {run.turns} turns, {run.tool_calls} tool calls, "
        f"{run.seconds:.0f}s, tokens {usage}\n",
        flush=True,
    )
    return run

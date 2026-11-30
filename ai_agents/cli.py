"""Command line entry point:  python -m ai_agents <command>

  generate --resource store     Test Generation Agent writes new tests (asks before every write)
  run --tags @store             Run Behave (no AI) and refresh the Allure results
  analyze                       Failure Analysis Agent triages the failures of the last run
  pipeline --resource store     generate -> run the whole suite -> analyze the failures
"""
import argparse
import dataclasses
import json
import re
import sys

from ai_agents.config import get_agent_settings
from ai_agents.tools import allure_tools, behave_tools


def _settings(args: argparse.Namespace):
    settings = get_agent_settings()
    changes = {}
    if getattr(args, "auto_approve", False):
        changes["auto_approve"] = True
    if getattr(args, "model", None):
        changes["model"] = args.model
    if getattr(args, "max_iterations", None):
        changes["max_iterations"] = args.max_iterations
    return dataclasses.replace(settings, **changes)


def _flow_name(value: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", value):
        raise argparse.ArgumentTypeError("use lowercase letters, digits and _ (e.g. buy_pet)")
    return value


def _run_suite(tags: str | None) -> dict:
    print(f"\n>>> Running Behave (tags: {tags or 'all'})...", flush=True)
    summary = behave_tools.run_behave(tags)
    print(json.dumps({k: v for k, v in summary.items() if k != "output_tail"}, indent=1, ensure_ascii=False))
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ai_agents", description="Agentic AI for API test automation")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_agent_options(p: argparse.ArgumentParser) -> None:
        p.add_argument("--model", help="Claude model id (default: AI_MODEL in .env or claude-opus-5-5)")
        p.add_argument("--max-iterations", type=int, help="Max agent turns (cost control)")

    gen = sub.add_parser("generate", help="Generate tests for a resource or a business flow")
    target = gen.add_mutually_exclusive_group(required=True)
    target.add_argument("--resource", choices=["pet", "store", "user"], help="Cover one API resource")
    target.add_argument("--flow", help='Business flow in plain words, e.g. "create a pet, order it, check the order"')
    gen.add_argument("--name", type=_flow_name, help="Short name of the flow (becomes its tag), e.g. buy_pet")
    gen.add_argument("--instructions", default="", help="Extra instructions for the agent")
    gen.add_argument("--auto-approve", action="store_true", help="Autonomous mode: do not ask before writing")
    add_agent_options(gen)

    run = sub.add_parser("run", help="Run the Behave suite (no AI)")
    run.add_argument("--tags", default=None)

    analyze = sub.add_parser("analyze", help="Triage the failures of the last run with the Failure Analysis Agent")
    add_agent_options(analyze)

    pipe = sub.add_parser("pipeline", help="generate -> run -> analyze")
    pipe.add_argument("--resource", required=True, choices=["pet", "store", "user"])
    pipe.add_argument("--tags", default=None, help="Tags of the full run (default: everything)")
    pipe.add_argument("--auto-approve", action="store_true")
    add_agent_options(pipe)

    args = parser.parse_args(argv)

    if args.command == "run":
        summary = _run_suite(args.tags)
        return 0 if summary.get("exit_code") == 0 else 1

    # Imported here so `run` works without the anthropic package configured.
    from ai_agents.agents.failure_analyzer import analyze_failures
    from ai_agents.agents.test_generator import generate_tests

    settings = _settings(args)
    if args.command == "generate":
        if args.flow and not args.name:
            parser.error("--flow needs --name, e.g. --name buy_pet")
        run_result = generate_tests(args.resource, settings, args.instructions, flow=args.flow, name=args.name)
        print(run_result.final_text)
        return 0
    if args.command == "analyze":
        analyze_failures(settings)
        return 0
    if args.command == "pipeline":
        generate_tests(args.resource, settings)
        summary = _run_suite(args.tags)
        if summary.get("exit_code") != 0:
            analyze_failures(settings)
        else:
            print(allure_tools.generate_report())
        return 0
    return 1


def run_cli() -> int:
    import anthropic

    try:
        return main()
    except anthropic.AuthenticationError:
        print("\nERROR: the Claude API rejected the API key. Check ANTHROPIC_API_KEY in your .env file.")
    except TypeError as exc:
        if "authentication" not in str(exc):
            raise
        print("\nERROR: no Claude API key. Set ANTHROPIC_API_KEY in your .env file (see .env.example).")
    except anthropic.RateLimitError:
        print("\nERROR: rate limit reached on the Claude API. Wait a minute and try again.")
    except anthropic.APIConnectionError:
        print("\nERROR: could not connect to the Claude API. Check your internet connection.")
    return 2


if __name__ == "__main__":
    sys.exit(run_cli())

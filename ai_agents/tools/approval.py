"""Human-in-the-loop: a person approves every file the agent wants to write.

Semi-autonomous mode (default): the agent proposes, the human decides.
Autonomous mode (AI_AUTO_APPROVE=true or --auto-approve): every write is accepted,
but the guardrails in sandbox.py still apply.
"""
import difflib
import sys
from collections.abc import Callable

# (relative path, old content or None, new content) -> approved?
Approver = Callable[[str, str | None, str], bool]


def auto_approver(path: str, old: str | None, new: str) -> bool:
    print(f"  [auto-approved] write {path}", flush=True)
    return True


def console_approver(path: str, old: str | None, new: str) -> bool:
    """Show the diff and ask in the terminal. Without an interactive terminal, deny."""
    diff = difflib.unified_diff(
        (old or "").splitlines(keepends=True),
        new.splitlines(keepends=True),
        fromfile=f"a/{path}" if old is not None else "/dev/null",
        tofile=f"b/{path}",
    )
    print("\n" + "=" * 80)
    print(f"The agent wants to {'MODIFY' if old is not None else 'CREATE'}: {path}")
    print("=" * 80)
    print("".join(diff) or "(no changes)")
    if not sys.stdin.isatty():
        print("  No interactive terminal: write DENIED (use --auto-approve to allow).")
        return False
    answer = input(f"Approve write of {path}? [y/N]: ").strip().lower()
    return answer in {"y", "yes", "s", "si"}

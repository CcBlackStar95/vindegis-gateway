import subprocess
from dataclasses import dataclass
from pathlib import Path

MAX_OUTPUT = 16000


@dataclass
class CommandResult:
    returncode: int
    output: str


class ProcessError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def limit_output(value: str, max_output: int = MAX_OUTPUT) -> str:
    value = value.strip()
    if len(value) <= max_output:
        return value
    return value[:max_output] + "\n... output truncated"


def run_process(
    binary: str,
    args: list[str],
    *,
    timeout: int,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    max_output: int = MAX_OUTPUT,
) -> CommandResult:
    try:
        completed = subprocess.run(
            [binary, *args],
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise ProcessError(f"command not found: {binary}") from exc
    except subprocess.TimeoutExpired as exc:
        output = (exc.stdout or "") + (exc.stderr or "")
        return CommandResult(
            124,
            limit_output(f"command timed out after {timeout}s\n{output}", max_output),
        )
    return CommandResult(
        completed.returncode,
        limit_output((completed.stdout or "") + (completed.stderr or ""), max_output),
    )

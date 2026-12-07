# CyberLab Agent v4.0
# executor/shell_runner.py
# DNI-9 S4: أضيفت قائمة حظر لأوامر مدمّرة كطبقة دفاع مستقلة (defense in depth)

import subprocess
import shlex
from time import monotonic
from lab_v4_dev.core.config import HARD_LIMITS

class DangerousCommandError(Exception):
    pass


_SHELL_OPERATORS = {"|", "||", ";", "&&", ">", ">>", "<", "2>", "2>>"}


def _parse_command(command: str) -> list[str]:
    """Parse one executable command without invoking a shell."""
    if any(marker in command for marker in ("$((", "$(", "`")):
        raise ValueError("shell command substitution is not supported")
    argv = shlex.split(command, posix=True)
    if not argv:
        raise ValueError("empty command")
    if any(token in _SHELL_OPERATORS for token in argv):
        raise ValueError("shell operators are not supported; submit one command at a time")
    return argv

def is_dangerous(command: str) -> bool:
    from lab_v4_dev.core.security_guard import is_dangerous as guard_is_dangerous

    return guard_is_dangerous(command)

def run_shell(command: str, timeout: int = None, cancel_event=None) -> dict:
    from lab_v4_dev.core.security_guard import check_command

    security = check_command(command)
    if not security.get("safe", False):
        return {
            "status": "blocked",
            "stdout": "",
            "stderr": "DNI-9 Security: " + security.get(
                "reason", "الأمر مرفوض من حارس الأمان"
            ),
            "code": -1,
            "security": security,
        }

    if timeout is None:
        timeout = HARD_LIMITS["task_timeout_sec"]

    try:
        argv = _parse_command(command)

        # Preserve the established subprocess.run path for ordinary callers.
        # Popen polling is used only when a live cancellation signal is present.
        if cancel_event is None:
            result = subprocess.run(
                argv,
                shell=False,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if result.returncode != 0:
                return {
                    "status": "failed",
                    "stdout": result.stdout.strip(),
                    "stderr": result.stderr.strip(),
                    "code": result.returncode,
                }
            return {
                "status": "ok",
                "stdout": result.stdout.strip(),
                "stderr": result.stderr.strip(),
                "code": result.returncode,
            }

        if cancel_event.is_set():
            return {
                "status": "aborted",
                "stdout": "",
                "stderr": "cancelled before process start",
                "code": -1,
            }

        process = subprocess.Popen(
            argv,
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = monotonic() + float(timeout)

        while True:
            if process.poll() is not None:
                stdout, stderr = process.communicate()
                break

            if cancel_event is not None and cancel_event.is_set():
                process.terminate()
                try:
                    stdout, stderr = process.communicate(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()
                    stdout, stderr = process.communicate()
                return {
                    "status": "aborted",
                    "stdout": (stdout or "").strip(),
                    "stderr": (stderr or "").strip() or "cancelled",
                    "code": -1,
                }

            remaining = deadline - monotonic()
            if remaining <= 0:
                process.kill()
                stdout, stderr = process.communicate()
                return {
                    "status": "timeout",
                    "stdout": (stdout or "").strip(),
                    "stderr": f"timeout after {timeout}s",
                    "code": -1,
                }

            try:
                stdout, stderr = process.communicate(
                    timeout=min(0.1, remaining)
                )
                break
            except subprocess.TimeoutExpired:
                continue

        if process.returncode != 0:
            return {
                "status": "failed",
                "stdout": (stdout or "").strip(),
                "stderr": (stderr or "").strip(),
                "code": process.returncode,
            }

        return {
            "status": "ok",
            "stdout": (stdout or "").strip(),
            "stderr": (stderr or "").strip(),
            "code": process.returncode,
        }
    except subprocess.TimeoutExpired:
        return {
            "status": "timeout",
            "stdout": "",
            "stderr": f"timeout after {timeout}s",
            "code": -1,
        }
    except ValueError as e:
        return {
            "status": "blocked",
            "stdout": "",
            "stderr": f"DNI-9 Security: {e}",
            "code": -1,
        }
    except Exception as e:
        return {
            "status": "failed",
            "stdout": "",
            "stderr": str(e),
            "code"  : -1,
        }

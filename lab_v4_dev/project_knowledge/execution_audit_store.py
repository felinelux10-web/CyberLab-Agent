"""
PIE-009B — Execution Audit Store

المسؤولية:
- حفظ واسترجاع سجل التدقيق.
"""

import json
import os
from pathlib import Path


_DEFAULT_PATH = object()


class ExecutionAuditStore:

    def __init__(self, path=_DEFAULT_PATH):
        if path is _DEFAULT_PATH:
            configured_path = "execution_audit.json"
            runtime_dir = os.environ.get("CYBERLAB_TEST_RUNTIME_DIR")
            if runtime_dir:
                configured_path = str(
                    Path(runtime_dir) / "execution_audit.json"
                )
            self.path = Path(configured_path)
        else:
            # Explicit paths are caller-owned (e.g. tmp_path in tests).
            self.path = Path(path)

    def save(self, logs):

        self.path.write_text(
            json.dumps(
                logs,
                indent=2,
                ensure_ascii=False
            ),
            encoding="utf-8"
        )

        return {
            "status": "saved",
            "count": len(logs),
        }

    def load(self):

        if not self.path.exists():
            return []

        return json.loads(
            self.path.read_text(
                encoding="utf-8"
            )
        )

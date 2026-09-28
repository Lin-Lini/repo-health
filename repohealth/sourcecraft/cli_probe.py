"""Read-only SourceCraft CLI check for the operator's deployment audit."""
from __future__ import annotations

import shutil
import subprocess
from typing import Any


def probe_cli(repo: str, *, executable: str = "src", timeout: int = 30) -> dict[str, Any]:
    org, separator, slug = repo.partition("/")
    if not separator or not org or not slug or "/" in slug:
        raise ValueError("ожидается репозиторий в формате org/slug")
    if shutil.which(executable) is None:
        return {"status": "fail", "repo": repo, "reason": "SourceCraft CLI не установлен"}
    for endpoint in ("user", f"repos/{org}/{slug}"):
        try:
            result = subprocess.run(
                [executable, "api", endpoint, "--silent"],
                capture_output=True, text=True, timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired:
            return {"status": "fail", "repo": repo, "reason": f"CLI не ответил за {timeout} с"}
        except OSError:
            return {"status": "fail", "repo": repo, "reason": "не удалось запустить SourceCraft CLI"}
        if result.returncode:
            return {"status": "fail", "repo": repo, "reason": f"запрос CLI к {endpoint} завершился с ошибкой"}
    return {"status": "ok", "repo": repo, "checks": ["user", "repository"]}

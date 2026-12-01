"""数据源三态：live（真机命令/sysfs）/ fixture（离线快照目录）/ 报错。

所有 collector 只通过 Source 拿文本，不直接 subprocess —— 这样解析层
在 Windows 上就能拿 v620 快照全量测试。
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


class Source:
    """live=True 在 Linux 真机执行；否则从 fixture 目录读 <name>.txt。"""

    def __init__(self, fixture_dir: str | None = None):
        self.fixture_dir = Path(fixture_dir) if fixture_dir else None
        self.live = fixture_dir is None
        if self.live and os.name != "posix":
            raise RuntimeError("非 Linux 且未给 --fixtures，无法采集；用 --fixtures probes/v620 离线跑")

    # ---- 命令输出 ----
    def cmd(self, name: str, argv: list[str], timeout: int = 20) -> str:
        if not self.live:
            p = self.fixture_dir / f"{name}.txt"
            if not p.exists():
                return ""
            return p.read_text(encoding="utf-8", errors="replace")
        try:
            r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                               env={**os.environ, "LC_ALL": "C", "LANG": "C"})
            return (r.stdout or "") + (r.stderr or "")
        except Exception as e:  # 命令缺失/超时 → 空文本，上层显示"不可用"
            return f"__ERROR__ {e}"

    # ---- sysfs 单文件（fixture 模式下不可用，返回空）----
    def sysfs(self, path: str) -> str:
        if not self.live:
            return ""
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace").strip()
        except Exception:
            return ""

    def has(self, name: str) -> bool:
        """fixture: 文件存在；live: PATH 里有。"""
        if not self.live:
            return (self.fixture_dir / f"{name}.txt").exists()
        from shutil import which
        return which(name) is not None


class RecordingSource:
    """透传 live 采集源，同时把每段记成 name→(argv, timeout, 文本)。

    cli/GUI 的「采集探针快照」用它跑一遍 full_report，就能把全部探针段原样
    落成 fixture 目录（<name>.txt），拿回 Windows 即可离线回归，不重复维护探针表。
    """

    def __init__(self):
        self.inner = Source()
        self.calls: dict[str, tuple] = {}
        self.live = True
        self.fixture_dir = None  # collect_system 等会读；live 语义

    def cmd(self, name: str, argv: list[str], timeout: int = 20) -> str:
        text = self.inner.cmd(name, argv, timeout)
        self.calls[name] = (argv, timeout)   # 只记命令；save 时干净重采（避开 stderr 混入/超时污染）
        return text

    def sysfs(self, path: str) -> str:
        return self.inner.sysfs(path)

    def has(self, name: str) -> bool:
        return self.inner.has(name)

    def save(self, out_dir: str) -> int:
        """按录下的命令重采一遍写成 fixture 目录（stdout+stderr 原样），返回段数。"""
        import json as _json
        import subprocess
        from datetime import datetime
        from pathlib import Path
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
        for name, (argv, timeout) in sorted(self.calls.items()):
            try:
                r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
                text = (r.stdout or "") + (r.stderr or "")
            except Exception as e:
                text = f"__ERROR__ {e}"
            (out / f"{name}.txt").write_text(text, encoding="utf-8")
        (out / "_meta.json").write_text(_json.dumps(
            {"captured_at": datetime.now().isoformat(timespec="seconds"),
             "sections": sorted(self.calls)}, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(self.calls)

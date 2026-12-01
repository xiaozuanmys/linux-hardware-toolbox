"""从 toolbox/version.py 生成 CHANGELOG.md（版本记录只有一个真源，不手抄两遍）。

用法: .venv/Scripts/python.exe tools/mk_changelog.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from toolbox import version as V  # noqa: E402

lines = [f"# {V.NAME_CN}（{V.NAME_EN}）更新记录", "",
         f"> 当前版本 **v{V.VERSION}**（{V.RELEASE_DATE}）｜{V.TAGLINE}", "",
         "本文件由 `tools/mk_changelog.py` 从 `toolbox/version.py` 生成，不要手改。", ""]
for r in V.RELEASES:
    lines.append(f"## v{r['v']} — {r['date']}")
    lines += [f"- {n}" for n in r["notes"]]
    lines.append("")
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "CHANGELOG.md")
open(out, "w", encoding="utf-8", newline="\n").write("\n".join(lines))
print("written", out, len(V.RELEASES), "个版本")

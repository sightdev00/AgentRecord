#!/usr/bin/env python3
"""
Scan AgentRecord/worklogs/YYYY-MM/*.md and generate worklogs/README.md.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKLOGS_DIR = REPO_ROOT / "worklogs"


def parse_worklog(path: Path) -> tuple[str, str, str, str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    title = path.stem
    date = "-"
    agent = "-"
    status = "-"

    for line in text.splitlines():
        if line.startswith("# ") and title == path.stem:
            title = line[2:].strip()
        elif m := re.match(r"^- \*\*日期\*\*：(.+)$", line.strip()):
            date = m.group(1).strip()
        elif m := re.match(r"^- \*\*执行 Agent\*\*：(.+)$", line.strip()):
            agent = m.group(1).strip()
        elif m := re.match(r"^- \*\*验证状态\*\*：(.+)$", line.strip()):
            status = m.group(1).strip()

    return title, date, agent, status


def main() -> None:
    WORKLOGS_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    month_dirs = sorted(
        [d for d in WORKLOGS_DIR.iterdir() if d.is_dir() and re.match(r"^\d{4}-\d{2}$", d.name)],
        key=lambda p: p.name,
        reverse=True,
    )

    lines = [
        "# 多 Agent 工作记录索引",
        "",
        f"> 自动更新时间：{now}（由 [`scripts/update_worklog_index.py`](../scripts/update_worklog_index.py) 维护）",
        "",
    ]

    if not month_dirs:
        lines.append("暂无工作记录。")
    else:
        for mdir in month_dirs:
            files = sorted(mdir.glob("*.md"), key=lambda p: p.name, reverse=True)
            if not files:
                continue
            lines.extend(
                [
                    f"## {mdir.name}",
                    "",
                    "| 日期 | 执行 Agent | 任务 | 验证状态 |",
                    "| --- | --- | --- | --- |",
                ]
            )
            for f in files:
                title, date, agent, status = parse_worklog(f)
                rel = f"{mdir.name}/{f.name}"
                lines.append(f"| {date} | {agent} | [{title}](./{rel}) | {status} |")
            lines.append("")

    (WORKLOGS_DIR / "README.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""合併前檢查：某個排程工作的程式，在「那個工作實際安裝的套件」下能不能載入（PR Checks 用，2026-12-30 起）
12/30 08:41「融券最後回補日隔天放空」盤中沒啟動：借用的共用函式改版後多 import numpy，flow-live 沒裝 → 被 try 吞掉，只在 log 留一行。
做法：讀 workflow 裡 python 執行的 scripts/*.py 當入口；入口本身，加上入口裡任何地方（含函式內）import 的本地模組，
全部實際 import 一次（模組頂層的 import 會跟著執行）。缺套件就列出來並 exit 1。
用法：python3 scripts/check_job_imports.py .github/workflows/flow-live.yml [--pip]   # --pip 只印這個工作要裝的套件
"""
import ast
import importlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "scripts"
LOCAL = {p.stem for p in S.glob("*.py")}


def pip_pkgs(txt: str) -> list[str]:
    out = []
    for m in re.finditer(r"pip install ([^\n|&;]+)", txt):
        toks = m.group(1).split()
        for i, t in enumerate(toks):
            if "${{" in t or "'" in t or "(" in t or t.startswith("-") and t != "-r":
                continue
            out.append(t)
    return out


def entries(txt: str) -> list[str]:
    return sorted(set(re.findall(r"scripts/([A-Za-z0-9_]+)\.py", txt)) & LOCAL)


def local_imports(mod: str) -> set[str]:
    src = (S / f"{mod}.py").read_text(encoding="utf-8")
    lines = src.splitlines()
    tree = ast.parse(src)
    names = set()
    for n in ast.walk(tree):
        if hasattr(n, "lineno") and "check-imports: skip" in lines[n.lineno - 1]:
            continue   # 只在手動維護模式用的 import（排程不會跑到），行尾註明就不檢查
        if isinstance(n, ast.Import):
            names |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            names.add(n.module.split(".")[0])
        elif isinstance(n, ast.Call) and getattr(n.func, "id", "") == "__import__" and n.args and isinstance(n.args[0], ast.Constant):
            names.add(str(n.args[0].value).split(".")[0])
    return names & LOCAL


def matrix() -> int:
    """PR Checks 用：照「安裝的套件」把 workflow 分組，同一組只裝一次套件 → 印 GitHub matrix JSON"""
    import json
    groups: dict[str, list[str]] = {}
    for wf in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        if wf.name in ("research.yml", "deploy-pages.yml", "checks.yml"):
            continue
        txt = wf.read_text(encoding="utf-8")
        if not entries(txt):
            continue
        groups.setdefault(" ".join(pip_pkgs(txt)), []).append(str(wf.relative_to(ROOT)))
    print(json.dumps({"include": [{"pip": k, "wfs": " ".join(v), "name": " ".join(Path(x).stem for x in v)[:80]} for k, v in groups.items()]}, ensure_ascii=False))
    return 0


def main():
    if sys.argv[1] == "--matrix":
        return matrix()
    wf = Path(sys.argv[1])
    txt = wf.read_text(encoding="utf-8")
    if "--pip" in sys.argv:
        print(" ".join(pip_pkgs(txt)))
        return 0
    sys.path.insert(0, str(S))
    mods = set()
    for e in entries(txt):
        mods |= {e} | local_imports(e)
    bad = []
    for m in sorted(mods):
        try:
            importlib.import_module(m)
        except ModuleNotFoundError as ex:
            if ex.name and ex.name.split(".")[0] not in LOCAL:
                bad.append(f"{m}：缺套件 {ex.name}")
        except Exception as ex:  # noqa: BLE001  其他錯（例如缺環境變數）不在這裡管
            print(f"（略過 {m}：{type(ex).__name__}）")
    print(f"{wf.name}：檢查 {len(mods)} 個模組，裝了 {' '.join(pip_pkgs(txt)) or '（沒有）'}")
    for b in bad:
        print(f"::error::{wf.name} {b}（這個工作沒裝，跑到時會失敗或被略過）")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

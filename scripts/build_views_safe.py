#!/usr/bin/env python3
"""排程用的 build_views：一段出錯不拖垮其他段（營運，2026-12-30 起）
build_views.py（網站的檔）是一長串依序建置；中間一段丟錯，後面的段全部沒建，
連帶 85g 早盤、晚間當沖名單、盤前快報等推播讀不到檔（12/29 23:51 測試觀察頁讀錯格式就這樣）。
這裡把 build_views.py 頂層和 __main__ 區塊的每一句分開執行：出錯的記下來、其他照跑。
- 出錯的段寫進 public/data/build_errors.json（推播會在訊息最後標「網站資料有幾段沒建好」）
- 有任何一段出錯就 exit 1：workflow 的那一步標失敗、最後發 Telegram，錯不會被藏起來
- public/data 不在 git 裡（每次重建），沒建好的段是「沒有檔」，不會悄悄讀到舊的
"""
import ast
import json
import re
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "scripts" / "build_views.py"
OUT = ROOT / "public" / "data" / "build_errors.json"


def _is_main(node) -> bool:
    t = getattr(node, "test", None)
    return isinstance(node, ast.If) and isinstance(t, ast.Compare) and getattr(t.left, "id", "") == "__name__"


def main() -> int:
    sys.path.insert(0, str(SRC.parent))
    tree = ast.parse(SRC.read_text(encoding="utf-8"), filename=str(SRC))
    ns = {"__name__": "build_views", "__file__": str(SRC), "__builtins__": __builtins__}
    errors = []

    def run(stmts, where):
        for st in stmts:
            seg = ast.get_source_segment(SRC.read_text(encoding="utf-8"), st) or ""
            m = re.match(r"[A-Za-z_][\w.]*", seg.strip()) if seg else None
            label = (m.group(0).removesuffix(".build") if m else seg.splitlines()[0][:60]) if seg else f"第 {st.lineno} 行"
            try:
                exec(compile(ast.Module(body=[st], type_ignores=[]), str(SRC), "exec"), ns)
            except SystemExit as e:   # 有的 build 會 sys.exit；非 0 算錯
                if e.code not in (None, 0):
                    errors.append({"where": where, "step": label, "line": st.lineno, "error": f"SystemExit {e.code}"})
            except BaseException as e:  # noqa: BLE001
                tb = traceback.format_exc().strip().splitlines()
                errors.append({"where": where, "step": label, "line": st.lineno, "error": f"{type(e).__name__}: {e}"[:300]})
                print(f"⚠️ build_views 這段出錯、其他照跑：{label}\n" + "\n".join(tb[-6:]), file=sys.stderr, flush=True)

    t0 = time.time()
    top = [n for n in tree.body if not _is_main(n)]
    mains = [n for n in tree.body if _is_main(n)]
    run(top, "載入")
    for m in mains:
        run(m.body, "建置")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M"), "errors": errors}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"build_views_safe：{len(top) + sum(len(m.body) for m in mains)} 段，出錯 {len(errors)} 段，{time.time() - t0:.0f} 秒", flush=True)
    for e in errors:
        print(f"::error::build_views {e['step']}（第 {e['line']} 行）：{e['error']}", flush=True)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

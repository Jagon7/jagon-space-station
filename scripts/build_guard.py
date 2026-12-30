"""網站資料建置的「一步出錯不拖垮全部」（網站，2026-12-30 使用者「最近很多錯誤 請避免並修正」）。

build_views.py 的每一步、build_dt_extra.py 的每個子步驟都用 run() 包起來：
- 出錯：印 ::error::（GitHub Actions 會標紅）、記到 ERRORS，其他步照跑；這一步的舊檔案留著（部署時 public/data 從上一版快取還原）。
- 全部跑完 write_status() 寫 public/data/build_status.json（哪一步錯、錯誤訊息、這一步上次成功的時間），網站每頁上方會顯示。
- exit_code()：有錯就是 1（排程直接呼叫 build_views 照樣失敗、不藏錯）；只有環境變數 BUILD_KEEP_GOING=1（deploy-pages 用）才回 0，
  讓其他頁照常部署，deploy-pages 部署完再把 job 標成失敗並發 Telegram。
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

TPE = timezone(timedelta(hours=8))
ERRORS: list[dict] = []
OK: list[str] = []


def _now() -> str:
    return datetime.now(TPE).isoformat(timespec="minutes")


def run(name: str, fn, *args, **kw) -> bool:
    """執行一步；出錯不往外丟，記下來。回傳是否成功。"""
    try:
        fn(*args, **kw)
    except Exception as e:  # noqa: BLE001 — 任何錯都要接住，其他步才能照跑
        msg = f"{type(e).__name__}: {e}"
        print(f"::error::網站資料「{name}」建置失敗：{msg}", flush=True)
        traceback.print_exc()
        ERRORS.append({"step": name, "error": msg[:300], "at": _now()})
        return False
    OK.append(name)
    return True


def mod(name: str):
    """延後 import：某個 build_*.py 有語法錯誤時只影響它自己那一步。"""
    return importlib.import_module(name)


def write_status(out: Path, labels: dict[str, str] | None = None) -> dict:
    """public/data/build_status.json：沿用上一版（快取還原）的 lastOk，更新這次成功的步驟。"""
    p = out / "build_status.json"
    try:
        prev = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = {}
    now = _now()
    last = {**(prev.get("lastOk") or {}), **{n: now for n in OK}}
    labels = labels or {}
    errs = [{**e, "label": labels.get(e["step"], e["step"]), "lastOk": last.get(e["step"])} for e in ERRORS]
    doc = {"updatedAt": now, "errors": errs, "lastOk": last}
    out.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    if errs:
        print(f"::error::網站資料有 {len(errs)} 步失敗：" + "、".join(f"{e['label']}（{e['error'][:80]}）" for e in errs), flush=True)
    else:
        print("網站資料：全部步驟成功")
    return doc


def exit_code() -> int:
    return 1 if ERRORS and os.environ.get("BUILD_KEEP_GOING") != "1" else 0


if __name__ == "__main__":
    sys.exit(0)

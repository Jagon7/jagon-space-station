#!/usr/bin/env python3
"""排程工作出錯時發一則 Telegram（營運，2026-12-30 起）
用法：python3 scripts/ops_alert.py "工作名稱" "哪一步" [log 檔]
log 檔有給就附最後一行錯誤。只發通知，不吞錯：呼叫的 workflow 之後還是要 exit 1，GitHub 照樣顯示失敗。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def last_error(p: str | None) -> str:
    if not p or not Path(p).exists():
        return ""
    lines = [x.strip() for x in Path(p).read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
    for x in reversed(lines):
        if "Error" in x or "Exception" in x:
            return x[:300]
    return lines[-1][:300] if lines else ""


def main():
    job, step = sys.argv[1], sys.argv[2]
    err = last_error(sys.argv[3] if len(sys.argv) > 3 else None)
    import notify
    from line_flex import Msg
    m = Msg("🛠 排程出錯", f"{job}・{step}", accent="#DC2626")
    import json
    for f in ("build_errors.json", "build_status.json"):   # 建網站資料：列出是哪幾段沒建好
        try:
            errs = json.loads((Path(__file__).resolve().parents[1] / "public" / "data" / f).read_text(encoding="utf-8")).get("errors") or []
        except (OSError, ValueError, AttributeError):
            continue
        for e in errs[:5]:
            if isinstance(e, dict):
                m.line(f"沒建好：{e.get('label') or e.get('step') or e.get('name')}｜{str(e.get('error') or '')[:150]}")
        if errs:
            err = ""
            break
    if err:
        m.line(f"錯誤：{err}")
    m.line("營運會修；這一步之後的推播照常發，網站資料可能停在上一版")
    notify.send_telegram(m)


if __name__ == "__main__":
    main()

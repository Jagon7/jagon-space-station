#!/usr/bin/env python3
"""盤中監控看門狗（營運，2026-12-30 起）：盤中幾個時點檢查 flow-live 工作是不是還在跑，沒在跑就發 Telegram。
只通知、不自動重啟：重啟會重複推開盤訊號、停損狀態在記憶體裡會遺失，訂閱逐筆也會多吃永豐流量，這三件事還沒測過。
兩種情況：
- flow-live.yml 最後一步（--early）：flow_live 程式在 13:30 前就結束了（當掉、被殺）→ 馬上通知。
- 另外排程 flow-watch.yml（--check）：查 GitHub 今天的 flow-live 有沒有正在跑（整台機器掛了、沒啟動，上面那步也跑不到）。
休市日不檢查。
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

TPE = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def trading_day(d) -> bool:
    try:
        hol = set(json.loads((ROOT / "data" / "calendar.json").read_text(encoding="utf-8")).get("holidays", []))
    except (OSError, ValueError):
        hol = set()
    return d.weekday() < 5 and d.isoformat() not in hol


def alert(title: str, body: str):
    import notify
    from line_flex import Msg
    m = Msg(title, f"{datetime.now(TPE):%m/%d %H:%M}", accent="#DC2626")
    m.line(body)
    m.line("停掉的期間：盤中推播、停損提醒、13:15 量價齊揚／創新高、資金流向頁都不會更新；模擬單是另一個工作、不受影響。營運會處理")
    notify.send_telegram(m)


def running_today(now) -> tuple[bool, str]:
    import requests
    h = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"} if os.environ.get("GITHUB_TOKEN") else {}
    repo = os.environ.get("GITHUB_REPOSITORY", "Jagon7/jagon-space-station")
    r = requests.get(f"https://api.github.com/repos/{repo}/actions/workflows/flow-live.yml/runs?per_page=10", headers=h, timeout=20)
    r.raise_for_status()
    today = now.date().isoformat()
    runs = [x for x in r.json()["workflow_runs"]
            if datetime.fromisoformat(x["created_at"].replace("Z", "+00:00")).astimezone(TPE).date().isoformat() == today]
    if any(x["status"] == "in_progress" for x in runs):
        return True, ""
    if not runs:
        return False, "今天還沒有啟動"
    last = runs[0]
    return False, f"今天的執行已經結束（{last['status']}／{last.get('conclusion') or '-'}，最後更新 {datetime.fromisoformat(last['updated_at'].replace('Z', '+00:00')).astimezone(TPE):%H:%M}）"


def main() -> int:
    now = datetime.now(TPE)
    if not trading_day(now.date()):
        print("休市日，不檢查")
        return 0
    if "--early" in sys.argv:
        if (now.hour, now.minute) < (13, 30):
            alert("🛠 盤中監控提早停了", f"{now:%H:%M} 程式結束（應該跑到 13:35）；原因看 GitHub 的 Intraday Money Flow log")
            return 1
        print("正常收盤結束")
        return 0
    if not ((9, 0) <= (now.hour, now.minute) < (13, 30)):
        print("不在盤中，不檢查")
        return 0
    try:
        ok, why = running_today(now)
    except Exception as e:  # noqa: BLE001
        ok, why = False, f"查不到 GitHub 上有沒有在跑（{type(e).__name__}）"
    print("盤中監控", "正在跑" if ok else why)
    if not ok:
        alert("🛠 盤中監控沒在跑", why)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

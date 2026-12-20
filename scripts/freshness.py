#!/usr/bin/env python3
"""
資料新鮮度檢查：每個資料源的最新日期，對照「今天應該有的交易日」，落後就列出來

每天晚上所有排程跑完後（Cloudflare 23:10）執行：
  - 寫 data/freshness.json（網站「資料健檢」頁顯示）
  - 有任何一項落後 → LINE 通知（同一天同樣的落後項目只通知一次）
用法：python scripts/freshness.py [--alert] [--final] [--dry-run]
落後（--alert，全部檢查時）：先重跑負責的 workflow（RERUN；寫 GITHUB_OUTPUT rerun=…，freshness.yml 觸發並等跑完），
  再用 --final 檢查一次，結果發 Telegram（不佔 LINE）：補齊 →「✅ 已自動重跑，現在正常」；還落後 →「⚠️ 自動重跑後仍落後」
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
TPE = timezone(timedelta(hours=8))
STATE = DATA / "notify" / "freshness-alerted.json"
PENDING = DATA / "notify" / "freshness-pending.json"
# 落後 → 重跑哪個 workflow（通知類不重跑：晚發的推播沒用；盤中資金流收盤後補不回來）
RERUN = [
    (lambda r: r["cat"] == "結算", "settlement.yml"),
    (lambda r: "建倉成本" in r["name"], "active-cost.yml"),
    (lambda r: r["cat"] == "ETF", "fetch-etf.yml"),
    (lambda r: r["cat"] == "訂單流", "orderflow-ticks.yml"),
    (lambda r: r["cat"] == "網站", "deploy-pages.yml"),
    (lambda r: r["cat"] in ("行情", "籌碼"), "fetch.yml"),
]


def load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def last_file(d: str) -> str | None:
    fs = sorted(p.stem for p in (DATA / d).glob("20*.json")) if (DATA / d).exists() else []
    return fs[-1] if fs else None


def trading_days_back(today: date, hol: set[str], n: int = 10) -> list[str]:
    out, d = [], today
    while len(out) < n:
        if d.weekday() < 5 and d.isoformat() not in hol:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return out


def checks(now: datetime) -> tuple[str, list[dict]]:
    hol = set(load(DATA / "calendar.json", {}).get("holidays", []))
    tdays = trading_days_back(now.date(), hol)
    today_trading = tdays[0] == now.date().isoformat()
    mins = now.hour * 60 + now.minute

    def expect(ready: str) -> str:
        """這項資料在今天 ready 時刻之後才算應該有今天的；之前看前一個交易日"""
        h, m = map(int, ready.split(":"))
        return tdays[0] if today_trading and mins >= h * 60 + m else (tdays[1] if today_trading else tdays[0])

    daily = sorted((DATA / "daily").glob("20*.json"))
    dq = dm = dmamt = None
    for p in reversed(daily[-5:]):
        d = load(p, {})
        dq = dq or (d.get("date") if d.get("q") else None)
        dm = dm or (d.get("date") if d.get("m") else None)
        dmamt = dmamt or (d.get("date") if (d.get("off") or {}).get("twse", {}).get("mAmt") else None)

    # 主動式 ETF 每日持股：抓到今天的檔數
    act = [p for p in (DATA / "etf" / "holdings").glob("*A.json")]
    act_dates = [((load(p, {}) or {}).get("snapshots") or [{}])[-1].get("date") for p in act]
    act_latest = max([d for d in act_dates if d] or [None]) if act_dates else None
    ac = load(DATA / "etf" / "active_cost.json", {}) or {}
    ac_asof = max([e.get("asof") for e in (ac.get("etfs") or {}).values()] or [None])
    of = load(DATA / "orderflow" / "features.json", {}) or {}
    sent = lambda f: (load(DATA / "notify" / f, {}) or {}).get("sent", [])  # noqa: E731
    fut = load(DATA / "futures" / "daily.json", {}) or {}
    fut_last = max(fut) if isinstance(fut, dict) and fut else max(re.findall(r"20\d\d-\d\d-\d\d", json.dumps(fut)) or [None])

    items = [
        # (類別, 名稱, 最新日期, 何時之後該有今天)
        ("行情", "收盤行情（上市＋上櫃）", dq, "15:30"),
        ("行情", "成交排行", last_file("ranking"), "15:30"),
        ("籌碼", "三大法人", last_file("insti"), "18:30"),
        ("籌碼", "期貨籌碼", fut_last, "18:30"),
        ("籌碼", "個股融資融券", dm, "21:50"),
        ("籌碼", "官方融資金額（大盤維持率）", dmamt, "21:50"),
        ("籌碼", "分點買賣超", last_file("broker"), "20:30"),
        ("籌碼", "結算策略（期交所大額交易人）", last_file("settlement/lt"), "18:30"),
        ("盤中", "即時資金流（收盤存檔）", last_file("flow"), "13:45"),
        ("訂單流", "逐筆訂單流特徵", max(of.get("days") or {"": 0}) or None, "15:00"),
        ("ETF", f"主動式 ETF 持股（{sum(d == act_latest for d in act_dates)}/{len(act)} 檔到 {act_latest or '—'}）", act_latest, "21:40"),
        ("ETF", "主動 ETF 建倉成本（停損監控）", ac_asof, "22:40"),
        ("通知", "盤前快報", (sent("morning-sent.json") or [None])[-1], "08:10"),
        ("通知", "黑K標的（85g 等當沖）", (sent("g85-sent.json") or [None])[-1], "08:40"),
        ("通知", "ETF 持股變化", (sent("etf-sent.json") or [None])[-1], "20:10"),
        ("通知", "分點大額進出", (sent("broker-sent.json") or [None])[-1], "20:10"),
        ("通知", "主動 ETF 停損＋融資斷頭", (sent("active-sent.json") or [None])[-1], "22:50"),
    ]
    # 網站本身：抓線上的 home.json，看最後一次成功部署是哪天（部署失敗不寄信，靠這裡抓連續失敗）
    site = os.environ.get("SITE_URL", "").rstrip("/")
    if site:
        try:
            import requests
            up = requests.get(f"{site}/data/home.json", timeout=30).json().get("updatedAt", "")[:10] or None
        except Exception:  # noqa: BLE001
            up = None
        items.append(("網站", "網站部署（Cloudflare）", up, "00:00"))
        try:
            sj = requests.get(f"{site}/data/settlement.json", timeout=30).json()
            # 收盤、期交所大額交易人、三大法人（自營商）、當沖都要到當天才算
            ks = ("date", "ltDate", "instiDate", "dtDate")
            sd = min(sj[k] for k in ks) if all(sj.get(k) for k in ks) else None
        except Exception:  # noqa: BLE001
            sd = None
        items.append(("結算", "結算策略網頁（每天 22:00 前）", sd, "21:48"))
    rows = []
    for cat, name, latest, ready in items:
        exp = now.date().isoformat() if cat == "網站" else expect(ready)  # 網站每天都會部署（週末也有情報更新）
        lag = None
        if latest:
            lag = sum(1 for d in tdays if latest < d <= exp)
        rows.append({"cat": cat, "name": name, "latest": latest, "expected": exp, "ready": ready, "lag": lag,
                     "ok": latest is not None and latest >= exp})
    return tdays[0], rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--alert", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--final", action="store_true", help="重跑 workflow 之後的最後檢查＋通知")
    ap.add_argument("--only", default="", help="只檢查這個類別（例如 結算），不寫 freshness.json")
    a = ap.parse_args()
    now = datetime.now(TPE)
    day, rows = checks(now)
    if a.only:
        rows = [r for r in rows if r["cat"] == a.only]
    bad = [r for r in rows if not r["ok"]]
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"stale={'true' if bad else 'false'}\n")
    doc = {"checkedAt": now.isoformat(timespec="minutes"), "tradingDay": day, "rows": rows}
    if not a.only:
        (DATA / "freshness.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in rows:
        print(("✅" if r["ok"] else "❌"), r["cat"], r["name"], r["latest"], "應有", r["expected"])
    # LINE 每月推播額度：用到 80% 先提醒，用完時說明已改走備援（同一個月同一級只提醒一次）
    if not a.only:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import notify as _n
        used, limit = _n.line_quota()
        doc["lineQuota"] = {"used": used, "limit": limit}
        if not a.dry_run:
            (DATA / "freshness.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        if used is not None and limit:
            print(f"LINE 本月推播 {used}/{limit} 則")
            level = "full" if used >= limit else "warn" if used >= 0.8 * limit else None
            st_ = load(STATE, {}) or {}
            qkey = f"{now:%Y-%m}|quota|{level}"
            if level and a.alert and qkey not in st_.get("keys", []):
                from line_flex import Msg
                tg = bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))
                m = Msg("📵 LINE 本月推播額度" + ("已用完" if level == "full" else "快用完"), f"{now:%m/%d} 檢查・已用 {used}/{limit} 則", accent="#E5484D")
                m.line("免費方案每月 200 則，下個月 1 號重置。" + ("用完後會自動改送 Telegram。" if tg else "還沒設定 Telegram 備援：用完後到月底都收不到通知。"))
                m.note("解法：在 GitHub repo 的 Secrets 加 TELEGRAM_BOT_TOKEN、TELEGRAM_CHAT_ID（免費、沒有則數限制），或升級 LINE 官方帳號方案")
                if not a.dry_run and _n.send_telegram(m):
                    st_["keys"] = (st_.get("keys", []) + [qkey])[-30:]
                    STATE.parent.mkdir(parents=True, exist_ok=True)
                    STATE.write_text(json.dumps(st_, ensure_ascii=False, indent=0), encoding="utf-8")
    if not a.alert:
        return 0
    state = load(STATE, {}) or {}
    pend = load(PENDING, {}) or {}
    rerun = []
    if bad and not a.only and not a.final:
        for r in bad:
            wf = next((w for f, w in RERUN if f(r)), None)
            if wf and wf not in rerun:
                rerun.append(wf)
    if rerun:
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write(f"rerun={' '.join(rerun)}\n")
        if not a.dry_run:
            PENDING.parent.mkdir(parents=True, exist_ok=True)
            PENDING.write_text(json.dumps({"at": now.isoformat(timespec="minutes"), "rerun": rerun,
                                           "first": [r["name"] for r in bad]}, ensure_ascii=False), encoding="utf-8")
        print("落後，重跑：", rerun)
        return 0
    if a.final and not a.dry_run and PENDING.exists():
        PENDING.unlink()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from line_flex import Msg
    import notify
    fixed = pend.get("rerun") if a.final else []
    if not bad:
        if fixed:
            m = Msg("✅ 資料新鮮度：已自動重跑，現在正常", f"{now:%m/%d %H:%M}・原本 {len(pend.get('first') or [])} 項落後，全部補齊", accent="#16A34A")
            m.line("已自動重跑：" + "、".join(fixed), bold=True)
            print(m.text())
            if not a.dry_run:
                notify.send_telegram(m)
        return 0
    key = now.date().isoformat() + "|" + "|".join(sorted(r["name"] for r in bad))
    if key in state.get("keys", []) and not a.dry_run:
        print("同樣的落後項目今天已通知過")
        return 0
    m = Msg("⚠️ 資料新鮮度：自動重跑後仍落後" if fixed else "⚠️ 資料沒有更新到最新", f"{now:%m/%d %H:%M} 檢查・{len(bad)} 項落後", accent="#E5484D",
            url=f"{notify.SITE}/health/", button="開啟資料健檢")
    for r in bad:
        m.kv(f"• {r['cat']}｜{r['name']}", f"最新 {r['latest'] or '沒有'}，應有 {r['expected']}")
    if fixed:
        m.line("已自動重跑：" + "、".join(fixed), bold=True)
    m.note("持續落後代表來源網站沒公布或程式出錯，需要檢查")
    print(m.text())
    if a.dry_run:
        return 0
    notify.send_telegram(m)   # 資料檢查只發 Telegram（不佔 LINE 額度）
    state["keys"] = (state.get("keys", []) + [key])[-30:]
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0

if __name__ == "__main__":
    sys.exit(main())

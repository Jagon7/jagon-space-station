"""
今年各季財報的單季 EPS 與「去年同期」比較欄（追溯重編後）→ data/fund/restated/<季>.json

為什麼要抓：彙總報表（ajax_t163sb04）只有各季「當時公布」的數字。公司之後改會計政策、追溯重編
（例：9904 寶成 2026Q3 財報把 2025 前三季累計 EPS 從 3.03 重編成 2.02），去年同期要用新財報的比較欄，
TEJ／00919 編製方式也是用重編後數字。

資料來源：公開資訊觀測站個股財報（mopsov server-java/t164sb01，合併報表 C，沒有就個體 A）。
格式：{代號: [本季單季, 去年同季單季, 今年累計, 去年同期累計, "C"|"A"]}；抓不到記 null（下次再試）
範圍：市值前 N 大（預設 400）＋ 00919／0056 等既有成分股。已經有數字的不再抓。
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_fundamentals import OV, OUT, fetch, log, read_json, write_json  # noqa: E402

DATA = OUT.parent


def parse_eps(page: str):
    """綜合損益表「基本每股盈餘合計」那列的 4 個數字：本季、去年同季、今年累計、去年累計（第四季只有 2 欄＝全年）。"""
    t = re.sub(r"<[^>]+>", "|", page)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"(\| ?)+", "|", t)
    i = t.find("基本每股盈餘合計")
    if i < 0:
        return None
    vals = []
    for tok in t[i:i + 400].split("|")[2:]:
        tok = tok.strip()
        if tok in ("(", ")", ""):
            if tok == "(":
                vals.append("NEG")
            continue
        m = re.fullmatch(r"-?[\d,]*\.?\d+", tok)
        if not m:
            break
        v = float(tok.replace(",", ""))
        if vals and vals[-1] == "NEG":
            vals[-1] = -v
        else:
            vals.append(v)
    vals = [v for v in vals if v != "NEG"]
    return vals if len(vals) in (2, 4) else None


def universe(n: int) -> list[str]:
    sh = (read_json(DATA / "strategy" / "shares.json", {}) or {}).get("shares", {})
    daily = sorted((DATA / "daily").glob("20*.json"))
    q = (read_json(daily[-1], {}) or {}).get("q", {}) if daily else {}
    cap = {c: (sh.get(c) or 0) * ((q.get(c) or [0] * 9)[5] or 0) for c in q if re.fullmatch(r"[1-9]\d{3}", c)}
    codes = sorted(cap, key=lambda c: -cap[c])[:n]
    for etf in ("00919", "0056", "00918", "00929", "00713"):
        p = DATA / "etf" / "holdings" / f"{etf}.json"
        doc = read_json(p, {}) or {}
        snaps = doc.get("snapshots") or []
        for h in (snaps[-1].get("h", []) if snaps else []):
            c = str(h[0])
            if re.fullmatch(r"[1-9]\d{3}", c) and c not in codes:
                codes.append(c)
    return codes


def fetch_quarter(qk: str, codes: list[str], t_end: float) -> bool:
    """抓一季；回傳 False＝時間到或被擋，要停。"""
    y, s = int(qk[:4]), int(qk[-1])
    path = OUT / "restated" / f"{qk}.json"
    doc = read_json(path, {}) or {}
    todo = [c for c in codes if not doc.get(c)]
    log(f"財報單季 EPS {qk}：{len(codes)} 檔，要抓 {len(todo)} 檔")
    got = fails = 0
    ok = True
    for i, c in enumerate(todo):
        if time.time() > t_end:
            log("時間到，剩下的下次再抓")
            ok = False
            break
        res, blocked = None, False
        for rid in ("C", "A"):
            try:
                page = fetch("GET", f"{OV}server-java/t164sb01?step=1&CO_ID={c}&SYEAR={y}&SSEASON={s}&REPORT_ID={rid}")
            except RuntimeError as e:   # fetch() 重試 4 次後還是「安全性考量」頁或連線失敗
                log(f"✗ {c} {rid}：{e}")
                page, blocked = "", True
            time.sleep(10)   # 公開資訊觀測站連續查詢會暫時封鎖 IP，要放慢
            v = parse_eps(page)
            if v or blocked:
                if v and len(v) == 2:   # 第四季只有全年：本季單季、去年同季無法直接拿到
                    v = [None, None] + v
                res = v + [rid] if v else None
                break
        doc[c] = res
        got += res is not None
        fails = fails + 1 if blocked else 0   # 財報還沒公布（頁面正常但沒有 EPS）不算
        if fails >= 3:   # 連續 3 檔被擋：公開資訊觀測站暫時封鎖，先停，下次排程再接著抓
            log("連續 3 檔抓不到（可能被暫時封鎖），先停止")
            ok = False
            break
        if (i + 1) % 25 == 0:
            write_json(path, doc)
            log(f"  {i + 1}/{len(todo)}（成功 {got}）")
    write_json(path, doc)
    log(f"財報單季 EPS {qk}：成功 {got}／{len(todo)}，檔案共 {sum(1 for v in doc.values() if v)} 檔有數字")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quarter", help="只抓這一季，例：2026Q3；預設＝最新一季所在年度的每一季（最新的先抓）")
    ap.add_argument("--top", type=int, default=400)
    ap.add_argument("--codes", help="逗號分隔，只抓這些")
    ap.add_argument("--max-minutes", type=float, default=40)
    a = ap.parse_args()
    latest = sorted(p.stem for p in (OUT / "income").glob("20*Q*.json"))[-1]
    # TEJ「公告基本每股盈餘」＝各季財報自己的單季數（今年）與比較欄（去年同季），所以今年每一季的財報都要抓
    qks = [a.quarter] if a.quarter else [f"{latest[:4]}Q{n}" for n in range(int(latest[-1]), 0, -1)]
    codes = a.codes.split(",") if a.codes else universe(a.top)
    t_end = time.time() + a.max_minutes * 60
    for qk in qks:
        if not fetch_quarter(qk, codes, t_end):
            break


if __name__ == "__main__":
    main()

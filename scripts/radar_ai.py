#!/usr/bin/env python3
"""
🛰 早鳥雷達・AI 分層評級（2026-12-27 使用者要求：補舊排程任務「台股早鳥雷達」的缺口）→ Telegram（＋Notion，選用）

舊任務是在排程提示文字裡寫明文 token、用 WebSearch 自己找新聞；這裡改成只用 repo 已經抓好的公開資料：
  - 最近 24 小時新聞標題（build_brief.digest：大廠合作、資本支出、政策、財測、券商目標價）
  - 美股與商品前一晚漲跌（data/intel/us.json）
  - 美股族群熱度與對應台股（public/data/intel/us_heat.json）
  - 台指期夜盤（notify.night_futures）
交給 Claude 照「四層信號」分層、給噴發機率（高／中／低），推播標明「AI 判讀，推測，不是交易訊號」。
防止亂編：對應台股只能從提供的清單挑（程式再過濾一次），數字只能引用提供的資料。

每天 07:00 後第一次執行發一次（fetch-intel.yml），發過的日期記在 data/notify/radar-ai-sent.json。
需要：ANTHROPIC_API_KEY（沒有就不發）；TELEGRAM_BOT_TOKEN／TELEGRAM_CHAT_ID。
選用：NOTION_TOKEN、NOTION_PAGE_ID（都有才寫 Notion 子頁面；token 一律放 GitHub secrets，不寫進程式或排程提示文字）。
用法：python scripts/radar_ai.py [--dry-run] [--force]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
PUB = ROOT / "public" / "data"
STATE = ROOT / "data" / "notify" / "radar-ai-sent.json"
TPE = timezone(timedelta(hours=8))
MODEL = os.environ.get("RADAR_MODEL", "claude-sonnet-5-5")
LEVEL = {"高": "🔴", "中": "🟡", "低": "🟢"}
LAYER = {1: "第一層・領先 6～9 個月（美股設備材料、法說）", 2: "第二層・領先 3～6 個月（日韓一線廠財測、產能、漲價）",
         3: "第三層・領先 2～3 個月（缺貨報告、外資大幅升評）", 4: "第四層・領先 0～1 個月（月營收爆發、漲價協商、投信連買）"}
US_KEYS = ["^SOX", "^IXIC", "^GSPC", "^DJI", "TSM", "NVDA", "AMD", "AVGO", "MU", "ASML", "CL=F", "HG=F", "GC=F", "SI=F", "PL=F",
           "BDI", "SCFI", "BDRY", "LIT", "LYB", "600176.SS", "TWD=X"]

sys.path.insert(0, str(ROOT / "scripts"))


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def gather() -> tuple[dict, dict]:
    """給 AI 的資料，以及可以對應的台股清單 {代號: 名稱}"""
    import build_brief
    allowed: dict[str, str] = {}
    dg = build_brief.digest(DATA)
    news = []
    for c, name in build_brief.CATS:
        for x in (dg["cats"].get(c) or [])[:10]:
            if c == "target":
                if x.get("chg"):
                    news.append({"類別": name, "標題": f"{x['broker']} {x['name']}{x['code']} 目標價 {x['prev']:g}→{x['target']:g}（{x['chg']:+.1f}%）"})
                    allowed[x["code"]] = x["name"]
                continue
            news.append({"類別": name, "標題": x["title"], "報導家數": len(x.get("srcs") or []),
                         "台股": [f"{n}{c_}" for c_, n in (x.get("codes") or [])[:4]]})
            for c_, n in (x.get("codes") or []):
                allowed[c_] = n
    us = (_load(DATA / "intel" / "us.json", {}) or {}).get("series") or {}
    moves = {}
    for k in US_KEYS:
        s = [x for x in us.get(k) or [] if x[1]]
        if len(s) >= 2:
            moves[k] = {"日期": s[-1][0], "收盤": s[-1][1], "漲跌%": round((s[-1][1] / s[-2][1] - 1) * 100, 2)}
    heat = []
    for t in ((_load(PUB / "intel" / "us_heat.json", {}) or {}).get("themes") or [])[:20]:
        tw = []
        for g in t.get("tw") or []:
            for x in g.get("stocks") or []:
                if x.get("code"):
                    tw.append(f"{x['name']}{x['code']}")
                    allowed[x["code"]] = x["name"]
        heat.append({"族群": t["name"], "等權漲跌%": t.get("ret"), "熱度σ": t.get("z"), "漲最多": t.get("movers", [])[:3], "對應台股": tw[:8]})
    night = None
    try:
        import notify
        nf = notify.night_futures()
        if nf:
            night = {"日期": nf["date"], "夜盤收盤": nf["last"], "漲跌%": nf["rate"]}
    except Exception as e:  # noqa: BLE001
        print(f"夜盤抓不到：{e}")
    return {"新聞（最近 24 小時）": news, "美股與商品": moves, "美股族群熱度": heat, "台指期夜盤": night}, allowed


SYSTEM = ("你是台股盤前研究助理。只根據使用者提供的 JSON 資料判讀，不可以使用資料以外的新聞、數字或股票；"
          "數字只能照抄資料裡的。只輸出一個 JSON 物件，不加 markdown 或說明文字。")
ASK = """請依「四層信號」整理今天可能影響台股的訊號：
第一層（領先 6～9 個月）：美股設備／材料股異動、美股法說重要聲明
第二層（領先 3～6 個月）：日韓一線廠商財測、產能、漲價
第三層（領先 2～3 個月）：缺貨報告、外資大幅升評
第四層（領先 0～1 個月）：台廠月營收爆發、漲價協商、投信連續買超
規則：
- 每個訊號給 level（高／中／低，代表噴發機率）、layer（1～4）、title（一句話）、evidence（引用資料裡的哪一則新聞或哪個漲跌，照抄數字）、
  tw（對應台股，只能從資料裡出現過的「台股」「對應台股」挑，格式「名稱代號」，最多 5 檔；沒有就空陣列）、usFirst（美股是否已先動，true／false）。
- 最多 8 個訊號，高的排前面；資料不夠就少列，不要硬湊；沒有訊號就回空陣列。
- summary：2～3 句今天要注意什麼。
輸出格式：{"summary": "...", "signals": [{"level": "高", "layer": 1, "title": "...", "evidence": "...", "tw": ["..."], "usFirst": true}]}
資料：
"""


def ask_ai(data: dict) -> dict:
    import anthropic
    resp = anthropic.Anthropic().messages.create(model=MODEL, max_tokens=3000, system=SYSTEM,
                                                 messages=[{"role": "user", "content": ASK + json.dumps(data, ensure_ascii=False)}])
    out = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
    out = re.sub(r"^```(?:json)?|```$", "", out.strip(), flags=re.M).strip()
    return json.loads(out[out.find("{"): out.rfind("}") + 1])


def _nums_ok(text: str, blob: str) -> bool:
    """依據裡的百分比（例：+2.1%）要在提供的資料裡出現過（AI 照抄才算對）"""
    for x in re.findall(r"[-+−]?\d+(?:\.\d+)?\s*%", text or ""):
        v = x.replace("−", "-").replace("%", "").strip().lstrip("+")
        try:
            f = float(v)
        except ValueError:
            continue
        cands = {f"{f:.2f}", f"{f:.1f}", f"{f:g}", f"{abs(f):.2f}", f"{abs(f):.1f}", f"{abs(f):g}"}
        if not any(c in blob for c in cands):
            return False
    return True


def clean(res: dict, allowed: dict, data: dict | None = None) -> dict:
    """對應台股只留資料裡出現過的代號；level／layer 不合法的丟掉；依據的數字對不上資料就標 ⚠"""
    blob = json.dumps(data or {}, ensure_ascii=False)
    sigs, dropped = [], 0
    for s in (res.get("signals") or [])[:8]:
        if s.get("level") not in LEVEL or s.get("layer") not in LAYER:
            dropped += 1
            continue
        tw = []
        for x in s.get("tw") or []:
            m = re.search(r"(\d{4,6}[A-Z]?)", str(x))
            if m and m.group(1) in allowed:
                tw.append(f"{allowed[m.group(1)]}{m.group(1)}")
            else:
                dropped += 1
        s["tw"] = tw[:5]
        s["numOk"] = _nums_ok(str(s.get("evidence") or ""), blob)
        sigs.append(s)
    order = {"高": 0, "中": 1, "低": 2}
    sigs.sort(key=lambda s: (order[s["level"]], not s.get("usFirst"), s["layer"]))
    return {"summary": str(res.get("summary") or "").strip(), "signals": sigs, "dropped": dropped}


def card(res: dict, data: dict, now: datetime):
    from line_flex import FLAT, INK, Msg
    mv = data.get("美股與商品") or {}
    head = "・".join(f"{n} {mv[k]['漲跌%']:+.2f}%" for k, n in (("^SOX", "費半"), ("NVDA", "NVDA"), ("TSM", "台積電 ADR")) if k in mv)
    m = Msg("🛰 早鳥雷達・AI 分層評級", f"{now.month}/{now.day}・{head}" if head else f"{now.month}/{now.day}", accent="#7C3AED")
    nt = data.get("台指期夜盤")
    if nt:
        m.line(f"台指期夜盤 {nt['夜盤收盤']:,.0f}（{nt['漲跌%']:+.2f}%）", color=INK)
    sigs = res["signals"]
    for lv, name in (("高", "高機率噴發訊號"), ("中", "中機率觀察中"), ("低", "低機率但留意")):
        xs = [s for s in sigs if s["level"] == lv]
        m.section(f"{LEVEL[lv]} {name}", f"{len(xs)} 則")
        if not xs:
            m.line("0 則", color=FLAT)
        for s in xs:
            m.line(("🇺🇸 美股已先動・" if s.get("usFirst") else "") + s["title"], bold=lv == "高")
            m.line(f"　{LAYER[s['layer']].split('（')[0]}｜依據：{s.get('evidence') or '—'}"
                   + ("" if s.get("numOk", True) else "（⚠ 數字對不上資料，請自己核對）"), color=FLAT)
            if s["tw"]:
                m.line("　台股：" + "、".join(s["tw"]), color=INK)
    m.section("📌 今日重點")
    m.line(res["summary"] or "—")
    m.note("AI 判讀（推測，不是交易訊號）：只用 repo 抓到的公開新聞標題、美股與商品漲跌、美股族群熱度、台指期夜盤；"
           "對應台股只從資料裡出現過的股票挑" + (f"，另外過濾掉 {res['dropped']} 項（不在資料裡的股票或格式不對的訊號）" if res["dropped"] else "")
           + f"。模型 {MODEL}")
    return m


def to_notion(m, day: str) -> None:
    """有 NOTION_TOKEN、NOTION_PAGE_ID 才寫：在父頁面下建「早鳥雷達｜日期」子頁面，內容是推播全文"""
    tok, parent = os.environ.get("NOTION_TOKEN"), os.environ.get("NOTION_PAGE_ID")
    if not tok or not parent:
        print("沒有設定 NOTION_TOKEN／NOTION_PAGE_ID，不寫 Notion")
        return
    import requests
    lines = [x for x in m.text().split("\n")][:95]
    blocks = [{"object": "block", "type": "paragraph",
               "paragraph": {"rich_text": [{"type": "text", "text": {"content": ln[:1900]}}] if ln else []}} for ln in lines]
    r = requests.post("https://api.notion.com/v1/pages", timeout=30,
                      headers={"Authorization": f"Bearer {tok}", "Notion-Version": "2022-06-28", "Content-Type": "application/json"},
                      json={"parent": {"page_id": parent}, "icon": {"type": "emoji", "emoji": "🛰"},
                            "properties": {"title": {"title": [{"type": "text", "text": {"content": f"早鳥雷達｜{day}"}}]}},
                            "children": blocks})
    print(f"Notion {r.status_code}" + ("" if r.ok else f" {r.text[:200]}"))   # 只印狀態，不印 token


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    now = datetime.now(TPE)
    day = now.date().isoformat()
    st = _load(STATE, {}) or {}
    if not a.force:
        if day in (st.get("dates") or []):
            print(f"{day} 早鳥雷達已發過")
            return 0
        if now.hour < 7:
            print("07:00 前不發")
            return 0
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("沒有 ANTHROPIC_API_KEY，不發 AI 評級")
        return 0
    data, allowed = gather()
    try:
        res = clean(ask_ai(data), allowed, data)
    except Exception as e:  # noqa: BLE001
        print(f"AI 評級失敗：{e}")
        return 0
    m = card(res, data, now)
    print(m.text())
    if a.dry_run:
        return 0
    import notify
    if notify.send_telegram(m, split=True) and not a.force:
        st = {"dates": sorted(set(st.get("dates") or []) | {day})[-60:]}
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=0), encoding="utf-8")
    try:
        to_notion(m, day)
    except Exception as e:  # noqa: BLE001
        print(f"Notion 寫入失敗：{e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

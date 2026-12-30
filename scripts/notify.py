#!/usr/bin/env python3
"""
每日推播：把自選股訊號與市場重點送到 Telegram／Discord／LINE。

要先執行 build_views.py（產生 public/data/*），本程式只讀那些 JSON。
自選股清單：config/watchlist.txt（逗號或換行分隔的股票代號，可從網站「自選股」頁複製）。
推播管道（在 GitHub repo 的 Settings → Secrets and variables → Actions 設定，有設哪個就發哪個）：
  Telegram：TELEGRAM_BOT_TOKEN、TELEGRAM_CHAT_ID
  Discord ：DISCORD_WEBHOOK_URL
  LINE    ：LINE_CHANNEL_TOKEN、LINE_USER_ID（Messaging API push message）
用法：python scripts/notify.py [--dry-run] [--check] [--insider-alert] [--preview]
  LINE 用 Flex 卡片（排版在 scripts/line_flex.py），Telegram／Discord 用同內容的純文字
  --exdiv-alert：除權息黑K（明天除息的放空候選、明天要回補的部位；沒有就不發）
  --risk-alert：市場風險警示（新條件成立才推，夜間 23:00～07:30 不推；記在 data/notify/risk-alerted.json）
  --morning：盤前快報（台指期夜盤＋富台指、美股主要指數、市場風險、類股龍頭與台股預估），週一到五 08:00；加 --preview 立刻發一張預覽
             夜盤抓不到時用富台指（optratw.com 背後的第三方 API）換算，再不行用美股 EWT
  --rebalance-alert：ETF 換股預估（00919、0050、0051、0056、00929 預估納入／剔除、預估張數），週一到五 19:00
  --broker-alert：重點分點（富邦新店、永豐內湖、康和總…）當日買賣超 ≥ 5000 萬的個股，週一到五 20:00
  --theme-ignite：族群點火（今天 RS 第一次創一年新高的族群），跟 --dt-eve 一起發
  --dt-eve：當沖清單前一晚預覽（85g、空族群弱勢、散戶擁擠＋力竭反轉、高當沖比）＋族群點火，明天是交易日的晚上 21:00（含週日）
  --g85-alert：85g 當沖標的（開高走低候選、開盤價位區間、打法），週一到五 08:30
  --etf-alert：每日 ETF 持股變化摘要（主動 ETF 合計買賣超、新建倉／出清、被動 ETF 成分異動、資金流向），週一到五 20:00
  --preview：不管有沒有推過，把每日戰報、策略、高週轉三張卡片各發一次（測試排版用）
  --strategy-alert：兩個十日波段策略明日進場名單與到期出場提醒（資料到齊才發，每個交易日一次）
  --turnover-alert：週轉率前 20 名且收漲停的隔日開高走低觀察名單（每個交易日一次；沒有符合的股票就不發）
  --brief-urgent：特別重要的新聞即時推（brief-urgent.yml 每 30 分鐘）
  --brief-alert：每日重要資訊快報（大廠合作、資本支出、政府政策、財測、目標價），每天 07:00 後發一次，只發 Telegram
  --intel-alert：新券商報告，已推過的記在 data/notify/intel-alerted.json（國際類股改由 --morning 盤前快報統一發）
  --buyback-alert：最新一日宣告庫藏股的公司（沒推過的才推，記在 data/notify/buyback-alerted.json）
  --insider-month-alert：內部人／大股東月申報實際買賣（新月份出來時一則，買進、賣出各依金額排序、淨額 ≥ 5,000 萬全列；記在 data/notify/insider-month-sent.json）
  --insider-alert：內部人大額異動快訊（≥1 億），每次資料更新後都跑，沒推過的才推（記錄在 data/notify/insider-alerted.json）
  --check：只檢查最近一個交易日的行情、法人、融資券是否都到齊，結果寫到 GITHUB_OUTPUT（ready、date）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

from line_flex import FLAT, INK, Msg, sign_tone

ROOT = Path(__file__).resolve().parent.parent
PUB = ROOT / "public" / "data"
SITE = (os.environ.get("SITE_URL") or "").rstrip("/")  # 網址只放在 secrets／variables 的 SITE_URL，不寫進程式（網址保密）；沒設就不附連結


def load(rel: str, default=None):
    try:
        return json.loads((PUB / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load_data(rel: str, default=None):
    """讀 data/（不是 public/data）底下的檔案"""
    try:
        return json.loads((ROOT / "data" / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def watchlist() -> list[str]:
    p = ROOT / "config" / "watchlist.txt"
    if not p.exists():
        return []
    text = re.sub(r"#.*", "", p.read_text(encoding="utf-8"))
    return [c for c in re.split(r"[\s,，]+", text) if re.fullmatch(r"[0-9A-Z]{4,6}", c)]


def yi(v):
    return f"{'+' if v > 0 else ''}{v:.0f}億" if abs(v) >= 10 else f"{'+' if v > 0 else ''}{v:.1f}億"


MAINT_LOW, RATIO_HI = 130, 50


def wan(v) -> str:
    """萬元 → 「+1.23 億」或「-850 萬」"""
    if v is None:
        return "—"
    return f"{v / 1e4:+.2f} 億" if abs(v) >= 1e4 else f"{v:+,.0f} 萬"


def compose() -> Msg:
    sig = load("signals.json", {}) or {}
    day = sig.get("date") or "—"
    m = Msg("📡 Jagon 每日戰報", day, accent="#4f8cff", url=f"{SITE}/short/", button="開啟券差偵察")

    atm = (load("market/atmosphere.json", {}) or {}).get("days") or []
    if atm:
        a = atm[-1]
        m.section("大盤")
        if a.get("ix") and a.get("ixPct") is not None:
            m.kv("加權指數", f"{a['ix']:,.0f}（{a['ixPct']:+.2f}%）", color=sign_tone(a["ixPct"]))
        m.kv("市場氣氛", f"{a.get('score')} {a.get('label')}")
        m.kv("漲停／跌停", f"{a['lu']}／{a['ld']}")

    ins = load("chips/insti.json", {}) or {}
    if ins.get("market"):
        r = ins["market"][-1]
        f, t, d = r[1:4]
        official = len(r) >= 8 and r[7] == 1
        m.section("三大法人（上市）" if official else "三大法人（估算）")
        for k, v in (("外資", f), ("投信", t), ("自營商", d)):
            m.kv(k, yi(v), color=sign_tone(v))
        if official and r[4] is not None:
            m.line(f"上櫃：外資 {yi(r[4])}、投信 {yi(r[5])}、自營 {yi(r[6])}", color=FLAT)

    fut = (load("chips/futures.json", {}) or {}).get("rows") or []
    if fut and fut[-1][2] is not None:
        r = fut[-1]
        prev = fut[-2] if len(fut) > 1 else None
        chg = f"（{r[2] - prev[2]:+,.0f}）" if prev and prev[2] is not None else ""
        m.section("期貨")
        m.kv("外資台指淨部位", f"{r[2]:+,.0f} 口{chg}", color=sign_tone(r[2]))
        if r[7] is not None:
            m.kv("散戶小台多空比", f"{r[7]:+.1f}%", color=sign_tone(r[7]))

    short = load("market/short.json", {}) or {}
    sc = short.get("cols") or []
    srow = {r[0]: dict(zip(sc, r)) for r in short.get("rows", [])}

    # 每日融資增減：全市場融資餘額（官方）、大盤融資維持率、個股融資增加／減少金額前五名
    a = atm[-1] if atm else {}
    mg = load("margin.json", {}) or {}
    mk = mg.get("market") or {}
    if a.get("mAmt") is not None or mk.get("tw"):
        m.section("💰 融資增減")
        if a.get("mAmt") is not None:
            chg = a.get("mAmtChg")
            m.kv("融資餘額（上市＋上櫃）", f"{a['mAmt']:,.0f} 億" + (f"（{chg:+,.1f} 億）" if chg is not None else ""), color=sign_tone(chg) if chg else None)
        if a.get("mChg") is not None:
            m.kv("融資張數增減", f"{a['mChg']:+,} 張")
        ser = [r for r in mk.get("series", []) if r[1] is not None]
        prev = ser[-2] if len(ser) > 1 else None
        for label, v, pv in (("上市融資維持率", mk.get("tw"), prev[1] if prev else None), ("上櫃融資維持率", mk.get("otc"), prev[2] if prev else None)):
            if v:
                m.kv(label, f"{v}%" + (f"（{v - pv:+.1f}）" if pv else "") + ("⚠" if v < 140 else ""), color="#E5484D" if v < 140 else None)
        mstk = [r for c, r in srow.items() if re.fullmatch(r"[1-9]\d{3}", c) and r.get("mAmt") is not None and r.get("mChg")]
        for title, rows in (("融資增加最多", sorted([r for r in mstk if r["mAmt"] > 0], key=lambda r: -r["mAmt"])[:5]),
                            ("融資減少最多", sorted([r for r in mstk if r["mAmt"] < 0], key=lambda r: r["mAmt"])[:5])):
            if rows:
                m.line(title, bold=True)
                for r in rows:
                    m.stock(r["name"], r["code"], f"{r['mChg']:+,} 張", wan(r["mAmt"]), color=sign_tone(r["mAmt"]),
                            sub=f"融資 {r['mBal']:,} 張・維持率 {r['maint']:.0f}%" if r.get("maint") is not None else f"融資 {r['mBal']:,} 張")

    def margin_line(r: dict) -> str:
        parts = [f"融資 {r['mBal']:,} 張（{r['mChg']:+,}・{wan(r.get('mAmt'))}）"]
        if r.get("maint") is not None:
            parts.append(f"維持率 {r['maint']:.0f}%{'⚠' if r['maint'] < MAINT_LOW else ''}")
        if r.get("use") is not None:
            parts.append(f"使用率 {r['use']:.1f}%")
        if r.get("ratio") is not None:
            parts.append(f"券資比 {r['ratio']:.1f}%{'⚠' if r['ratio'] > RATIO_HI else ''}")
        return "・".join(parts)

    wl = watchlist()
    if wl:
        m.section("⭐ 自選股", f"{len(wl)} 檔")
        m.cols("收盤", "漲跌")
        quotes = sig.get("quotes", {})
        mark = lambda d: "▲" if d > 0 else "▼" if d < 0 else "・"  # noqa: E731
        for c in wl:
            q = quotes.get(c)
            items = sig.get("sig", {}).get(c, [])
            sub = "\n".join(f"{mark(d)} {cat}｜{text}" for cat, text, d in items[:6]) or "沒有特別訊號"
            if c in srow and srow[c].get("mBal") is not None:
                sub += "\n💰 " + margin_line(srow[c])
            if q and q[2] is not None:
                m.stock(q[0], c, f"{q[1]}", f"{q[2]:+.2f}%", color=sign_tone(q[2]), sub=sub)
            else:
                m.stock(c, "", sub=sub)

    # 融資風險：維持率 < 130%（追繳、可能斷頭）、券資比 > 50%（空單重、易軋空）；只看融資 500 張以上的普通股
    stocks = [r for c, r in srow.items() if re.fullmatch(r"[1-9]\d{3}", c) and (r.get("mBal") or 0) >= 500]
    low = sorted([r for r in stocks if r.get("maint") is not None and r["maint"] < MAINT_LOW], key=lambda r: r["maint"])
    if low:
        m.section(f"⚠ 融資維持率 < {MAINT_LOW}%", f"{len(low)} 檔")
        m.cols("融資增減", "維持率")
        for r in low[:10]:
            m.stock(r["name"], r["code"], wan(r.get("mAmt")), f"{r['maint']:.0f}%", color="#E5484D",
                    sub=f"融資 {r['mBal']:,} 張・使用率 {r['use'] or 0:.1f}%・券資比 {r['ratio'] or 0:.1f}%・近 20 日 {r['chg20'] or 0:+.1f}%")
        if len(low) > 10:
            m.note(f"還有 {len(low) - 10} 檔，見網站券差偵察")
    hi = sorted([r for r in stocks if (r.get("ratio") or 0) > RATIO_HI], key=lambda r: -r["ratio"])
    if hi:
        m.section(f"⚠ 券資比 > {RATIO_HI}%", f"{len(hi)} 檔")
        m.cols("融資增減", "券資比")
        for r in hi[:10]:
            m.stock(r["name"], r["code"], wan(r.get("mAmt")), f"{r['ratio']:.0f}%", color="#D97706",
                    sub=f"融券 {r['sBal']:,} 張（{r['sChg']:+,}）・融資 {r['mBal']:,} 張・維持率 {r['maint'] or 0:.0f}%・近 5 日 {r['chg5'] or 0:+.1f}%")
        if len(hi) > 10:
            m.note(f"還有 {len(hi) - 10} 檔，見網站券差偵察")
    if low or hi:
        m.note("融資維持率為估算（以融資新增日均價推算平均成本，上市融資 6 成、上櫃 5 成）；只列融資 500 張以上")

    m.section("🔎 今日重點")
    short = load("market/short.json", {}) or {}
    sq = [r for r in short.get("rows", []) if re.fullmatch(r"[1-9]\d{3}", r[0]) and (r[12] or 0) >= 10 and r[8] >= 300 and (r[4] or 0) > 0]
    sq.sort(key=lambda r: -(r[12] or 0))
    if sq:
        m.kv("軋空候選", "、".join(f"{r[1]}({r[12]}%)" for r in sq[:5]))
    rows = ins.get("rows") or []
    ts = sorted([r for r in rows if (r[21] or 0) >= 3 and re.fullmatch(r"[1-9]\d{3}", r[0])], key=lambda r: -(r[21] or 0))
    if ts:
        m.kv("投信連買", "、".join(f"{r[1]}({r[21]}天)" for r in ts[:6]))
    nd = load("market/nextday.json", {}) or {}
    lu = [r for r in nd.get("rows", []) if r[0] == day]
    if lu:
        multi = sorted([r for r in lu if r[6] >= 2], key=lambda r: -r[6])
        m.kv(f"漲停 {len(lu)} 檔", ("連板：" + "、".join(f"{r[2]}({r[6]})" for r in multi[:5])) if multi else "沒有連板")
    ev = load("fund/events.json", {}) or {}
    tmr = [(date.today() + timedelta(days=i)).isoformat() for i in (1, 2, 3)]
    nxt = next((d for d in tmr if any(r[0] == d for r in ev.get("exdiv", []))), None)
    if nxt:
        ex = [r for r in ev["exdiv"] if r[0] == nxt]
        m.kv(f"{nxt[5:].replace('-', '/')} 除權息", "、".join(f"{r[2]}{f'({r[5]}元)' if r[5] else ''}" for r in ex[:8]) + (f" 等 {len(ex)} 家" if len(ex) > 8 else ""))
    return m


FLEX_MAX = 26000  # LINE 單一 bubble 上限約 30KB，留點餘裕


def split_flex(msg):
    """卡片太長就在段落（section）之間切成幾張，標題加 (1/2)…"""
    if len(json.dumps(msg.flex(), ensure_ascii=False).encode()) <= FLEX_MAX:
        return [msg]
    groups, cur = [], []
    for it in msg.items:
        if it[0] == "section" and cur:
            groups.append(cur)
            cur = []
        cur.append(it)
    groups.append(cur)

    def size(items):
        t = Msg(msg.title, msg.subtitle, msg.accent, msg.url, msg.button)
        t.items = items
        return len(json.dumps(t.flex(), ensure_ascii=False).encode())

    # 單一段落本身就太大（例：85g 候選 36 檔）→ 在個股之間切開，後半段標題加「（續）」
    fixed = []
    for g in groups:
        while size(g) > FLEX_MAX and len(g) > 2:
            head = g[0] if g[0][0] == "section" else None
            k = len(g) // 2
            while k > 1 and size(g[:k]) > FLEX_MAX:
                k //= 2
            while k > 1 and g[k][0] not in ("stock", "line", "kv"):
                k -= 1
            fixed.append(g[:k])
            rest = g[k:]
            if head is not None:
                cont = list(head)
                cont[1] = f"{head[1]}（續）"
                rest = [tuple(cont)] + ([g[1]] if len(g) > 1 and g[1][0] == "cols" else []) + rest
            g = rest
        fixed.append(g)
    groups = fixed
    parts, buf = [], []
    for g in groups:
        trial = Msg(msg.title, msg.subtitle, msg.accent, msg.url, msg.button)
        trial.items = buf + g
        if buf and len(json.dumps(trial.flex(), ensure_ascii=False).encode()) > FLEX_MAX:
            parts.append(buf)
            buf = list(g)
        else:
            buf = buf + g
    parts.append(buf)
    out = []
    for i, items in enumerate(parts):
        p = Msg(f"{msg.title}（{i + 1}/{len(parts)}）", msg.subtitle, msg.accent, msg.url, msg.button)
        p.items = items
        out.append(p)
    return out


UNDELIVERED = ROOT / "data" / "notify" / "undelivered.json"


def _tg_post(tok: str, payload: dict) -> bool:
    """送一則；連線錯誤、429（依 retry_after）、5xx 最多重試 3 次（12/3 晚上第 3 段遇到 Connection reset，整則被退回 LINE）"""
    import time as _t
    for attempt in range(4):
        try:
            r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", json=payload, timeout=30)
            try:
                j = r.json()
            except ValueError:
                j = {}
            # 公開 repo 的 Actions log 大家都看得到：只印結果，不印回應全文（回應裡有機器人和收件人的帳號資料）
            info = f"message_id={(j.get('result') or {}).get('message_id')}" if r.status_code == 200 else (j.get("description") or r.text[:120])
            print("Telegram", r.status_code, info)
            if r.status_code == 200:
                return True
            if r.status_code == 400 and payload.get("parse_mode"):
                return False   # HTML 格式被拒：交給呼叫端改送純文字
            if r.status_code == 429:
                _t.sleep(min(30, ((r.json().get("parameters") or {}).get("retry_after") or 3) + 1))
                continue
            if r.status_code < 500:
                return False
        except (requests.RequestException, ValueError) as e:
            print(f"Telegram 連線錯誤（第 {attempt + 1} 次）", e)
        _t.sleep(3 * (attempt + 1))
    return False


_BUILD_WARN = None


def _build_warn() -> str:
    """這次建網站資料有段沒建好（網站版 build_views 寫的 build_status.json；舊的 build_errors.json 也讀）→ 推播最後標明。
    排程的 public/data 每次重建、不在 git 裡：沒建好的段是「沒有檔」，名單不會悄悄用到舊資料，但可能整段缺（2026-12-30 起）"""
    global _BUILD_WARN
    if _BUILD_WARN is None:
        _BUILD_WARN = ""
        for f in ("build_errors.json", "build_status.json"):
            try:
                errs = json.loads((ROOT / "public" / "data" / f).read_text(encoding="utf-8")).get("errors") or []
            except (OSError, ValueError, AttributeError):
                continue
            if errs:
                names = "、".join(str(e.get("label") or e.get("step") or e.get("name") or "?")[:40] for e in errs[:3] if isinstance(e, dict))
                _BUILD_WARN = f"⚠️ 這次網站資料有 {len(errs)} 段沒建好（{names}），上面若有策略寫 0 檔或沒出現，可能是資料沒建好，不是真的沒有；營運已收到通知"
                break
    return _BUILD_WARN


def _telegram(text: str, html: list[str] | None = None) -> bool:
    """純文字每 3800 字切一則；有 html（Msg.telegram()）就用 HTML 排版逐則送，某則格式被拒（400）就改送那一則的純文字"""
    warn = _build_warn()
    if warn:
        text = f"{text}\n\n{warn}"
        if html:
            html = html[:-1] + [f"{html[-1]}\n\n{warn}"]
    tok, chat = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip(), (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if tok.lower().startswith("bot") and ":" in tok:
        tok = tok[3:]  # 貼成「bot123:ABC」時去掉前面的 bot
    if not (tok and chat):
        return False
    ok = True
    if html:
        for h in html:
            sent = _tg_post(tok, {"chat_id": chat, "text": h, "parse_mode": "HTML", "disable_web_page_preview": True})
            if not sent:
                plain = re.sub(r"<[^>]+>", "", h).replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&amp;", "&")
                sent = _tg_post(tok, {"chat_id": chat, "text": plain[:4000], "disable_web_page_preview": True})
            ok = ok and sent
        return ok
    for i in range(0, len(text), 3800):
        ok = _tg_post(tok, {"chat_id": chat, "text": text[i:i + 3800], "disable_web_page_preview": True}) and ok
    return ok


def _discord(text: str) -> bool:
    hook = os.environ.get("DISCORD_WEBHOOK_URL")
    if not hook:
        return False
    ok = True
    for i in range(0, len(text), 1900):
        try:
            r = requests.post(hook, json={"content": text[i:i + 1900]}, timeout=30)
            print("Discord", r.status_code)
            ok = ok and r.status_code in (200, 204)
        except requests.RequestException as e:
            print("Discord 連線錯誤", e)
            ok = False
    return ok


CAROUSEL_MAX = 48000  # LINE 輪播（carousel）整個訊息上限約 50KB、最多 12 張卡片


def pack_carousel(objs: list[dict]) -> list[dict]:
    """連續的 Flex 卡片收進輪播（左右滑），一個輪播算 1 個訊息物件；一次推送最多 5 個物件，能塞更多卡片"""
    out, cur, alts = [], [], []

    def close():
        if not cur:
            return
        if len(cur) == 1:
            out.append({"type": "flex", "altText": alts[0][:400], "contents": cur[0]})
        else:
            out.append({"type": "flex", "altText": "／".join(alts)[:400], "contents": {"type": "carousel", "contents": list(cur)}})
        cur.clear()
        alts.clear()
    for o in objs:
        b = o.get("contents") if o.get("type") == "flex" else None
        if not b or b.get("type") != "bubble":
            close()
            out.append(o)
            continue
        trial = len(json.dumps({"type": "carousel", "contents": cur + [b]}, ensure_ascii=False).encode())
        if cur and (len(cur) >= 12 or trial > CAROUSEL_MAX):
            close()
        cur.append(b)
        alts.append(o.get("altText") or "")
    close()
    return out


def _line_push(objs: list[dict], text: str) -> bool | None:
    """一次推送最多 5 個訊息物件（LINE 計費：一次推送給 1 人＝1 則，不管裡面有幾張卡片）；超過 5 個才分次推。
    Flex 失敗（非額度問題）就退回純文字；沒設定回傳 None"""
    ltok, luser = os.environ.get("LINE_CHANNEL_TOKEN"), os.environ.get("LINE_USER_ID")
    if not (ltok and luser):
        return None

    def push(messages):
        return requests.post("https://api.line.me/v2/bot/message/push", timeout=30,
                             headers={"Authorization": f"Bearer {ltok}"}, json={"to": luser, "messages": messages})
    objs = pack_carousel(objs) if len(objs) > 5 else objs
    try:
        ok = True
        for i in range(0, len(objs), 5):
            r = push(objs[i:i + 5])
            print(f"LINE 推送 {len(objs[i:i + 5])} 張卡片", r.status_code, r.text[:300])
            if r.status_code == 429:
                return False  # 每月額度用完：純文字也一樣會被擋
            if r.status_code != 200:
                ok = False
                break
        if ok:
            return True
        r = push([{"type": "text", "text": text[:4900]}])
        print("LINE text", r.status_code, r.text[:200])
        return r.status_code == 200
    except requests.RequestException as e:
        print("LINE 連線錯誤", e)
        return False


def _line(msg, text: str) -> bool | None:
    objs = [{"type": "text", "text": text[:4900]}] if isinstance(msg, str) else [p.flex() for p in split_flex(msg)]
    return _line_push(objs, text)


def line_quota() -> tuple[int | None, int | None]:
    """LINE 本月已用則數、上限（沒設定或查不到回傳 None）"""
    ltok = os.environ.get("LINE_CHANNEL_TOKEN")
    if not ltok:
        return None, None
    h = {"Authorization": f"Bearer {ltok}"}
    try:
        q = requests.get("https://api.line.me/v2/bot/message/quota", headers=h, timeout=30).json()
        u = requests.get("https://api.line.me/v2/bot/message/quota/consumption", headers=h, timeout=30).json()
        return u.get("totalUsage"), (q.get("value") if q.get("type") == "limited" else None)
    except (requests.RequestException, ValueError):
        return None, None


def send(msg) -> int:
    """msg 可以是純文字或 Msg。LINE 優先（Flex 卡片，失敗退回純文字）；
    LINE 沒設定或送不出去（例如每月免費額度用完 429）才改用 Telegram／Discord，避免重複收到。
    回傳成功送達的管道數（0＝全部失敗，會記在 data/notify/undelivered.json）"""
    text = msg if isinstance(msg, str) else msg.text()
    batch = os.environ.get("NOTIFY_BATCH")
    if batch:
        # 批次模式：先存起來，流程最後 notify.py --flush 合併成一次推送（省 LINE 額度）
        objs = [{"type": "text", "text": text[:4900]}] if isinstance(msg, str) else [p.flex() for p in split_flex(msg)]
        try:
            q = json.loads(Path(batch).read_text(encoding="utf-8")) if Path(batch).exists() else []
        except (OSError, ValueError):
            q = []
        q.append({"objs": objs, "text": text, "title": (text.split("\n", 1)[0] if isinstance(msg, str) else msg.title)[:80]})
        Path(batch).write_text(json.dumps(q, ensure_ascii=False), encoding="utf-8")
        print(f"已排入批次（{len(q)} 則）：{q[-1]['title']}")
        return 1
    ok = _line(msg, text)
    sent = 1 if ok else 0
    if not ok:
        sent += int(_telegram(text)) + int(_discord(text))
        if ok is False:
            print("LINE 送不出去，改用備援管道" + ("成功" if sent else "：沒有設定 Telegram／Discord 或也失敗"))
    if not sent:
        try:
            title = msg.split("\n", 1)[0] if isinstance(msg, str) else msg.title
            u = json.loads(UNDELIVERED.read_text(encoding="utf-8")) if UNDELIVERED.exists() else []
            u = (u + [{"at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes"), "title": title[:80]}])[-200:]
            UNDELIVERED.parent.mkdir(parents=True, exist_ok=True)
            UNDELIVERED.write_text(json.dumps(u, ensure_ascii=False, indent=0), encoding="utf-8")
        except (OSError, ValueError):
            pass
    return sent


def send_telegram(msg, split: bool = False) -> int:
    """只發 Telegram（LINE 免費額度留給每日固定推播）：盤中即時訊號、當沖名單（85g、高當沖比、漲停隔日黑K…）、當沖復盤、ETF 換股。
    不進 NOTIFY_BATCH（批次最後是合併推 LINE）。Msg 用 HTML 排版；split＝一個段落（策略）一則。
    Telegram 有設定就不會退回 LINE（使用者要求當沖名單一律不發 LINE；12/3 曾因第 3 段斷線整則退回 LINE）：
    重試後還是送不出去就記在 data/notify/undelivered.json；只有完全沒設定 Telegram 才退回 send()"""
    if EVE_QUEUE is not None and not isinstance(msg, str):   # 明日預覽：先收起來，最後照夏普排好一起發
        _eve_enqueue(msg, split)
        return 1
    text = msg if isinstance(msg, str) else msg.text()
    configured = bool((os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip() and (os.environ.get("TELEGRAM_CHAT_ID") or "").strip())
    if _telegram(text, None if isinstance(msg, str) else msg.telegram(split_sections=split)):
        return 1
    if not configured:
        print("Telegram 沒設定，改用一般推播")
        return send(msg)
    print("Telegram 重試後仍送不出去（不退回 LINE），記為未送達")
    try:
        title = msg.split("\n", 1)[0] if isinstance(msg, str) else msg.title
        u = json.loads(UNDELIVERED.read_text(encoding="utf-8")) if UNDELIVERED.exists() else []
        u = (u + [{"at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes"), "title": "[Telegram] " + title[:80]}])[-200:]
        UNDELIVERED.parent.mkdir(parents=True, exist_ok=True)
        UNDELIVERED.write_text(json.dumps(u, ensure_ascii=False, indent=0), encoding="utf-8")
    except (OSError, ValueError):
        pass
    return 0


def flush(batch: str | None = None) -> int:
    """把批次裡的通知合併成一次推送（最多 5 張卡片一次）；LINE 失敗改送 Telegram／Discord"""
    batch = batch or os.environ.get("NOTIFY_BATCH")
    if not batch or not Path(batch).exists():
        print("批次是空的")
        return 0
    q = json.loads(Path(batch).read_text(encoding="utf-8"))
    Path(batch).unlink()
    if not q:
        return 0
    objs = [o for m in q for o in m["objs"]]
    text = "\n\n────────\n\n".join(m["text"] for m in q)
    n_obj = len(pack_carousel(objs)) if len(objs) > 5 else len(objs)
    print(f"合併送出 {len(q)} 則通知、{len(objs)} 張卡片（LINE 計 {(n_obj + 4) // 5} 則）：" + "、".join(m["title"] for m in q))
    ok = _line_push(objs, text)
    sent = 1 if ok else 0
    if not ok:
        sent += int(_telegram(text)) + int(_discord(text))
    if not sent:
        try:
            u = json.loads(UNDELIVERED.read_text(encoding="utf-8")) if UNDELIVERED.exists() else []
            now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes")
            u = (u + [{"at": now, "title": m["title"]} for m in q])[-200:]
            UNDELIVERED.parent.mkdir(parents=True, exist_ok=True)
            UNDELIVERED.write_text(json.dumps(u, ensure_ascii=False, indent=0), encoding="utf-8")
        except (OSError, ValueError):
            pass
    return sent


def last_trading_day() -> str:
    now = datetime.now(timezone(timedelta(hours=8)))
    d = now.date() if now.hour >= 15 else now.date() - timedelta(days=1)
    try:
        hol = set(json.loads((ROOT / "data" / "calendar.json").read_text(encoding="utf-8")).get("holidays", []))
    except (OSError, ValueError):
        hol = set()
    while d.weekday() >= 5 or d.isoformat() in hol:
        d -= timedelta(days=1)
    return d.isoformat()


def check() -> int:
    """行情（技術選股）、三大法人、融資券都是同一個最近交易日，才算資料到齊"""
    day = last_trading_day()
    got = {k: (load(f, {}) or {}).get("date") for k, f in
           (("行情", "market/screener.json"), ("法人", "chips/insti.json"), ("融資券", "market/short.json"))}
    ready = all(v == day for v in got.values())
    print(f"最近交易日 {day}：" + "、".join(f"{k} {v or '—'}" for k, v in got.items()) + ("（到齊）" if ready else "（還沒到齊）"))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            # 保底推播只在早上做（補前一個交易日）；GitHub 排程常延後好幾小時，下午才跑的話日期會換成今天、內容卻還是昨天的
            morning = datetime.now(timezone(timedelta(hours=8))).hour < 13
            f.write(f"ready={'true' if ready else 'false'}\ndate={day}\nfallback={'true' if morning else 'false'}\n")
    return 0


ALERT_MIN = 1e8
# 會在市場上（或直接對特定人）賣出的轉讓方式；贈與、信託不算買賣
SALE_METHODS = ("一般交易", "鉅額", "盤後", "洽特定人", "私募")
STATE = ROOT / "data" / "notify" / "insider-alerted.json"


def yi_abs(v: float) -> str:
    return f"{v / 1e8:.1f} 億" if v < 1e10 else f"{v / 1e8:.0f} 億"


def insider_alert(dry: bool) -> int:
    ins = load("insider/index.json", {}) or {}
    transfers, recent, month = ins.get("transfers", []), ins.get("recent", []), ins.get("latest")
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = None
    key = lambda t: f"{t[0]}|{t[1]}|{t[5]}|{t[11]}"  # noqa: E731  申報日|代號|申報人|股數
    day = last_trading_day()
    if state is None:  # 第一次執行：只推最近一個交易日的，更早的當作已推過，避免一次灌爆
        state = {"keys": [key(t) for t in transfers if t[0] < day], "month": month}
    seen = set(state["keys"])

    m = Msg("🚨 內部人大額異動", "金額 ≥ 1 億", accent="#f59e0b", url=f"{SITE}/insider/", button="開啟公司事件頁")
    # 1) 事前申報轉讓：同一天同一家合計（只算會賣出的方式）
    # 只看最近 14 天的申報：transfers 保留 120 天，比已推紀錄的保存期長，不限制的話舊申報會被當成新的
    recent_from = (date.today() - timedelta(days=14)).isoformat()
    new = [t for t in transfers if t[0] >= recent_from and key(t) not in seen]
    agg: dict[tuple, dict] = {}
    for t in new:
        if not any(x in (t[6] or "") for x in SALE_METHODS):
            continue
        a = agg.setdefault((t[0], t[1]), {"name": t[2], "amt": 0.0, "who": [], "how": set()})
        a["amt"] += (t[11] or 0) * (t[14] or 0)
        a["who"].append(re.sub(r"本人$", "", t[4] or ""))
        a["how"].add(re.sub(r"\(.*?\)", "", t[6]))
    hits = sorted(((k, v) for k, v in agg.items() if v["amt"] >= ALERT_MIN), key=lambda x: -x[1]["amt"])
    if hits:
        m.section("事前申報轉讓", f"{len(hits)} 家")
        m.cols("申報日", "預估金額")
        for (d, code), v in hits:
            who = v["who"][0] + (f" 等 {len(v['who'])} 人" if len(v["who"]) > 1 else "")
            m.stock(v["name"], code, d[5:].replace("-", "/"), yi_abs(v["amt"]), up=False, sub=f"{'、'.join(sorted(v['how']))}｜{who}")
        m.note("金額＝預定轉讓股數 × 最新收盤價；申報後 1 個月內可轉讓")

    # 2) 每月內部人實際買賣：2026-12-22 起改成獨立一則（insider_month_alert，買進、賣出各依金額排序），這裡不再附
    if month:
        state["month"] = month

    if not m.empty():
        print(m.text())
        if not dry and not send(m):
            print("\n（沒有設定任何推播管道，只印出內容）")
    else:
        print("沒有新的內部人大額異動")
    if not dry:
        cutoff = (date.today() - timedelta(days=30)).isoformat()
        state["keys"] = sorted(k for k in seen | {key(t) for t in transfers} if k >= cutoff)
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


INSIDER_MONTH_STATE = ROOT / "data" / "notify" / "insider-month-sent.json"
INSIDER_MONTH_MIN = 5e7   # 淨額 ≥ 5,000 萬全部列（2026-12-22 使用者：不要只推前幾名）


def insider_month_alert(dry: bool) -> int:
    """內部人／大股東每月申報的集中市場實際買賣（每月 15 日前後公布上個月）：新月份出來時推一則，
    淨買進、淨賣出各依金額由大到小，淨額 ≥ 5,000 萬的全部列出（2026-12-22 使用者要求）"""
    ins = load("insider/index.json", {}) or {}
    month, recent = ins.get("latest"), ins.get("recent", [])
    try:
        state = json.loads(INSIDER_MONTH_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if not month or not recent:
        print("沒有內部人月申報資料")
        return 0
    if month == state.get("month"):
        print(f"{month} 內部人月申報已推過")
        return 0
    rows = [r for r in recent if r[4] is not None and r[4] != 0]
    buys = sorted((r for r in rows if r[4] > 0), key=lambda r: -r[4])
    sells = sorted((r for r in rows if r[4] < 0), key=lambda r: r[4])
    amt = lambda v: f"{v / 1e8:.1f} 億" if v >= 1e8 else f"{v / 1e4:,.0f} 萬"  # noqa: E731
    lots_ = lambda v: f"{v / 1000:,.0f}" if v >= 1000 else f"{v / 1000:.1f}"  # noqa: E731
    ym_ = f"{month[:4]}/{int(month[5:])}"
    m = Msg(f"📋 內部人月申報買賣 {ym_}", f"集中市場・共 {len(rows)} 家・依淨額排序", accent="#f59e0b",
            url=f"{SITE}/insider/", button="開啟內部人頁")
    for title, lst, up, key in (("淨買進", buys, True, 2), ("淨賣出", sells, False, 3)):
        big = [r for r in lst if abs(r[4]) >= INSIDER_MONTH_MIN]
        m.section(f"{title} ≥ 5,000 萬：{len(big)} 家", f"全部 {len(lst)} 家")
        m.cols("張數・均價", "淨額")
        for r in big:
            px_ = f"・均 {r[5]:.1f}" if r[5] else ""
            m.stock(r[1], r[0], f"{lots_(r[key])} 張{px_}", amt(abs(r[4])), up=up, sub=r[6])
        if not big:
            m.note(f"這個月沒有{title} ≥ 5,000 萬的公司")
    m.note("淨額＝（買進－賣出股數）× 當月申報均價，估計值；身分含董監事、經理人、持股 10% 以上大股東；完整名單見網站")
    print(m.text())
    if not dry:
        if not send(m):
            print("\n（沒有設定任何推播管道，只印出內容）")
        INSIDER_MONTH_STATE.parent.mkdir(parents=True, exist_ok=True)
        INSIDER_MONTH_STATE.write_text(json.dumps({"month": month}, ensure_ascii=False), encoding="utf-8")
    return 0


BUYBACK_STATE = ROOT / "data" / "notify" / "buyback-alerted.json"
BB_PURPOSE = {"1": "轉讓員工", "2": "股權轉換", "3": "維護股東權益"}


def buyback_alert(dry: bool) -> int:
    """最新一日宣告庫藏股的公司（data/fund/buyback.json → public/data/insider/buyback.json），沒推過的才推。"""
    rows = (load("insider/buyback.json", {}) or {}).get("rows", [])
    if not rows:
        print("沒有庫藏股資料")
        return 0
    key = lambda r: f"{r[0]}|{r[3]}"  # noqa: E731  代號|董事會日
    latest = max(r[3] for r in rows)
    try:
        state = json.loads(BUYBACK_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):   # 第一次執行：最新一日以前的都當作推過，避免一次灌爆
        state = {"keys": [key(r) for r in rows if r[3] < latest]}
    seen = set(state["keys"])
    new = [r for r in rows if r[3] == latest and key(r) not in seen]
    if not new:
        print(f"沒有新的庫藏股宣告（最新 {latest}）")
    else:
        new.sort(key=lambda r: (r[4] != "3", -(r[5] or 0) * (r[20] or 0)))
        sup = sum(1 for r in new if r[4] == "3")
        m = Msg(f"🏦 庫藏股宣告 {len(new)} 家｜{latest[5:].replace('-', '/')}", f"其中護盤 {sup} 家" if sup else "",
                accent="#f59e0b", url=f"{SITE}/insider/?tab=buyback", button="開啟公司事件頁")
        m.cols("價格區間", "預定張數")
        for r in new:
            px, lo, hi = r[20], r[6], r[7]
            pos = ("低於區間" if px < lo else "高於上限" if px > hi else f"區間內 {round((px - lo) / (hi - lo or 1) * 100)}%") if None not in (px, lo, hi) else ""
            amt = (r[5] or 0) * (px or 0)
            m.stock(r[1], r[0], f"{lo:g}～{hi:g}" if lo is not None and hi is not None else "—", f"{round((r[5] or 0) / 1000):,} 張",
                    up=r[4] == "3", sub=f"{BB_PURPOSE.get(r[4], r[4])}｜收盤 {px if px is not None else '—'}{'（' + pos + '）' if pos else ''}"
                    + (f"｜約 {amt / 1e8:.1f} 億" if amt else "") + f"｜期間 {r[8][5:].replace('-', '/')}～{r[9][5:].replace('-', '/')}")
        m.note("「維護股東權益」通常是護盤；現價低於區間下限，公司可能積極買進。金額＝預定股數 × 最新收盤價")
        print(m.text())
        if not dry and not send(m):
            print("\n（沒有設定任何推播管道，只印出內容）")
    if not dry:
        cutoff = (date.today() - timedelta(days=120)).isoformat()
        state["keys"] = sorted(k for k in seen | {key(r) for r in new} if k.split("|")[1] >= cutoff)
        BUYBACK_STATE.parent.mkdir(parents=True, exist_ok=True)
        BUYBACK_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


STRATEGY_STATE = ROOT / "data" / "notify" / "strategy-alerted.json"


def strategy_alert(dry: bool, force: bool = False) -> int:
    st = load("strategy.json", {}) or {}
    asof, nxt = st.get("asof"), st.get("next")
    day = last_trading_day()
    got = {k: (load(f, {}) or {}).get("date") for k, f in (("行情", "market/screener.json"), ("法人", "chips/insti.json"))}
    if not force and (asof != day or any(v != day for v in got.values())):
        print(f"策略資料還沒到齊（策略 {asof}、行情 {got['行情']}、法人 {got['法人']}，應為 {day}）")
        return 0
    try:
        state = json.loads(STRATEGY_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if asof in state["sent"] and not force:
        print(f"{asof} 的策略名單已推過")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    s1, s2 = st["s1"], st["s2"]
    m = Msg(("【預覽】" if force else "") + "📈 十日波段策略", f"{md(nxt)} 進場名單・{md(asof)} 收盤資料", accent="#4f8cff", url=f"{SITE}/strategy/", button="開啟策略頁")
    fo = st.get("focus") or {}
    fp, fb = fo.get("picks") or [], fo.get("backup") or []
    nhold = sum(1 for h in fo.get("holding") or [] if h.get("exitDate", "") > nxt)
    m.section("十日波段・出量做多（集中版・小量試行）", f"{len(fp)} 檔・持有 {nhold}／{fo.get('n', 10)} 格")
    m.line("✅ 進場條件：出量做多名單中放量Z ≥ 2、股價 ≥ 10；加權昨收在 60 日線上才買；依昨日成交金額大到小最多 10 檔（同時最多持有 10 格，每格＝本金 ÷ 10），格子滿了不買；"
           "收盤前半小時限價買，收盤鎖漲停買不到 → 換下一名；抱 10 個交易日，第 11 天開盤後半小時賣；不設停損", bold=True)
    if fo.get("why"):
        m.line(f"今天 0 檔：{fo['why']}", color=FLAT)
    for p in fp:
        m.plan(p["name"], p["code"], f"做多 1 格（本金 ÷ {fo.get('n', 10)}）", f"{md(nxt)} 13:00～13:25", f"昨收 {p['close']:g} 附近（收盤漲停買不到就換下一名）",
               (f"{md(p['exitDate'])} 09:00～09:30" if p.get("exitDate") else "第 11 天開盤後半小時"), "市價賣（出場前一天會提醒）", "不設停損",
               why=f"昨日成交 {p['valueYi']:g} 億・放量Z {p['zvol']:.1f}・{p['days']}/5 日放量・近 5 日 {p['ret5']:+.1f}%", color="#2563EB")
    if fb:
        m.note("候補（前面收盤漲停買不到才依序遞補）：" + "、".join(f"{p['name']}{p['code']}（{p['valueYi']:g} 億）" for p in fb))
    g = fo.get("gate") or {}
    if g.get("twii") and g.get("ma60"):
        m.note(f"加權昨收 {g['twii']:,.0f}・60 日線 {g['ma60']:,.0f}（{'線上' if g.get('ok') else '線下 → 不買'}）")
    m.section("輿情籌碼", f"{len(s2['picks'])} 檔")
    if s2["picks"]:
        m.cols("收盤", "籌碼Z")
    for p in s2["picks"][:10]:
        news = (p["news"][0][:40] + ("…" if len(p["news"][0]) > 40 else "")) if p.get("news") else ""
        m.stock(p["name"], p["code"], f"{p['close']:g}", f"{p['chipZ']:.2f}", color="#D97706", sub=news)
    if not s2["picks"]:
        m.line("沒有符合條件的股票", color=FLAT)
    old1 = [h for h in s1["holding"] if h["date"] < "2026-12-22"]   # 改集中版前推過的舊出量做多，出場照樣提醒
    seen = set()
    ex = []
    for h in [*(st.get("focus") or {}).get("holding", []), *old1, *s2["holding"]]:
        if h.get("exitDate") == nxt and h.get("ret") is not None and (h["code"], h["date"]) not in seen:
            seen.add((h["code"], h["date"]))
            ex.append(h)
    if ex:
        m.section(f"⏰ {md(nxt)} 開盤出場", f"{len(ex)} 檔")
        m.cols("進場日", "目前報酬")
        for h in sorted(ex, key=lambda h: -h["ret"])[:15]:
            m.stock(h["name"], h["code"], md(h["date"]), f"{h['ret']:+.1f}%", color=sign_tone(h["ret"]))
        if len(ex) > 15:
            m.note(f"還有 {len(ex) - 15} 檔，見網站")
    m.note(f"進場：{md(nxt)} 收盤前半小時，收盤鎖漲停不進場；持有 10 個交易日後開盤出場。出量做多 2026-12-22 起改 10 檔版（使用者 12-21 選定小量試行，docs/STRATEGY_SOP.md sw_volsurge_focus）：回測夏普 1.08、每筆 +1.18%、年化 +19.9%、DD −25.9%（registry live 欄、STRATEGY_SOP 結論的 10 檔版）")
    text = m.text()
    print(text)
    if force:
        return 0 if dry else (send_telegram(m) and 0)   # 策略推播一律 Telegram（2026-12-13 修：原本走 LINE）
    if not dry:
        if not send_telegram(m):
            print("（沒有設定任何推播管道，只印出內容）")
        state["sent"] = sorted(set(state["sent"]) | {asof})[-60:]
        STRATEGY_STATE.parent.mkdir(parents=True, exist_ok=True)
        STRATEGY_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


TURNOVER_STATE = ROOT / "data" / "notify" / "turnover-alerted.json"


DROPPED_DT = {"dtFade"}   # 2026-12-27 使用者「取消高當沖比反轉」：晚上預覽、08:30 名單、09:01 定案、停損、當沖復盤都不推；daytrade_lab 紀錄照留


def turnover_alert(dry: bool, force: bool = False, eve: bool = False) -> int:
    if "dtFade" in DROPPED_DT and not force:
        print("高當沖比反轉已取消（使用者 2026-12-27），不推")
        return 0
    tv = load("turnover.json", {}) or {}
    asof, nxt = tv.get("asof"), tv.get("next")
    day = last_trading_day()
    if asof != day and not force:
        print(f"週轉率資料還沒更新（{asof}，應為 {day}）")
        return 0
    now = datetime.now(timezone(timedelta(hours=8)))
    if not force and not tv.get("dtReady") and now.date().isoformat() == asof and now.hour < 21:
        print("當沖資料還沒到（要用來排除暫停先賣後買的股票），晚點再發")
        return 0
    if not force and not eve and (now.date().isoformat() != nxt or not (8 * 60 + 20 <= now.hour * 60 + now.minute < 9 * 60)):
        # 只在當天早上 08:20～09:00 發（跟 85g 一起）；半夜日期已經換成隔天也不能發
        print(f"高週轉＋漲停／高當沖比名單在 {nxt} 早上 08:30 跟 85g 一起發")
        return 0
    try:
        state = json.loads(TURNOVER_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if asof in state["sent"] and not force and not eve:
        print(f"{asof} 的高週轉漲停名單已推過")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    al = []   # 「高週轉＋漲停」2026/11 起改成只觀察（2019-22 每筆 −0.44%），由「散戶擁擠＋力竭反轉」取代（85g 卡片裡）
    m = Msg(({"final": "【明日預覽・定案】"}.get(EVE_STAGE or "", "【明日預覽】") if eve else "【預覽】" if force else "") + "🔻 高當沖比開高走低", f"{md(nxt)} 開高走低觀察名單・{md(asof)} 收盤", accent="#16A34A", url=f"{SITE}/turnover/", button="開啟週轉率頁")
    size_tier = None if eve else size_section(m, now.date().isoformat(), "tv")
    dal = tv.get("dtAlert") or []
    SS, ctx = _scorer(nxt) if nxt else (None, None)
    dal, d_low = _rank(SS, ctx, "dtFade", dal)   # 順位＝因子分數；低於門檻的不推
    if eve:
        _pv("dtFade", dal, d_low)
    m.section("高當沖比＋開高走低", f"{len(dal)} 檔" + (f"・低分不推 {len(d_low)}" if d_low else ""))
    fp = (tv.get("params") or {}).get("dtFade") or {}
    g_lo, g_hi = fp.get("gapMin", -99), fp.get("gapMax", 99)
    rng = ("開跌停以外" if g_lo <= -99 else f"開 ≥ {g_lo:+g}%") + ("" if g_hi >= 99 else f"、開 < {g_hi:+g}%（開高 {g_hi:g}% 以上不做）")
    m.line(f"✅ 進場條件：隔天{rng} → 開盤價放空；停損昨收 +{DT_STOP:g}%；收盤回補", bold=True)
    for r in dal:
        sell = "開盤市價（開跌停不做）" if g_lo <= -99 else f"賣 {_tick_ceil(r['close'] * (1 + g_lo / 100)):g}"
        top = "" if g_hi >= 99 else f"（試撮 > {_tick_floor(r['close'] * (1 + g_hi / 100)):g} 刪單）"
        m.plan(r["name"], r["code"], "空（當沖）", "08:30～09:00 掛單", sell + top, "13:25 前", "市價回補",
               f"{_tick_floor(r['close'] * (1 + DT_STOP / 100)):g}（昨收 {r['close']:g} +{DT_STOP:g}%）", score=_scev("dtFade", r),
               why=_join(f"昨 {r['ret']:+.1f}%（收黑K）・當沖比 {r['dt']:.0f}%・成交 {r['valueYi']:g} 億", _scwhy(r)), color="#D97706")
    if not dal:
        m.line("候選的分數都低於門檻，今天不做" if d_low else f"今天沒有當沖比 ≥ {tv.get('dtMin', 60)}%、收黑K 但仍收漲的股票（成交 ≥ 1 億）", color=FLAT)
    _low_note(m, SS, "dtFade", d_low)
    fade_s = next((s for s in tv.get("dtStats", []) if "開高走低" in s["group"]), None)
    if size_tier == "低":
        m.line("小型股偏強日：高當沖比 2019 起回測這種日子平均 −0.2～−0.6%（其他日子 +0.2～+0.6%），建議暫停", color="#D97706")
    if fade_s:
        m.kv("回測隔天開盤→收盤", f"{fade_s['o2c']:+.2f}%（黑K {fade_s['black']:.0f}%）", color=sign_tone(fade_s["o2c"]))
        m.kv("開盤空收盤補（全額成本）", f"{fade_s['shortNet']:+.2f}%", color=sign_tone(fade_s["shortNet"]))
    pr = tv.get("params") or {}
    def cond(p_):
        lo_, hi_ = p_.get("gapMin", -99), p_.get("gapMax", 99)
        a = [] if lo_ <= -99 else ["開平盤以上" if lo_ == 0 else f"開高 {lo_:g}% 以上"]
        b = [] if hi_ >= 99 else [f"開高超過 {hi_:g}% 不做"]
        return "、".join(a + b)
    gm = [f"{lab}：{cond(p_)}" for lab, p_ in (("高當沖比", pr.get("dtFade") or {}),) if cond(p_)]
    m.note(f"已排除隔天處置、暫停先賣後買的股票。做法：開盤放空、收盤回補，漲到昨收 +{DT_STOP:g}% 停損；開跌停不做" + ("。進場條件（" + "；".join(gm) + "）" if gm else "")
           + "。參數每週依回測自動檢討，收盤後會推當沖復盤。")
    text = m.text()
    print(text)
    if force or eve:
        if eve and not (al or dal):
            return 0
        return 0 if dry else (send_telegram(m) and 0)
    late = now.date().isoformat() > nxt or (now.date().isoformat() == nxt and now.hour >= 9)
    if late:
        print(f"已經過了 {md(nxt)} 開盤，不再推播")
    if not dry:
        if (al or dal) and not late and not send_telegram(m):
            print("（沒有設定任何推播管道，只印出內容）")
        if not late:
            try:
                _dt_morning_save(nxt, "dtFade", [{"code": r["code"], "name": r["name"], "close": r["close"], "gapMin": g_lo, "gapMax": g_hi,
                                                  "stop": _tick_floor(r["close"] * (1 + DT_STOP / 100))} for r in dal])
            except Exception as e:  # noqa: BLE001
                print(f"當沖名單存檔失敗：{e}")
        state["sent"] = sorted(set(state["sent"]) | {asof})[-60:]
        TURNOVER_STATE.parent.mkdir(parents=True, exist_ok=True)
        TURNOVER_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


MORNING_STATE = ROOT / "data" / "notify" / "morning-sent.json"
TPE_TZ = timezone(timedelta(hours=8))
WEEK = "一二三四五六日"


def _holidays() -> set:
    try:
        return set(json.loads((ROOT / "data" / "calendar.json").read_text(encoding="utf-8")).get("holidays", []))
    except (OSError, ValueError):
        return set()


def prev_trading_day(d: date) -> date:
    hol = _holidays()
    d -= timedelta(days=1)
    while d.weekday() >= 5 or d.isoformat() in hol:
        d -= timedelta(days=1)
    return d


def night_futures() -> dict | None:
    """期交所 MIS：台指期盤後（夜盤）近月行情；MarketType 1＝盤後時段"""
    try:
        r = requests.post("https://mis.taifex.com.tw/futures/api/getQuoteList", timeout=20, json={
            "MarketType": "1", "SymbolType": "F", "KindID": "1", "CID": "TXF", "ExpireMonth": "", "RowSize": "全部",
            "PageNo": "", "SortColumn": "", "AscDesc": "A"})
        rows = r.json()["RtData"]["QuoteList"]
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        print("期交所夜盤抓不到：", e)
        return None
    f = lambda x: float(x) if x not in (None, "") else None  # noqa: E731
    spot = next((x for x in rows if x["SymbolID"] == "TXF-P"), {})
    fut = [x for x in rows if x["SymbolID"].startswith("TXF") and x["SymbolID"].endswith("-M") and f(x.get("CLastPrice"))]
    if not fut:
        return None
    x = fut[0]
    return {"name": x["DispCName"].replace("臺", "台"), "date": x["CDate"], "time": x.get("CTime") or "", "last": f(x["CLastPrice"]),
            "ref": f(x["CRefPrice"]), "diff": f(x["CDiff"]), "rate": f(x["CDiffRate"]), "high": f(x["CHighPrice"]),
            "low": f(x["CLowPrice"]), "vol": int(f(x["CTotalVolume"]) or 0), "spot": f(spot.get("CRefPrice"))}


FTW_API = "https://script.google.com/macros/s/AKfycbzU4dONVYjC2b3aRVCGp0djYmEVFo4j3MLt_V_S9BZKaYUATLw_X3Z3uIkJhle9F09vaQ/exec"


def ftw_quote() -> dict | None:
    """富台指（新加坡交易所 FTSE 台灣指數期貨）：借用 optratw.com 網頁背後的公開行情 API（第三方、非官方，可能隨時失效）"""
    try:
        data = requests.get(FTW_API, timeout=30).json().get("data") or []
        x = next(x for x in data if "富台" in (x.get("name") or "") or "TWN" in (x.get("name") or ""))
        return {"price": float(x["price"]), "pct": float(str(x["percent"]).rstrip("%"))}
    except (requests.RequestException, ValueError, KeyError, TypeError, StopIteration):
        return None


def ewt_proxy() -> dict | None:
    """沒有夜盤資料時的替代：美股 iShares MSCI 台灣 ETF（EWT）前一晚漲跌"""
    try:
        res = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/EWT", params={"range": "5d", "interval": "1d"},
                           headers={"User-Agent": "Mozilla/5.0"}, timeout=20).json()["chart"]["result"][0]
        cl = [c for c in res["indicators"]["quote"][0]["close"] if c]
        d = datetime.fromtimestamp(res["timestamp"][-1], timezone.utc).date().isoformat()
        return {"close": cl[-1], "chg": (cl[-1] / cl[-2] - 1) * 100, "date": d}
    except (requests.RequestException, ValueError, KeyError, TypeError, IndexError):
        return None


def night_insti(m, today) -> None:
    """夜盤外資台指期淨多空單增減（期交所盤後交易時段三大法人，fetch_futures.py --night）＋推估夜盤後外資淨未平倉"""
    ni = load_data("futures/night_insti.json", {}) or {}
    r = ni.get(today.isoformat())
    if not r or not (r.get("txf") or {}).get("f"):
        return
    tx = (r.get("txf") or {}).get("f", [0, 0])[0]
    mx = (r.get("mtx") or {}).get("f", [0, 0])[0]
    eq = tx + mx / 4
    m.kv("外資夜盤增減", f"台指 {tx:+,.0f} 口・小台 {mx:+,.0f} 口（合計約大台 {eq:+,.0f} 口）", color=sign_tone(eq))
    dd = load_data("futures/daily.json", {}) or {}
    prev = [d for d in sorted(dd) if d < today.isoformat() and (dd[d].get("txf") or {}).get("f")]
    if prev:
        base = dd[prev[-1]]["txf"]["f"][0]
        m.kv("外資台指淨未平倉", f"{base:+,.0f} → 夜盤後約 {base + tx:+,.0f} 口（{int(prev[-1][5:7])}/{int(prev[-1][8:10])} 日盤收盤 → 夜盤）",
             color=sign_tone(tx))


def morning_brief(dry: bool, force: bool = False) -> int:
    now = datetime.now(TPE_TZ)
    today = now.date()
    if today.weekday() >= 5 and not force:
        print("週末不發盤前快報")
        return 0
    try:
        state = json.loads(MORNING_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if today.isoformat() in state["sent"] and not force:
        print("今天的盤前快報已發過")
        return 0
    if now.hour * 60 + now.minute > 9 * 60 + 30 and not force:
        print("已經超過 09:30，不發盤前快報")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    intl = load("intel/intl.json", {}) or {}
    quotes = {q["sym"]: q for g in intl.get("groups", []) for q in g.get("quotes", [])}
    us = intl.get("usDate") or ""
    closed = today.isoformat() in _holidays()
    m = Msg(("【預覽】" if force else "") + "🌅 盤前快報", f"{md(today.isoformat())}（週{WEEK[today.weekday()]}）・美股 {md(us) if us else '—'} 收盤"
            + ("・今天台股休市" if closed else ""), accent="#f59e0b", url=f"{SITE}/global/", button="開啟國際類股連動")

    # 1) 台指期夜盤；抓不到就用富台指換算，再不行用 EWT
    nf = night_futures()
    ftw = ftw_quote()
    want = prev_trading_day(today).strftime("%Y%m%d")
    if nf and nf["date"] == want:
        m.section("台指期夜盤", f"{nf['name'].replace('台指期', '台指期 ')}・{md(nf['date'][:4] + '-' + nf['date'][4:6] + '-' + nf['date'][6:])} 夜盤")
        m.kv("夜盤收盤", f"{nf['last']:,.0f}（{nf['diff']:+,.0f}，{nf['rate']:+.2f}%）", color=sign_tone(nf["diff"]))
        if nf["spot"]:
            gap = nf["last"] - nf["spot"]
            m.kv("對加權指數收盤", f"{gap:+,.0f} 點（{gap / nf['spot'] * 100:+.2f}%）", color=sign_tone(gap))
        if nf["high"] and nf["low"]:
            m.kv("夜盤高／低", f"{nf['high']:,.0f}／{nf['low']:,.0f}")
        m.kv("成交量", f"{nf['vol']:,} 口")
        if ftw:
            m.kv("富台指", f"{ftw['price']:,.2f}（{ftw['pct']:+.2f}%）", color=sign_tone(ftw["pct"]))
        night_insti(m, today)
    else:
        atm = (load("market/atmosphere.json", {}) or {}).get("days") or []
        ix = (nf or {}).get("spot") or (atm[-1].get("ix") if atm else None)
        ewt = None if ftw else ewt_proxy()
        if ftw:
            m.section("台指期預估（富台指換算）")
            m.kv("富台指", f"{ftw['price']:,.2f}（{ftw['pct']:+.2f}%）", color=sign_tone(ftw["pct"]))
            if ix:
                est = ix * (1 + ftw["pct"] / 100)
                m.kv("換算加權指數", f"{est:,.0f}（{est - ix:+,.0f} 點）", color=sign_tone(ftw["pct"]))
            m.note("期交所夜盤資料暫時抓不到，改用富台指漲跌幅換算，僅供參考")
        else:
            m.section("台股夜間參考（EWT 換算）")
            if ewt:
                m.kv(f"EWT 台灣 ETF（{md(ewt['date'])}）", f"{ewt['chg']:+.2f}%", color=sign_tone(ewt["chg"]))
                if ix:
                    est = ix * (1 + ewt["chg"] / 100)
                    m.kv("換算加權指數", f"{est:,.0f}（{est - ix:+,.0f} 點）", color=sign_tone(ewt["chg"]))
            m.note("期交所夜盤與富台指都抓不到，改用美股 EWT 的漲跌換算，僅供參考")

    # 2) 美股主要指數
    m.section("美股主要指數")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import us_market
    usd = today - timedelta(days=1)
    while usd.weekday() >= 5:
        usd -= timedelta(days=1)
    ust = us_market.status(usd)
    if ust and ust[0] == "closed":
        m.line(f"{usd.month}/{usd.day} 美股休市（{ust[1]}），下面是前一個交易日的收盤", color="#D97706")
    elif ust and ust[0] == "early":
        m.line(f"{usd.month}/{usd.day} 美股提早收盤（{ust[1]}），成交清淡", color=FLAT)
    for sym, name in (("^DJI", "道瓊"), ("^GSPC", "S&P 500"), ("^IXIC", "那斯達克"), ("^SOX", "費城半導體"), ("TSM", "台積電 ADR"), ("TWD=X", "美元兌台幣")):
        q = quotes.get(sym)
        if q:
            fmt = f"{q['close']:,.2f}" if q["close"] < 100 else f"{q['close']:,.0f}"
            m.kv(name, f"{fmt}（{q['chg']:+.2f}%）", color=sign_tone(q["chg"]) if sym != "TWD=X" else "#0F172A")

    # 2.5) 商品報價日報（2026-12-27 補舊「商品報價-每日日報」任務）：每天列全部品項，大幅異動另外由 commodity_alert 推
    try:
        ser = (load_data("intel/us.json", {}) or {}).get("series") or {}
        rows_c = []
        for sym, (cname, _fl, _sect) in COMMODITIES.items():
            s_ = [x for x in ser.get(sym) or [] if x[1]]
            if len(s_) >= 2:
                rows_c.append((cname, s_[-1][0], s_[-1][1], (s_[-1][1] / s_[-2][1] - 1) * 100))
        miss = [n for sym, (n, _a, _b) in COMMODITIES.items() if n not in {r[0] for r in rows_c}]
        if rows_c:
            m.section("商品報價", f"{len(rows_c)} 項")
            for cname, d_, px, ch in rows_c:
                m.kv(f"{cname}（{md(d_)}）", f"{px:,.2f}（{ch:+.2f}%）", color=sign_tone(ch))
            if miss:
                m.note("抓不到：" + "、".join(miss))
    except Exception as e:  # noqa: BLE001
        print(f"商品報價日報失敗：{e}")

    # 3) 市場風險
    rk = load("risk.json", {}) or {}
    if rk.get("temp") is not None:
        m.section("市場風險", f"溫度 {rk['temp']:.0f}・{rk['tempLabel']}")
        lv = {"正常": "#0F172A", "警戒": "#D97706", "危險": "#E5484D"}
        for i in rk.get("indicators", []):
            if i["id"] not in ("vix", "vvix", "vixts", "move", "hy"):
                continue
            unit = " bp" if i["unit"] == "bp" else ""
            chg = i["chg20"] if i["id"] == "hy" else i["chg1"]
            tag = "（20日 " if i["id"] == "hy" else "（"
            val = f"{i['value']:,.{i['dec']}f}{unit}" + ("" if chg is None else f"{tag}{chg:+,.{i['dec']}f}）")
            m.kv(i["name"] + ("" if i["level"] == "正常" else f"・{i['level']}"), val, color=lv[i["level"]])
        cr = [c for c in rk.get("credit", []) if c["value"] >= 50][:5]
        if cr:
            m.kv("科技廠隱含 CDS（5 日）", "、".join(f"{c['sym']} {c['value']:.0f}({c['chg5']:+.0f})" for c in cr))
        for x in rk.get("alerts", [])[:5]:
            m.line(f"⚠ {x}", color="#D97706")

    # 4) 類股龍頭與台股預估反應：龍頭漲跌幅大的優先
    NAME = {"^SOX": "費半", "CL=F": "原油", "HG=F": "銅", "GC=F": "黃金", "SI=F": "白銀", "BDI": "BDI", "SCFI": "SCFI"}
    rows = []
    for g in intl.get("groups", []):
        if g["name"] in ("美股大盤", "美元兌台幣", "費城半導體"):
            continue
        q = next((x for x in g.get("quotes", []) if x["sym"] == g.get("lead")), None) or (g.get("quotes") or [None])[0]
        if q and q.get("chg") is not None:
            rows.append((g, q))
    uh = load("intel/us_heat.json", {}) or {}
    if uh.get("themes"):
        ths = uh["themes"]
        hot = [t for t in ths if (t["z"] or 0) > 0][:5]
        cold = [t for t in reversed(ths) if (t["z"] or 0) < 0][:3]
        m.section("美股族群熱度", f"美股 {md(uh['usDate'])}" if uh.get("usDate") else "")
        m.cols("漲跌", "熱度")
        for t in hot + cold:
            twg = "；".join(f"{g['group']}：" + "、".join(x["name"] for x in g["stocks"][:3]) for g in t["tw"][:2])
            mv = "、".join(f"{s_} {c_:+.1f}%" for s_, c_ in t["movers"][:3]) if (t["z"] or 0) > 0 else "、".join(f"{s_} {c_:+.1f}%" for s_, c_ in t["movers"][-2:])
            sub = f"{t['breadth']}% 上漲・量比 {t['vol'] if t['vol'] else '—'}・5 日 {t['ret5']:+.1f}%・{mv}" + (f"\n台股 {twg}" if twg else "")
            m.stock(("🔥 " if t["label"] == "強" else "🧊 " if t["label"] == "弱" else "") + t["name"], "", f"{t['ret']:+.2f}%",
                    f"{t['z']:+.1f}σ" if t["z"] is not None else "—", color=sign_tone(t["ret"]), sub=sub)
        m.note("熱度＝昨晚等權漲跌 ÷ 這個族群近 60 天的日波動（±1.5σ 以上標 🔥／🧊）；台股列對應族群的代表股。"
               "回測近 2 年：🔥 的台股對應族群隔天平均開高 +1.8%（記憶體、PCB 約 +3%），但開盤後平均再回 −0.3%——是「開盤會跳」，不要追開盤；"
               "🧊 平均開低 −2.1%、開盤後反彈 +0.3%")

    rows.sort(key=lambda x: -abs(x[1]["chg"]))
    if rows:
        m.section("類股龍頭 → 台股預估", f"美股 {md(us)}" if us else "")
        m.cols("收盤", "漲跌")
        for g, q in rows[:9]:
            react = [x for x in (q.get("react") or []) if abs(x.get("exp") or 0) >= 0.3][:4]
            sub = ("台股：" + "、".join(f"{x['name']} {x['exp']:+.1f}%" for x in react)) if react else \
                ("相關：" + "、".join(x["name"] for x in g.get("members", [])[:4]) if g.get("members") else "")
            if q.get("date") and us and q["date"] != us:
                sub = f"（{md(q['date'])}）" + sub
            close = f"{q['close']:,.2f}" if q["close"] < 1000 else f"{q['close']:,.0f}"
            m.stock(g["name"], NAME.get(q["sym"], q["sym"]), close, f"{q['chg']:+.2f}%", color=sign_tone(q["chg"]), sub=sub)
        m.note("台股預估＝β × 龍頭漲跌（過去約半年的隔日連動），只列預估 ±0.3% 以上的股票，僅供參考")

    # 5) 今明重點大事（同首頁 build_home.week_events）
    try:
        tmr = today + timedelta(days=1)
        evs = _week_events(today, tmr)
        if evs:
            m.section("今明重點", f"{len(evs)} 件")
            for e in evs[:12]:
                _event_line(m, e, show_date=e["d"] != today.isoformat())
            if len(evs) > 12:
                m.line(f"…另有 {len(evs) - 12} 件，見首頁", color=FLAT)
    except Exception as ex:  # noqa: BLE001  大事清單抓不到不影響快報
        print("今明重點失敗：", ex)

    print(m.text())
    if dry:
        return 0
    if not force:
        target = now.replace(hour=8, minute=0, second=0, microsecond=0)
        if now < target:
            wait = (target - now).total_seconds()
            print(f"等到 08:00 再發（{wait / 60:.0f} 分鐘）")
            import time
            time.sleep(wait)
    if not send(m):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state["sent"] = sorted(set(state["sent"]) | {today.isoformat()})[-60:]
        MORNING_STATE.parent.mkdir(parents=True, exist_ok=True)
        MORNING_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


G85_STATE = ROOT / "data" / "notify" / "g85-sent.json"
DT_MORNING = ROOT / "data" / "strategy" / "dt_morning.json"   # 早上正式版實際推出的當沖名單 → flow_live 的 dt_open_live 開盤後即時推


def _dt_morning_save(day: str, key: str, rows: list[dict]):
    try:
        doc = json.loads(DT_MORNING.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    if doc.get("date") != day:
        doc = {"date": day}
    doc[key] = rows
    doc["updatedAt"] = datetime.now(TPE_TZ).isoformat(timespec="seconds")
    DT_MORNING.parent.mkdir(parents=True, exist_ok=True)
    DT_MORNING.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


SIZE_SIGNAL = ROOT / "data" / "strategy" / "size_signal.json"


def size_section(m, today: str, which: str):
    """今天的大小型股預測（scripts/size_signal.py，08:25 算）：大型股贏的機率落在最低 1/3 → 當沖空建議暫停或減量"""
    try:
        sz = json.loads(SIZE_SIGNAL.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sz = {}
    if sz.get("date") != today:
        m.line("大小型股預測：今天的還沒算出來，照原本打法", color=FLAT)
        return None
    p, t = sz["pLarge"], sz["tier"]
    if t == "低":
        bt = "85g 平均約 0%"
        m.line(f"⚠️ 小型股偏強日：大型股贏的機率 {p:.0%}（落在最低 1/3）。回測這種日子 {bt}，建議暫停或減半", color="#D97706", bold=True)
    else:
        m.line(f"大小型股預測：大型股贏的機率 {p:.0%}（{t}）→ 照常做" + ("，偏向黑K" if t == "高" else ""), color=INK)
    return t


from build_strategy import DT_STOP  # noqa: E402  當沖空單停損 %（所有當沖策略共用）


def _tick_floor(p: float) -> float:
    """依台股升降單位無條件捨去（停損回補價）"""
    t = 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5
    return round(int(p / t + 1e-6) * t, 2)


def _tick_ceil(p: float) -> float:
    """依台股升降單位無條件進位（放空限價：開盤要 ≥ 這個價才成交）"""
    import math
    t = 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5
    return round(math.ceil(p / t - 1e-6) * t, 2)


# ── 因子評分（scripts/strat_score.py，2026-12-12）：每個策略的候選依分數排順位，低於門檻的當天不推 ──
def _scorer(day: str):
    """進場日 day 的評分工具；算不出來回 (None, None)，推播照原本順序"""
    try:
        import strat_score
        return strat_score, strat_score.Ctx(day)
    except Exception as e:  # noqa: BLE001
        print(f"因子評分失敗（照原本順序）：{e}")
        return None, None


EVE_STAGE: str | None = None   # 明日預覽：draft 初版／final 定案（dt_eve_alert 設定，g85_alert 標題用）
EVE_ONLY: set | None = None   # 明日預覽補發：只留這些策略的段落
DT_PREVIEW: dict | None = None   # 明日預覽時收集各策略候選 → data/strategy/dt_preview.json（網站讀，順序跟推播一樣）
PV_KEYS = ("close", "chg", "ret", "stop", "stopCap", "limit", "lo", "hi", "openLo", "openHi", "star", "starWhy", "tier", "rank",
           "group", "leaderName", "drop3", "marginChg3", "main", "top1", "dt", "turnover", "gapMax", "hiLo", "hiHi")


def _pv(strat: str, shown: list, low: list = (), SS=None, ctx=None):
    """明日預覽：把這個策略推播的候選（順序同推播）＋低於門檻沒推的記進 DT_PREVIEW"""
    if DT_PREVIEW is None:
        return
    rows = []
    for c, below in [(c, False) for c in shown] + [(c, True) for c in low]:
        r = c.get("_score")
        if r is None and SS is not None and ctx is not None:
            try:
                r = SS.score(strat, c["code"], ctx)
            except Exception:  # noqa: BLE001
                r = None
        sc = r.get("score") if r else None
        ev = None
        if sc is not None:
            try:
                import research_strat_ev
                ev = research_strat_ev.lookup(_ev_doc(), strat, int(sc))
            except Exception:  # noqa: BLE001
                ev = None
        row = {"code": c.get("code"), "name": c.get("name"), "score": sc, "scoreRange": [r.get("lo"), r.get("hi")] if r else None,
               "scoreStatus": (r.get("status") if r else None), "belowThreshold": below, "scoreWhy": _scwhy(c) if c.get("_score") else "",
               "ev": ev}
        row.update({k: c[k] for k in PV_KEYS if k in c and isinstance(c[k], (int, float, str, bool, type(None)))})
        rows.append(row)
    DT_PREVIEW["strats"][strat] = rows


def _rank(SS, ctx, strat: str, cands: list, extra=None) -> tuple[list, list]:
    if not SS or not cands:
        return list(cands), []
    try:
        return SS.rank(strat, cands, ctx, extra=extra)
    except Exception as e:  # noqa: BLE001
        print(f"{strat} 評分失敗（照原本順序）：{e}")
        return list(cands), []


def _sg(n: int) -> str:
    return "0" if n == 0 else f"{n:+d}".replace("-", "−")


def _sc(c: dict) -> str:
    """推播標題列的分數：「+1 分」；還有因子要等明早美股的加 ⏳"""
    r = c.get("_score")
    return "" if not r else f"{_sg(r['score'])} 分" + ("⏳" if r["missing"] else "")


def _scwhy(c: dict) -> str:
    r = c.get("_score")
    if not r:
        return ""
    s = "・".join(r["parts"]) if r["parts"] else "因子都在中間"
    if r["missing"]:
        s += f"；{'、'.join(r['missing'])}明早才知道（{_sg(r['lo'])}～{_sg(r['hi'])} 分）"
    if r["status"] == "maybe":
        s += "，⏳ 可能掉到門檻以下，看早上正式版"
    return s


def _join(*xs) -> str:
    return "・".join(x for x in xs if x)


_EV_DOC = None
DT_ORDER_DEFAULT = ["mcpre", "luLock", "exhaust", "gWeak", "dtFade", "g85"]   # strat_ev.json 讀不到時的順序


def _ev_doc() -> dict:
    """策略 × 分數的預期每筆報酬表（研究產生：data/research/strat_ev.json，scripts/research_strat_ev.py）"""
    global _EV_DOC
    if _EV_DOC is None:
        _EV_DOC = load_data("research/strat_ev.json", {}) or {}
    return _EV_DOC


def _ev_txt(strat: str, score) -> str:
    """「預期每筆 +0.35%」：research_strat_ev.lookup(ev, 策略, 分數)；查不到回空字串"""
    if score is None:
        return ""
    try:
        import research_strat_ev
        v = research_strat_ev.lookup(_ev_doc(), strat, int(score))
    except Exception as e:  # noqa: BLE001
        print(f"{strat} 預期每筆查不到：{e}")
        return ""
    return "" if v is None else f"預期每筆 {v:+.2f}%"


def _scev(strat: str, c: dict) -> str:
    """推播標題列：「+1 分・預期每筆 +0.58%」"""
    r = c.get("_score")
    return _join(_sc(c), _ev_txt(strat, r["score"]) if r else "")


# 推播的策略代號 → 策略總表（data/research/scorecard.json）的代號；None＝總表沒有，夏普不知道
DT_SHARPE_KEY = {"luLock": "luLock", "H1": "overnightWeak", "exhaust": "exhaust", "g85": "g85", "blackbody": "blackbody",
                 "gWeak": "gWeak", "covernext": "covernext", "HOT": "hotRed", "V1X": "dtSurge", "dtFade": "dtFade",
                 "euphoria": "euphoria", "weakpop": "weakpop", "mcpre": None, "panic": None, "bigfade": None}
_DT_SHARPE = None


def dt_sharpe() -> dict:
    """{推播代號: 策略總表的夏普 或 None}（2026-12-29 使用者：隔日當沖推播照夏普高→低排）"""
    global _DT_SHARPE
    if _DT_SHARPE is None:
        sc = load_data("research/scorecard.json", {}) or {}
        _DT_SHARPE = {k: (sc.get(v) or {}).get("sharpe") if v else None for k, v in DT_SHARPE_KEY.items()}
    return _DT_SHARPE


def _dt_order() -> list:
    """當沖策略的排列順序＝策略總表的夏普高→低（2026-12-29 起；之前是 strat_ev.json 的預期每筆）；沒有夏普的放最後，照舊順序"""
    old = list(((_ev_doc().get("order") or {}).get("daytrade")) or DT_ORDER_DEFAULT)
    keys = list(DT_SHARPE_KEY) + [k for k in old if k not in DT_SHARPE_KEY]
    sh = dt_sharpe()
    return sorted(keys, key=lambda k: (sh.get(k) is None, -(sh.get(k) or 0), old.index(k) if k in old else len(old)))


def _by_order(keys) -> list:
    o = _dt_order()
    return sorted(keys, key=lambda k: o.index(k) if k in o else len(o))


def _low_note(m, SS, strat: str, low: list):
    """低於門檻的列一行；再附這個策略怎麼打分數"""
    if not SS:
        return
    if low:
        m.note(f"另有 {len(low)} 檔分數低於門檻，已排除")   # 2026-12-29 使用者：低於門檻的不列名字
    m.note(SS.short_text(strat))


def half_note(key: str) -> str | None:
    """最新每週復盤（data/research/weekly/）判定「偏離」的策略 → 推播標明部位減半（SOP：偏離 → 部位減半；
    2026-12-16 使用者決定 85g、族群點火連續 2 週偏離「先不停、部位減半續推」）。復盤恢復正常就自動拿掉。"""
    files = sorted((ROOT / "data" / "research" / "weekly").glob("20*.json"))
    if not files:
        return None
    try:
        rep = {r.get("key"): r for r in json.loads(files[-1].read_text(encoding="utf-8")).get("reports") or []}
    except (OSError, ValueError):
        return None
    st = str((rep.get(key) or {}).get("status") or "")
    if "偏離" not in st:
        return None
    return f"⚠️ 部位減半：{files[-1].stem} 週復盤判定偏離回測（近 60 天每筆比全期低 2 個標準誤以上），照 SOP 部位減半續推，週六復盤恢復正常才回到全額"


THEME_POS = ROOT / "data" / "strategy" / "theme_ignite_pos.json"
THEME_HOLD, THEME_PICK = 120, 3


def _td_known() -> list[str]:
    data = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
    return sorted(f.stem for f in (data / "daily").glob("20*.json"))


def theme_ignite_alert(dry: bool, force: bool = False) -> int:
    """族群點火（build_theme_ignite.py）：今天收盤 RS 第一次創一年新高的族群；跟當沖明日預覽一起發
    買賣時點（2026-12-23 使用者決定，docs/research/entry_timing_live.md 第 3 節）：隔天 13:25～13:30 收盤集合競價買族群裡點火日前 60 天漲最多的 3 檔
    （隔天收盤漲停那檔不買），抱滿 120 個交易日（隔天算第 1 天）、第 121 天 09:00 開盤賣，第 120 天晚上推「明天開盤賣」；不設停損、部位減半。
    紀錄 data/strategy/theme_ignite_pos.json（每次點火：族群、點火日、買進日、賣出日、3 檔）；沒有點火也沒有明天要賣的就不發"""
    import build_margin
    data = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
    ti = load("theme_ignite.json", {}) or {}
    # 2026-12-29 使用者選照回測規則：只推族群量放大 1.5 倍、或 8 成成員站上 50 日線的（strong），其他只寫個數
    tdy = [x for x in ti.get("today") or [] if x.get("strong")]
    nweak = len(ti.get("today") or []) - len(tdy)
    known = _td_known()
    asof = ti.get("asof") or (known[-1] if known else None)
    if not asof:
        return 0
    tmr = build_margin.add_trading_days(data, asof, 1, known)
    try:
        pos = json.loads(THEME_POS.read_text(encoding="utf-8"))
    except (OSError, ValueError):   # 第一次：用近 120 天的點火補（上線前的部位也照新規則賣）
        pos = {"items": [{"group": x["group"], "date": x["date"], "buy": build_margin.add_trading_days(data, x["date"], 1, known),
                          "exit": build_margin.add_trading_days(data, x["date"], THEME_HOLD + 1, known), "codes": [], "seed": True}
                         for x in ti.get("recent") or [] if x.get("date") and x["date"] < asof]}
    due = [x for x in pos["items"] if x["exit"] == tmr]
    if not tdy and not due and not nweak:
        print(f"族群點火：{asof} 沒有族群點火，{tmr} 也沒有到期要賣的")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    bt = ti.get("backtest") or {}
    ex = build_margin.add_trading_days(data, asof, THEME_HOLD + 1, known)
    m = Msg(("【預覽】" if force else "") + "🔥 族群點火（題材起漲點）",
            f"{md(asof)} 收盤・{len(tdy)} 個族群符合點火條件" + (f"・{md(tmr)} 開盤賣 {len(due)} 個" if due else ""),
            accent="#EA580C", url=f"{SITE}/theme-ignite/", button="開啟族群點火")
    if (hn := half_note("theme")):
        m.line(hn, color="#D97706", bold=True)
    if nweak:
        m.line(("" if tdy else "0 個可以做：") + f"另有 {nweak} 個族群創新高，但量沒放大、也不到 8 成成員站上 50 日線，已排除", color="#64748B")
    if due:
        m.section(f"🔔 {md(tmr)} 09:00 開盤賣（抱滿 {THEME_HOLD} 天）", f"{len(due)} 個族群")
        for x in due:
            m.line(f"賣出：{x['group']}（{md(x['date'])} 點火、{md(x['buy'])} 收盤買）" + (f"：{'、'.join(x['codes'])}" if x.get("codes") else "") +
                   "；開盤跌停賣不掉就隔天開盤", bold=True)
    new_items = []
    for x in tdy:
        m.section(x["group"], f"{x['n']} 檔")
        pick = sorted([s_ for s_ in x["members"] if s_.get("r60") is not None], key=lambda s_: -s_["r60"])[:THEME_PICK]
        for s_ in pick:
            m.plan(s_["name"], s_["code"], "做多（部位減半）", f"{md(tmr)} 13:25～13:30 收盤集合競價", "漲停價（收盤漲停那檔不買）",
                   f"{md(ex)} 09:00 開盤（第 {THEME_HOLD + 1} 天）", "開盤市價", "不設停損",
                   why=f"點火前 60 天 {s_['r60']:+.1f}%（族群前 {THEME_PICK} 名）")
        m.line(f"✅ 進場條件：族群相對強弱第一次創一年新高（之前 120 天沒創過），而且族群量放大 1.5 倍以上，或 8 成成員站上 50 日線 → 隔天收盤買族群裡前 60 天漲最多的 {THEME_PICK} 檔（等權、部位減半）；"
               f"不是今天收盤買（21:00 才推，買不到）", color="#64748B")
        new_items.append({"group": x["group"], "date": asof, "buy": tmr, "exit": ex, "codes": [f"{s_['name']}{s_['code']}" for s_ in pick]})
        m.line(f"族群 20 日 {x['r20']:+.1f}%・60 日 {x['r60']:+.1f}%・量比 {x['vol'] if x['vol'] else '—'}・站上 MA50 {x['ab50']}%・創 60 日高 {x['br60']}%", color=INK)
        m.cols("近 20 日", "日均成交")
        for s_ in x["members"][:6]:
            m.stock(("🆕 " if s_["newHigh"] else "") + s_["name"], s_["code"], f"{s_['r20']:+.1f}%" if s_["r20"] is not None else "—",
                    f"{s_['valYi']:g} 億", color=sign_tone(s_["r20"]))
    if bt:
        m.note(f"回測 2013 起：點火後 120 日相對全市場超額 {'／'.join(f'{v:+.1f}%' for v in bt['ignite120'])}"
               f"（2013-18／2019-22／2023+；一般 {'／'.join(f'{v:+.1f}%' for v in bt['base120'])}），符合條件的一年內翻倍機率 2023+ 約 12～21%（一般約 4%）。"
               "點火時族群通常已離低點漲約 5 成，是「題材成形」的確認，不是最低點；個股進場再看 EP／突破。🆕＝個股今天創 60 日新高")
    print(m.text())
    if not dry:
        send_telegram(m)   # 策略推播一律 Telegram（2026-12-12：11/13「資訊安全」點火走 LINE 批次，使用者沒看到）
        if not force:
            have = {(x["group"], x["date"]) for x in pos["items"]}
            pos["items"] = [x for x in pos["items"] if x["exit"] >= asof] + [x for x in new_items if (x["group"], x["date"]) not in have]
            pos["updatedAt"] = datetime.now(TPE_TZ).isoformat(timespec="minutes")
            THEME_POS.parent.mkdir(parents=True, exist_ok=True)
            THEME_POS.write_text(json.dumps(pos, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


DT_EVE_STATE = ROOT / "data" / "notify" / "dt-eve-sent.json"


EVE_QUEUE: list | None = None   # 明日預覽收集中的訊息 [(策略代號, Msg, split)]
EVE_KEY: str | None = None      # 正在呼叫的外部推播屬於哪個策略（段落標題認不出來時用）
# 段落標題 → 策略代號（先比對的先算：「當沖比暴增（候選，要等力竭）」不能被認成力竭反轉）
EVE_SEC = [("今日總覽", "_head"), ("當沖比暴增", "V1X"), ("隔夜強日內弱", "H1"), ("人氣王收紅", "HOT"), ("漲停隔日黑K", "luLock"),
           ("股性黑K", "blackbody"), ("力竭", "exhaust"), ("85g", "g85"), ("空族群弱勢", "gWeak"), ("融券", "covernext"),
           ("連跌", "mcpre"), ("高當沖比", "dtFade")]


def _eve_sec_key(title: str):
    return next((k for pat, k in EVE_SEC if pat in title), None)


def _eve_enqueue(msg, split: bool):
    """一則訊息裡有好幾個策略段落（85g 那則、隔夜強日內弱那則）→ 每個策略切成一則，各自排序；認不出來的段落跟著前一段"""
    from line_flex import Msg as _M
    chunks, cur, key = [], [], None
    for it in msg.items:
        k = _eve_sec_key(it[1]) if it[0] == "section" else None
        if k and any(x[0] == "section" for x in cur):
            chunks.append((key, cur))
            cur, key = [], None
        if k and key is None:
            key = k
        cur.append(it)
    chunks.append((key, cur))
    for i, (k, items) in enumerate(chunks):
        mm = _M(msg.title if i == 0 else msg.title.split("：")[0] + "：" + (next((x[1] for x in items if x[0] == "section"), "") or "續"),
                msg.subtitle, msg.accent, msg.url, msg.button)
        mm.items = items
        if not k and not EVE_KEY and "明日預覽" in msg.title:
            k = "_head"   # 「定案沒有變動」這類總說明放最前面
        EVE_QUEUE.append((k or EVE_KEY or "_other", mm, split))


def _eve_flush(dry: bool):
    """照策略總表夏普高→低發；今日總覽最前面，認不出來的（族群點火等）最後"""
    global EVE_QUEUE
    q, EVE_QUEUE = EVE_QUEUE or [], None
    o = _dt_order()
    rank = lambda k: -1 if k == "_head" else o.index(k) if k in o else len(o) + 1  # noqa: E731
    q = sorted(q, key=lambda t: rank(t[0]))   # 同策略照原本順序（sorted 是穩定的）
    sh = dt_sharpe()
    print("明日預覽發送順序：" + "、".join(f"{k}（夏普 {sh[k]:.2f}）" if sh.get(k) is not None else f"{k}（夏普不知道）" for k in dict.fromkeys(t[0] for t in q)))
    if dry:
        return
    for _k, m, split in q:
        send_telegram(m, split=split)


EVE_EXT = [("blackbody", "blackk2_live"), ("covernext", "covernext_live"), ("H1", "dt50_live")]   # 原本各自在 dt-evening 的步驟裡發


def dt_eve_run(dry: bool, force: bool = False) -> int:
    """明日預覽全部當沖名單（85g 那則、連跌開低、股性黑K、融券回補隔天放空、隔夜強日內弱／人氣王收紅／當沖比暴增）
    先收起來，照策略總表的回測夏普高→低一起發（2026-12-29 使用者）。各程式自己的「今晚發過沒」照舊"""
    global EVE_QUEUE, EVE_KEY
    EVE_QUEUE = []
    rc = 0
    try:
        try:
            rc = dt_eve_alert(dry, force=force)
        except Exception as e:  # noqa: BLE001
            print(f"當沖明日預覽失敗：{type(e).__name__} {e}")
            rc = 1
        import importlib
        for key, mod in EVE_EXT:
            EVE_KEY = key
            try:
                importlib.import_module(mod).alert(dry)
            except Exception as e:  # noqa: BLE001
                print(f"{mod} 明日名單推播失敗：{type(e).__name__} {e}")
        EVE_KEY = None
    finally:
        _eve_flush(dry)
    return rc


def dt_eve_alert(dry: bool, force: bool = False) -> int:
    """當沖清單前一晚預覽（明天是交易日的晚上 21:00，週日晚上也發）：最近一個交易日收盤後就能算出的 85g、空族群弱勢、
    散戶擁擠＋力竭反轉、高當沖比先發一版；隔天 08:30 正式版再依美股收盤（大小型股過濾）與最新公告更新。
    資料要是最近一個交易日收盤、名單的「下一個交易日」要是明天。2026-12-23 起 19:00 後先發初版（當沖量沒到）、當沖量到了發定案；
    初版／定案各發一次（data/notify/dt-eve-sent.json 的 draft／sent）"""
    now = datetime.now(TPE_TZ)
    g = load("85g.json", {}) or {}
    tv = load("turnover.json", {}) or {}
    tomorrow = (now.date() + timedelta(days=1)).isoformat()
    last = last_trading_day()
    today = g.get("next") or tomorrow   # 記錄用：預覽的是哪一個交易日
    if not force:
        if g.get("next") != tomorrow or tv.get("next") != tomorrow:
            print(f"明天（{tomorrow}）不是名單的下一個交易日（85g {g.get('next')}、週轉率 {tv.get('next')}），不發明日預覽")
            return 0
        if g.get("asof") != last or tv.get("asof") != last:
            print(f"最近交易日 {last} 的收盤資料還沒進來（85g {g.get('asof')}、週轉率 {tv.get('asof')}），不發明日預覽")
            return 0
        if now.hour < 19 and now.date().isoformat() == last:
            print("19:00 後才發明日預覽")
            return 0
    try:
        state = json.loads(DT_EVE_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    state.setdefault("draft", {})
    if today in state["sent"] and not force:
        print("今天的明日預覽（定案）已發過")
        return 0
    # 2026-12-23 起分兩段（使用者問名單能不能早點出來）：當沖量（證交所 TWTB4U／櫃買）晚上才公布，以前整份等到 22:20 才發。
    # 初版＝19:00 後先發（還沒剔除暫停先賣後買；高當沖比、散戶擁擠力竭要等當沖量）；漲停隔日黑K 分點當時沒到齊的，到齊後補一則；
    # 定案＝當沖量到了再發：和初版比沒變動只寫一行，有變動才重發完整名單（標出差異）
    global DT_PREVIEW, EVE_STAGE, EVE_ONLY
    lu = load_data("strategy/limitup_lock.json", {}) or {}
    lu_ok = lu.get("next") == today and bool(lu.get("ready"))
    draft = state["draft"].get(today)
    stage = "final" if (tv.get("dtReady") or force) else "draft"
    if stage == "draft":
        if draft and (draft.get("lu") or not lu_ok):
            print("初版已發；當沖資料（暫停先賣後買）還沒到，定案版晚點再發" + ("" if draft.get("lu") else "；漲停隔日黑K 分點還沒到齊"))
            return 0
        if draft:   # 補漲停隔日黑K（初版時分點沒到齊）
            EVE_STAGE, EVE_ONLY = "draft", {"luLock"}
            try:
                g85_alert(dry, eve=True)
            finally:
                EVE_STAGE, EVE_ONLY = None, None
            if not dry:
                draft["lu"] = True
                _dt_eve_save(state)
            return 0
    elif draft and not force:   # 定案：先算一次（不發）跟初版比
        DT_PREVIEW = {"strats": {}}
        EVE_STAGE = "final"
        try:
            g85_alert(True, eve=True)
            turnover_alert(True, eve=True)
            _mcpre_preview(today)
        finally:
            EVE_STAGE = None
        new = {k: [r["code"] for r in v if not r.get("belowThreshold")] for k, v in DT_PREVIEW["strats"].items()}
        diff = _dt_eve_diff(draft.get("sig") or {}, new)
        if not diff:
            m = Msg("【明日預覽・定案】當沖名單沒有變動", f"{today[5:].replace('-', '/')}・依 {last[5:].replace('-', '/')} 收盤", accent="#D97706")
            m.line(f"當沖量資料到了（已剔除暫停先賣後買）：名單跟 {draft.get('at', '')} 初版相同；散戶擁擠力竭 {len(new.get('exhaust') or [])} 檔", color=INK)
            print(m.text())
            if not dry:
                send_telegram(m)
        else:
            m = Msg("【明日預覽・定案】當沖名單有變動，以這版為準", f"{today[5:].replace('-', '/')}・依 {last[5:].replace('-', '/')} 收盤", accent="#D97706")
            for ln in diff:
                m.line(ln, color=INK)
            m.line("完整名單見下面幾則", color=FLAT)
            print(m.text())
            if not dry:
                send_telegram(m)
        DT_PREVIEW = None
        if not diff:
            if not dry:
                _dt_preview_write(last, today, now, None)
                state["sent"] = sorted(set(state["sent"]) | {today})[-60:]
                _dt_eve_save(state)
            return 0
    EVE_STAGE = stage if not force else None
    DT_PREVIEW = {"strats": {}}

    def _mcpre():
        try:   # 網站用：連跌開低名單（順序同 margincall_pre.card：分數上限高→低、🅰 先、跌幅）
            import margincall_pre
            import strat_score as SS_
            mc = margincall_pre._load(margincall_pre.OUT, {}) or {}
            if mc.get("next") == today and mc.get("ready"):
                ctx_ = SS_.Ctx(today)
                cs = [dict(z) for z in mc.get("cand") or []]
                for z in cs:
                    z["_score"] = SS_.score("mcpre", z["code"], ctx_)
                cs.sort(key=lambda z: (-(z.get("_score") or {}).get("hi", 0), z["tier"] != "A", z["drop3"]))
                _pv("mcpre", [z for z in cs if (z["_score"] or {}).get("status") != "no"], [z for z in cs if (z["_score"] or {}).get("status") == "no"])
        except Exception as e:  # noqa: BLE001
            print(f"連跌開低預覽資料失敗：{e}")
        try:   # 連跌後開低搶反彈（開盤前掛單版，試行）：前一晚給名單、明早開盤前掛限價（scripts/margincall_pre.py）
            import margincall_pre
            mc = margincall_pre._load(margincall_pre.OUT, {}) or {}
            if mc.get("next") == today or force:
                margincall_pre.alert(dry)
            else:
                print(f"連跌開低名單是 {mc.get('next')} 的，不是 {today}，不發")
        except Exception as e:  # noqa: BLE001
            print(f"連跌開低名單推播失敗：{e}")
    # 發送順序＝strat_ev.json 的 order.daytrade（2026-12-17 起）：連跌開低、85g 那則（漲停隔日黑K／力竭／空族群弱勢／85g）、高當沖比；族群點火是波段，放最後
    def _mcpre_k():
        global EVE_KEY
        EVE_KEY = "mcpre"
        try:
            _mcpre()
        finally:
            EVE_KEY = None
    sends = {"mcpre": _mcpre_k, "g85": lambda: g85_alert(dry, eve=True), "dtFade": lambda: turnover_alert(dry, eve=True)}
    if EVE_STAGE == "draft" or "dtFade" in DROPPED_DT:
        sends.pop("dtFade")   # 高當沖比要等當沖量，定案版才發
    grp = {"mcpre": ["mcpre"], "g85": ["luLock", "exhaust", "gWeak", "g85"], "dtFade": ["dtFade"]}   # 一則訊息裡最前面的策略決定這則的位置
    o = _dt_order()
    try:
        for k in sorted(sends, key=lambda k: min(o.index(x) if x in o else len(o) for x in grp[k])):
            sends[k]()
        if not draft or force:   # 族群點火（波段）只發一次：初版發；沒有初版時跟定案一起發
            theme_ignite_alert(dry, force=force)
    finally:
        EVE_STAGE = None
    sig = {k: [r["code"] for r in v if not r.get("belowThreshold")] for k, v in DT_PREVIEW["strats"].items()}
    if not dry:
        _dt_preview_write(last, today, now, DT_PREVIEW, stage)
    DT_PREVIEW = None
    if not dry and not force:
        if stage == "draft":
            state["draft"][today] = {"at": now.strftime("%H:%M"), "sig": sig, "lu": lu_ok}
            state["draft"] = {k: v for k, v in state["draft"].items() if k >= (now.date() - timedelta(days=14)).isoformat()}
        else:
            state["sent"] = sorted(set(state["sent"]) | {today})[-60:]
        _dt_eve_save(state)
    return 0


def _dt_eve_save(state: dict):
    DT_EVE_STATE.parent.mkdir(parents=True, exist_ok=True)
    DT_EVE_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")


def _mcpre_preview(today: str):
    """定案比對用：連跌開低名單（同 dt_eve_alert 的 _mcpre 排序），只記進 DT_PREVIEW、不發"""
    try:
        import margincall_pre
        import strat_score as SS_
        mc = margincall_pre._load(margincall_pre.OUT, {}) or {}
        if mc.get("next") == today and mc.get("ready"):
            ctx_ = SS_.Ctx(today)
            cs = [dict(z) for z in mc.get("cand") or []]
            for z in cs:
                z["_score"] = SS_.score("mcpre", z["code"], ctx_)
            cs.sort(key=lambda z: (-(z.get("_score") or {}).get("hi", 0), z["tier"] != "A", z["drop3"]))
            _pv("mcpre", [z for z in cs if (z["_score"] or {}).get("status") != "no"], [z for z in cs if (z["_score"] or {}).get("status") == "no"])
    except Exception as e:  # noqa: BLE001
        print(f"連跌開低預覽資料失敗：{e}")


DT_EVE_NAMES = {"g85": "85g 開高走低", "gWeak": "空族群弱勢", "exhaust": "散戶擁擠力竭反轉", "luLock": "漲停隔日黑K", "dtFade": "高當沖比", "mcpre": "連跌開低"}


def _dt_eve_diff(old: dict, new: dict) -> list[str]:
    """初版 vs 定案：每個策略新增／拿掉的代號（拿掉多半是暫停先賣後買或分數變動）；沒有差異回傳空 list"""
    nm = {}
    for f in ("85g.json", "group_weak.json", "exhaust.json"):
        for c in (load(f, {}) or {}).get("cand") or []:
            nm[c.get("code")] = c.get("name")
    for c in (load("turnover.json", {}) or {}).get("today") or []:
        nm.setdefault(c.get("code"), c.get("name"))
    out = []
    for k in sorted(set(old) | set(new), key=lambda k: list(DT_EVE_NAMES).index(k) if k in DT_EVE_NAMES else 99):
        a, b = old.get(k) or [], new.get(k) or []
        add, rm = [c for c in b if c not in a], [c for c in a if c not in b]
        if not add and not rm:
            continue
        name = lambda cs: "、".join(f"{nm.get(c) or ''}{c}" for c in cs)  # noqa: E731
        out.append(f"{DT_EVE_NAMES.get(k, k)}：" + "；".join(x for x in (f"新增 {name(add)}" if add else "", f"拿掉 {name(rm)}（暫停先賣後買或分數變動）" if rm else "") if x))
    return out


def _dt_preview_write(last: str, today: str, now, pv: dict | None, stage: str = "final"):
    """網站用 data/strategy/dt_preview.json；pv=None（定案沒變動）只更新時間與 stage"""
    path = ROOT / "data" / "strategy" / "dt_preview.json"
    try:
        if pv is None:
            doc = json.loads(path.read_text(encoding="utf-8"))
            if doc.get("next") != today:
                return
            doc.update({"updatedAt": now.isoformat(timespec="minutes"), "stage": "final"})
        else:
            o = _dt_order()
            doc = {"asof": last, "next": today, "updatedAt": now.isoformat(timespec="minutes"), "order": o,
                   "stage": stage,
                   "note": "當沖明日預覽的候選（順序同 Telegram 推播；strats 依 order 排＝策略總表夏普高→低（2026-12-29 起），各策略內依因子分數）。belowThreshold＝分數低於門檻、推播沒列；"
                           "ev＝研究的預期每筆報酬 %（扣成本，data/research/strat_ev.json）；stage＝draft 初版（還沒剔除暫停先賣後買、沒有高當沖比與散戶擁擠）／final 定案；"
                           "明早 08:30 正式版會依美股與最新公告更新",
                   "strats": {k: pv["strats"][k] for k in _by_order(pv["strats"])}}
        try:   # 試行：股性黑K、弱勢股急漲（scripts/blackk2_live.py；網站讀 strats.blackbody／weakpop）
            bk = json.loads((ROOT / "data" / "strategy" / "blackk2_live.json").read_text(encoding="utf-8"))
            if bk.get("next") == today:
                for k in ("blackbody",):   # 弱勢股急漲 12-27 使用者取消（停推播，紀錄照留），不列進預覽
                    doc["strats"][k] = (bk.get("cand") or {}).get(k, {}).get("list") or []
        except (OSError, ValueError):
            pass
        try:   # 融券最後回補日隔天放空（scripts/covernext_live.py）
            cn = json.loads((ROOT / "data" / "strategy" / "covernext_live.json").read_text(encoding="utf-8"))
            if cn.get("next") == today:
                doc["strats"]["covernext"] = [{**x, "score": None, "ev": None, "belowThreshold": False,
                                               "scoreWhy": f"{x['why']}・20 日均成交 {x['valYi']:g} 億（照成交大小排，沒有分數）"} for x in cn["cand"]]
        except (OSError, ValueError, KeyError):
            pass
        doc["strats"] = {k: doc["strats"][k] for k in _by_order(doc["strats"])}   # 股性黑K、融券回補也照夏普排進去
        doc["order"] = _dt_order()
        doc["sharpe"] = {k: dt_sharpe().get(k) for k in doc["strats"]}   # 策略總表的夏普；null＝不知道
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"明日預覽資料：{path}（{doc.get('stage')}；{', '.join(f'{k} {len(v)}' for k, v in doc['strats'].items())}）")
    except Exception as e:  # noqa: BLE001
        print(f"明日預覽資料寫入失敗：{e}")


EU_SOX = 1.0   # 狂歡開盤預告：前一晚費半漲 ≥ 1%（docs/research/dt_euphoria.md 優化點 4）


def euphoria_hint(m, ctx) -> bool:
    """08:30 當沖推播加一行「今天可能狂歡開盤」：前一晚費半 ≥ 1%（size_signal 08:25 算的美股收盤）。
    前一晚 21:00 的明日預覽時美股還沒開盤、費半不知道，所以放在 08:30。夜盤台指「大漲」研究沒給門檻，只附上當參考"""
    sox = None if ctx is None or getattr(ctx, "sox", None) is None else ctx.sox * 100
    if sox is None or sox < EU_SOX:
        return False
    nf = None
    try:
        nf = night_futures()
    except Exception as e:  # noqa: BLE001
        print(f"夜盤抓不到：{e}")
    ref = "" if not nf or nf.get("rate") is None else f"；夜盤台指 {nf['rate']:+.2f}%（參考）"
    m.line(f"🔥 今天可能狂歡開盤：前一晚費半 {sox:+.2f}%（≥ {EU_SOX:g}%）{ref}。08:58:40 試撮確認（前 200 大開高 ≥ 2% 的比例 ≥ 30%、市場分數 ≥ 0）"
           "才推放空名單；沒推就是沒訊號", color="#DC2626", bold=True)
    return True


def g85_alert(dry: bool, force: bool = False, eve: bool = False) -> int:
    """85g 當沖標的（週一到五 08:30）：前一交易日成交金額前 N 名、當天漲停或近 5 日大漲的熱門股，今天開盤落在開高區間就是先賣後買的候選
    （N、5 日漲幅、開高區間由 daytrade_lab.py 每週調整，讀 85g.json 的 rule）；暫停先賣後買、處置中的不列。每個交易日一次"""
    now = datetime.now(TPE_TZ)
    today = now.date()
    if eve:   # 前一晚預覽：用 85g.json 的「下一個交易日」當今天；不檢查時間、不記錄已發送（dt_eve_alert 負責）
        today = date.fromisoformat((load("85g.json", {}) or {}).get("next") or today.isoformat())
        force = False
    elif not force and (today.weekday() >= 5 or today.isoformat() in _holidays()):
        print("今天休市，不發 85g 標的")
        return 0
    try:
        state = json.loads(G85_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if today.isoformat() in state["sent"] and not force and not eve:
        print("今天的 85g 標的已發過")
        return 0
    # 2026-12-21：GitHub 排隊 42 分鐘，09:07 才執行 → 整份被丟掉。改成 13:30 前照發、標「⏰ 補發…不要追」
    late = now.hour >= 9 and not force and not eve
    if late and (now.hour, now.minute) >= (13, 30):
        print("已經收盤，不發 85g 標的")
        return 0
    g = load("85g.json", {}) or {}
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    asof = g.get("asof") or ""
    ru = g.get("rule") or {}
    lo, hi = (ru.get("gap") or [0, 4])
    cand = sorted((c for c in g.get("cand", []) if not c.get("noShort") and not c.get("disposed")), key=lambda c: c.get("rank") or 999)
    blocked = [c for c in g.get("cand", []) if c.get("noShort")]
    disposed = [c for c in g.get("cand", []) if c.get("disposed") and not c.get("noShort")]
    stale = asof and asof != prev_trading_day(today).isoformat()
    stg = {"draft": "【明日預覽・初版】", "final": "【明日預覽・定案】"}.get(EVE_STAGE or "", "【明日預覽】")
    if eve and EVE_ONLY == {"luLock"}:
        stg = "【明日預覽・補】漲停隔日黑K（分點到齊）"
    m = Msg((stg if eve else "【預覽】" if force else "") + ("" if eve and EVE_ONLY else "🎯 黑K標的"), f"{md(today.isoformat())}（週{WEEK[today.weekday()]}）・依 {md(asof) if asof else '—'} 收盤",
            accent="#D97706", url=f"{SITE}/85g/", button="開啟 85g 策略")
    if late:
        m.line(f"⏰ 補發：排程延遲到 {now:%H:%M} 才執行，已過放空時間（09:01／09:05），不要追；僅供盤中參考", color="#DC2626")
    if stale:
        m.line(f"⚠️ 資料停在 {md(asof)}，昨天的收盤資料還沒抓到，名單僅供參考", color="#D97706")
    if eve and EVE_STAGE == "draft" and not EVE_ONLY:
        m.line("初版：還沒剔除暫停先賣後買；散戶擁擠力竭、高當沖比要等證交所／櫃買的當沖量（晚上才公布），到了發定案版（沒變動只發一行）", color="#D97706", bold=True)
    if eve:
        m.line("前一晚預覽：大小型股過濾要等今晚美股收盤，明早 08:30 正式版會更新；暫停先賣後買、處置以今晚公告為準", color=FLAT)
    else:
        size_section(m, today.isoformat(), "g85")
    skipped = [c for c in cand if c.get("skip")]
    cand = sorted((c for c in cand if not c.get("skip")), key=lambda c: (not c.get("star"), c.get("rank") or 999))
    SS, ctx = _scorer(today.isoformat())
    if not eve:
        euphoria_hint(m, ctx)
    cand, low = _rank(SS, ctx, "g85", cand)   # 順位＝舊因子分數高→低（同分先 ★、再看成交排名）；2026-12-28 起不用舊分數篩，09:01 用進場分數
    old8, every = cand[:8], [*cand, *low]     # old8＝舊規則名單（只給新舊並排紀錄用）；every＝09:01 要算進場分數的全部候選
    try:   # 2026-12-29 使用者：進場分數過不了門檻的不列（前一晚就確定「怎麼開都過不了」的；紀錄和 09:01 的判斷照用全部）
        import entry_score
        no = entry_score.excluded("g85", today.isoformat())
    except Exception as e:  # noqa: BLE001
        print(f"進場分數讀不到，不排除：{e}")
        no = set()
    cand, low = [c for c in every if c["code"] not in no], [c for c in every if c["code"] in no]
    if eve:
        _pv("g85", cand, low)
    nstar = sum(1 for c in cand if c.get("star"))
    blocks: dict[str, list] = {}   # 各策略一段，最後照 strat_ev.json 的 order.daytrade 排（2026-12-17 起）

    def _cut(key: str, start: int):
        blocks.setdefault(key, []).extend(m.items[start:])
        del m.items[start:]
    b0 = len(m.items)
    m.section("85g 當沖標的（開高走低）", f"候選 {len(cand)} 檔（★ {nstar}）")
    if low:
        m.line(f"已排除 {len(low)} 檔：不管今天怎麼開，進場分數都不到門檻（前一天大盤漲多時常這樣）", color=FLAT)
    if (hn := half_note("g85")):
        m.line(hn, color="#D97706", bold=True)
    m.line(f"✅ 進場條件：開盤價在開高 {lo:g}～{hi:g}%，而且進場分數在前一半（前一天大盤越弱、個股開得越高，分數越高）→ 09:05 放空、最晚 09:07，照分數高到低最多 7 檔；放空前已碰到停損價不做；"
           f"停損昨收 +{DT_STOP:g}%；收盤回補", bold=True)
    m.line("⏱ 2026-12-28 起加進場分數：開盤後才算得出來，09:01 會推定案，下面的先當候選（研究 docs/research/dtentry.md：2024 起夏普 0.29 → 1.39，照真實滑價約 1.19）", color=INK)
    m.line(f"🔧 2026-12-19 起選股收緊：離 20 日線 < {(g.get('rule') or {}).get('extMax', 15):g}%（原 < 20%；研究 docs/research/g85_best.md：DD −12.4% → −9.8%、勝率略升、夏普差不多，筆數少約 25%）", color=INK)
    m.line("下面的順序是舊的因子分數（同分先 ★），只供參考；做哪幾檔看 09:01 的定案。★＝昨天量縮或昨天漲 7～9.5%", color=INK)
    G85_MAX = 8   # 列前 8 檔；其餘收成一行
    rest, cand = cand[G85_MAX:], cand[:G85_MAX]
    for c in cand:
        lim = "漲停" if (c.get("chg") or 0) >= 9.5 else f"{c['chg']:+.1f}%"
        m.plan(c["name"], c["code"], "空（當沖）", "09:05（看 09:01 定案）", f"限價掛當下成交價（開盤在 {c['lo']:g}～{c['hi']:g} 才做）",
               "收盤", "收盤回補", f"{_tick_floor(c['close'] * (1 + DT_STOP / 100)):g}（昨收 {c['close']:g} +{DT_STOP:g}%）",
               score=_scev("g85", c), why=_join((f"★ {c['starWhy']}" if c.get("star") else ""), f"昨 {lim}", _scwhy(c)), color="#D97706", star=bool(c.get("star")))
    if not cand:
        m.line("0 檔：昨天的熱門股篩完沒有候選，今天不做" if not low else "0 檔：候選的進場分數都不到門檻，今天不做", color=FLAT)
    if rest:
        m.note(f"其他符合條件 {len(rest)} 檔（順位較後）：" + "、".join(f"{c['name']}" for c in rest[:15]) + ("…" if len(rest) > 15 else ""))
    if skipped:
        n_lim = sum(1 for c in skipped if "漲停" in c["skip"])
        m.note(f"已排除 {len(skipped)} 檔（回測較差）：昨漲停 {n_lim} 檔（隔天開高常續強）、離月線 ≥ {(g.get('rule') or {}).get('extMax', 15):g}% {len(skipped) - n_lim} 檔："
               + "、".join(c["name"] for c in skipped[:12]) + ("…" if len(skipped) > 12 else ""))
    if blocked:
        m.note("暫停先賣後買（不能現股當沖放空）：" + "、".join(f"{c['name']}" for c in blocked[:6]))
    if disposed:
        m.note("處置中（分盤撮合、可能要預收款券，不列）：" + "、".join(f"{c['name']}" for c in disposed[:6]))
    _cut("g85", b0)
    b0 = len(m.items)
    gw = load("group_weak.json", {}) or {}
    gwc = (gw.get("cand") or []) if gw.get("next") == today.isoformat() else []   # 2026-12-12 修：原本 a or b if c else d 會用到舊名單
    gwc, gw_low = _rank(SS, ctx, "gWeak", gwc)
    if eve and gw.get("next") == today.isoformat():
        _pv("gWeak", gwc, gw_low)
    if gwc or gw_low:
        m.section("空族群弱勢（另一個策略）", f"{len(gwc)} 檔" + (f"・低分不推 {len(gw_low)}" if gw_low else ""))
        gp = (load_data("strategy/daytrade_params.json", {}) or {}).get("current", {}).get("gWeak") or {}
        gmin, gmax = gp.get("gapMin", 0.0), gp.get("gapMax", 99.0)
        m.line(f"✅ 進場條件：開盤 ≥ 昨收{'' if not gmin else f' {gmin:+g}%'}（開平以上）" + ("" if gmax >= 99 else f"、< {gmax:+g}%") +
               f" → 09:20 市價放空（2026-12-19 起，不在開盤空）；不要昨天收盤先空；放空前已碰到停損價不做；停損昨收 +{DT_STOP:g}%；收盤回補", bold=True)
        m.line("⏱ 研究 docs/research/dt_besttime.md：09:20 放空夏普 1.41、DD −8.1%；09:05 放空 1.06／−16.6%", color=INK)
        for c in gwc:
            top = f"；試撮 > {_tick_floor(c['close'] * (1 + gmax / 100)):g} 刪單" if gmax < 99 else ""
            m.plan(c["name"], c["code"], "空（當沖）", "09:20", f"市價賣（開盤 ≥ {_tick_ceil(c['close'] * (1 + gmin / 100)):g} 才做{top.replace('試撮 >', '開盤 >').replace('刪單', '不做')}）",
                   "13:25 前", "市價回補", f"{c['stop']:g}（昨收 {c['close']:g} +{DT_STOP:g}%）", score=_scev("gWeak", c),
                   why=_join(f"{c['group']}：{c['leaderName']} 漲停帶動、昨 +{c['ret']:.1f}%", _scwhy(c)), color="#7C3AED")
        if not gwc:
            m.line("候選的分數都低於門檻，今天不做", color=FLAT)
        _low_note(m, SS, "gWeak", gw_low)
        m.note("回測 2012 起：隔天開平～+3% 放空、收盤補，每筆 +0.41%、勝率 62%、夏普 1.72（統一口徑）；開高 ≥ 3% 不做；昨天收盤就空會被今天開盤軋，要等開盤")
    elif gw.get("next") == today.isoformat():   # 0 檔也寫出來（2026-12-14 起，免得看起來像沒推）
        gr = gw.get("rule") or {}
        lo_, hi_ = (gr.get("ret") or [2, 9])[:2]
        m.section("空族群弱勢（另一個策略）", "0 檔")
        m.line(f"沒有符合條件的股票（族群龍頭收盤漲停、同族群跟漲 {lo_:g}～{hi_:g}%、和龍頭相關 ≥ {gr.get('corr', 0.4):g}、"
               f"成交 ≥ {(gr.get('minVal') or 5e7) / 1e8:g} 億）→ 不做", color=FLAT)
    _cut("gWeak", b0)
    b0 = len(m.items)
    ex = load("exhaust.json", {}) or {}
    exc = (ex.get("cand") or []) if ex.get("next") == today.isoformat() else []
    exc, ex_low = _rank(SS, ctx, "exhaust", exc)   # 低於門檻的盤中也不盯（exhaust_live.py 同一套評分）
    if eve and ex.get("next") == today.isoformat():
        _pv("exhaust", exc, ex_low)
    if exc or ex_low:
        bt = (ex.get("backtest") or {}).get("all") or {}
        m.section("散戶擁擠＋力竭反轉（盤中訊號才空）", f"監看 {len(exc)} 檔" + (f"・低分不盯 {len(ex_low)}" if ex_low else ""))
        m.line("🔧 2026-12-20 起只推散戶擁擠（藍燈）；高週轉（白燈）回測較差（DD −26.7% vs −13.0%，docs/research/exhaust_ab.md），不推、盤中不盯", color=INK)
        m.line("✅ 進場條件：開高 < 3%；09:45 前拉高 ≥ 2%、最高在 +3～+9% 之後，"
               "第一根 5 分 K 收盤跌破前一根低點 → 空（Telegram 即時推）；停損昨收 +7.5%；13:25 前回補", bold=True)
        EX_MAX = 8   # 盤中才觸發的監看名單：只列分數最高的 8 檔（系統會自動盯全部合格的）
        ex_rest = exc[EX_MAX:]
        for c in exc[:EX_MAX]:
            tag = "散戶擁擠" if c.get("tier") == "A" else "高週轉"
            m.plan(c["name"], c["code"], "空（當沖）", "09:10～09:45 盤中訊號", f"訊號後市價（開盤 ≥ {c.get('gapMax', c['hiLo']):g} 不做）", "13:25 前", "市價回補",
                   f"{c['stopCap']:g}（昨收 {c['close']:g} +7.5%）", score=_scev("exhaust", c),
                   why=_join(f"{tag}・週轉第 {c['rank']} 名", f"最高要到 {c['hiLo']:g}～{c['hiHi']:g}", _scwhy(c)),
                   color="#0891B2" if c.get("tier") == "A" else "#64748B")
        if ex_rest:
            m.note(f"其他 {len(ex_rest)} 檔（系統一樣會盤中偵測、有訊號才推）：" + "、".join(c["name"] for c in ex_rest[:20]) + ("…" if len(ex_rest) > 20 else ""))
        if not exc:
            m.line("候選的分數都低於門檻，今天不盯", color=FLAT)
        _low_note(m, SS, "exhaust", ex_low)
        m.note("不要開盤就空（2025/6 起開盤空已不賺）。開高 ≥ 3% 不做；09:45 前開盤後拉高 ≥ 2%、最高在 +3%～+9%，"
               "之後第一根 5 分 K 收盤跌破前一根 5 分 K 最低 → 放空（盤中會即時推 Telegram）；停損昨收 +7.5%、13:25 前回補。"
               + (f"1 分 K 回測（2020/3 起）每筆 {bt['avg']:+.2f}%、勝率 {bt['win']}%、{bt['n']} 筆" if bt else ""))
    elif eve and EVE_STAGE == "draft":   # 初版：散戶擁擠要當沖比，當沖量還沒公布
        m.section("散戶擁擠＋力竭反轉（盤中訊號才空）", "等當沖量")
        m.line("要用今天的當沖比判斷散戶擁擠，證交所／櫃買當沖量還沒公布 → 定案版補上", color=FLAT)
    elif ex.get("next") == today.isoformat():   # 0 檔也寫出來（2026-12-14 起）
        m.section("散戶擁擠＋力竭反轉（盤中訊號才空）", "監看 0 檔")
        m.line("沒有符合條件的候選 → 盤中不盯", color=FLAT)
    _cut("exhaust", b0)
    b0 = len(m.items)
    lu = load_data("strategy/limitup_lock.json", {}) or {}
    luc = (lu.get("cand") or []) if lu.get("next") == today.isoformat() and lu.get("ready") else []
    if luc:
        luc, _ = _rank(SS, ctx, "luLock", luc)   # 只排序（低分組也還賺，不設門檻）
        if eve:
            _pv("luLock", luc)
        lp = lu.get("params") or {}
        bt = lu.get("backtest") or {}
        m.section("漲停隔日黑K（一家主鎖，開盤才判斷）", f"{len(luc)} 檔")
        m.line(f"✅ 進場條件：開盤在昨收 +{lp.get('gapMin', 2):g}～+{min(lp.get('gapMax', 7.5), 7.5):g}% → 09:01 市價放空、最晚 09:03（不掛開盤單）；開太低、開太高不做；"
               "放空前已碰到停損價不做；停損昨收 +7.5%；13:25 前回補（09:01 Telegram 推今日標的與 A／B／C 分級）", bold=True)
        m.line("⏱ 2026-12-28 起提早到 09:01（研究 docs/research/dtentry.md：2024 起夏普 2.50 → 2.69；照真實滑價 2.39 → 2.50）；09:00:45 會推定案", color=INK)
        m.line("★＝籌碼集中分數（前 5 大佔買超 ≥ 90%、主要買超 ≤ 5 家、週轉 < 5%、成交 < 10 億，各 1 分）≥ 3。"
               "09:01 依實際開盤分級：🅰 集中分 ≥3＋開 2～4%＝最推薦（勝率 63%、停損率 30%、最多連虧 4）；開 4～7.5% 平均較高但勝率掉到 5 成", color=INK)
        for c in luc:
            sc = c.get("score") or 0
            m.plan(("★★ " if sc >= 4 else "★ " if sc >= 3 else "") + c["name"], c["code"], "空（當沖）", "09:01（最晚 09:03）",
                   f"市價賣（開盤在 {c['openLo']:g}～{c['openHi']:g} 才做）", "13:25 前", "市價回補", f"{c.get('stop', c['limitNext']):g}（昨收 {c['close']:g} +7.5%）",
                   score=_scev("luLock", c), why=_join(("⚠️ 融券多、軋空風險（降 C）" if c.get("squeeze") else ""), f"集中分 {sc}（{c.get('scoreWhy') or '—'}）",
                                           f"主鎖 {c['main']} 佔買超 {c['top1'] * 100:.0f}%", _scwhy(c)), color="#16A34A")
        if SS:
            m.note(SS.short_text("luLock"))
        m.note("鎖漲停的買盤集中在一個買方（凱基台北、統一總等 9 個隔日沖分點視為同一人），隔天常開高出貨。09:01 依實際開盤推「今日標的」（Telegram）；"
               f"回測 2022 起每筆淨 {bt.get('net', 1.06):+.2f}%、勝率約 {bt.get('win', 48)}%；主鎖是外資的不列（多半續強）")
    elif lu.get("next") == today.isoformat():
        # 0 檔也要寫出來、講原因（2026-12-14：連兩天 0 檔整段不見，使用者以為不推了）
        th = (lu.get("params") or {}).get("top1", 0.6)
        locked = lu.get("locked") or []   # 已按主鎖佔比由高到低排
        best = next((c for c in locked if not c.get("foreign")), None)
        nfor = sum(1 for c in locked if c.get("foreign") and (c.get("top1") or 0) >= th)
        a0 = lu.get("asof") or ""
        day0 = f"{int(a0[5:7])}/{int(a0[8:10])} " if len(a0) == 10 else ""
        m.section("漲停隔日黑K（一家主鎖）", "0 檔")
        if not lu.get("ready"):
            m.line(f"分點資料還沒到齊（缺 {len(lu.get('missing') or [])} 檔），晚一點會再更新", color=FLAT)
        elif not locked:
            m.line(f"{day0}沒有收盤鎖漲停的股票 → 不做", color=FLAT)
        else:
            m.line(f"{day0}收盤鎖漲停 {lu.get('nLocked', len(locked))} 檔，沒有一家主鎖佔買超 ≥ {th * 100:.0f}% 的"
                   + (f"（最高：{best['name']} {best['main']} {best['top1'] * 100:.0f}%）" if best else "")
                   + (f"；外資主鎖 {nfor} 檔照規則不列" if nfor else "") + " → 不做", color=FLAT)
    _cut("luLock", b0)
    b0 = len(m.items)
    m.section("85g 打法")
    m.line(f"① 08:30～09:00 在區間下緣（開高 {lo:g}%，上面「掛賣區間」左邊的價格）掛限價賣：開低於它不會成交；開更高會以開盤價成交", color=INK)
    m.line(f"   開在 +{hi:g}% 以上回測約打平（每筆 −0.2～0%），可以接受；試撮價接近漲停就刪單（開漲停 3/4 收盤鎖死，回補不到）", color=INK)
    m.line("② 開盤沒成交、但 09:00～10:00 衝進區間的，也可以分批賣；不追價、不加碼", color=INK)
    m.line("③ 12:00 後到收盤前在低檔分批買回", color=INK)
    m.line(f"④ 停損：漲到昨收 +{DT_STOP:g}% 就買回（上面每檔的「漲到 X 回補」），不要等鎖漲停（收盤鎖漲停會買不回來、有券差）", color=INK)
    sm = (g.get("summary") or {}).get("top3") or {}
    bt = next((x for x in (g.get("backtest") or {}).get("groups", []) if x["group"].startswith("A：")), None)
    if sm.get("n") or bt:
        parts = []
        if bt:
            parts.append(f"5 年回測 {bt['n']:,} 筆平均 {bt['avg']:+.2f}%、勝率 {bt['win']:.0f}%")
        if sm.get("n"):
            parts.append(f"近期每天最熱 3 檔 {sm['n']} 筆平均 {sm['avg']:+.2f}%、勝率 {sm['win']:.0f}%")
        m.note("；".join(parts) + "（開盤賣、收盤買回，未扣成本）")
    _cut("g85", b0)   # 85g 打法接在 85g 那段後面
    # 總覽（放最前面）：今天有哪些當沖策略、各幾檔、什麼時候進場
    summ = [("g85", "85g 開高走低", f"{len(cand) + len(rest)} 檔（★ {nstar}）", "開在區間＋進場分數前一半 → 09:05 放空")]
    if gwc:
        summ.append(("gWeak", "空族群弱勢", f"{len(gwc)} 檔", "開平以上 → 09:20 放空"))
    elif gw.get("next") == today.isoformat():
        summ.append(("gWeak", "空族群弱勢", "0 檔", f"候選 {len(gw_low)} 檔分數低於門檻、不推" if gw_low else "沒有符合條件的"))
    if exc:
        summ.append(("exhaust", "散戶擁擠力竭反轉", f"監看 {len(exc)} 檔", "盤中有訊號才推 Telegram"))
    elif eve and EVE_STAGE == "draft":
        summ.append(("exhaust", "散戶擁擠力竭反轉", "等當沖量", "定案版補上"))
    elif ex.get("next") == today.isoformat():
        summ.append(("exhaust", "散戶擁擠力竭反轉", "監看 0 檔", f"候選 {len(ex_low)} 檔分數低於門檻、不盯" if ex_low else "沒有符合條件的"))
    if luc:
        summ.append(("luLock", "漲停隔日黑K", f"{len(luc)} 檔", "09:01 依開盤推 A／B／C"))
    elif lu.get("next") == today.isoformat():
        summ.append(("luLock", "漲停隔日黑K", "0 檔", "沒有符合主鎖條件的（原因見下方）" if lu.get("ready") else "分點資料還沒到齊"))
    head_n = next((k for k, it in enumerate(m.items) if it[0] == "section"), len(m.items))
    o = _dt_order()
    summ.sort(key=lambda x: o.index(x[0]) if x[0] in o else len(o))
    block = [("section", "今日總覽", ""), *[("kv", a_, f"{b_}・{c_}", INK) for _k, a_, b_, c_ in summ],
             ("line", "停損一律昨收 +7.5%；策略順序＝策略總表的回測夏普高→低", FLAT, False)]
    if eve and EVE_STAGE == "draft" and "dtFade" not in DROPPED_DT:
        summ.append(("dtFade", "高當沖比開高走低", "等當沖量", "定案版另一則"))
        summ.sort(key=lambda x: o.index(x[0]) if x[0] in o else len(o))
    if eve and EVE_ONLY:   # 補發：只留指定策略的段落
        del m.items[head_n:]
        for k in _by_order(blocks):
            if k in EVE_ONLY:
                m.items.extend(blocks[k])
    else:
        m.items[head_n:head_n] = block
        for k in _by_order(blocks):
            m.items.extend(blocks[k])
    print(m.text())
    if dry:
        return 0
    if eve:
        if not send_telegram(m, split=True):
            print("（沒有設定任何推播管道，只印出內容）")
        return 0
    if not force:
        target = now.replace(hour=8, minute=30, second=0, microsecond=0)
        if now < target:
            import time
            print(f"等到 08:30 再發（{(target - now).total_seconds() / 60:.0f} 分鐘）")
            time.sleep((target - now).total_seconds())
    if not send_telegram(m, split=True):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        if not late:
            try:
                _dt_morning_save(today.isoformat(), "g85", [{"code": c["code"], "name": c["name"], "close": c["close"], "lo": c["lo"], "hi": c["hi"],
                                                             "stop": _tick_floor(c["close"] * (1 + DT_STOP / 100))} for c in old8])
                _dt_morning_save(today.isoformat(), "g85New", [{"code": c["code"], "name": c["name"], "close": c["close"], "lo": c["lo"], "hi": c["hi"],
                                                                "stop": _tick_floor(c["close"] * (1 + DT_STOP / 100))} for c in every])   # 新規則：全部候選，09:01 用進場分數挑
                _dt_morning_save(today.isoformat(), "gWeak", [{"code": c["code"], "name": c["name"], "close": c["close"], "gapMin": gmin, "gapMax": gmax,
                                                               "stop": c["stop"]} for c in gwc] if gwc else [])
            except Exception as e:  # noqa: BLE001
                print(f"當沖名單存檔失敗：{e}")
        state["sent"] = sorted(set(state["sent"]) | {today.isoformat()})[-60:]
        G85_STATE.parent.mkdir(parents=True, exist_ok=True)
        G85_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


EXDIV_STATE = ROOT / "data" / "notify" / "exdiv-alerted.json"


EXDAY_BT = ("回測 2022/3～2026/12（docs/research/dt_exday_v2.md，扣掉改抱 4 天的，成本用 0.23%）：夏普 1.37、每筆 +0.71%、勝率 59%、最大回撤 −6.6%，"
            "152 筆；舊條件同期 1.10、+0.43%、−10.7%。「符合一個就做」是看過歷史才定的，先小量試行（每天 1～2 口）")


def exday_cands(ex: dict) -> tuple[list, list]:
    """除息日當沖空（個股期）→（要做的, 因子不符合排除的）。條件與判斷在 build_exdiv.exday_judge：現金殖利率 3～20%、有個股期、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元，
    而且除息前 20 天漲 ≥ 4% 或總公司 30 天買超 ≥ 2%（2026-12-31 使用者決定）；殖利率高的前 10 檔；
    已經是「除權息黑K（空 4 天）」候選的不重複列；處置中的不列。現股做不了：除息前後停券，現股當沖暫停先賣後買
    （2026/6 起 207 筆有 205 筆在名單上，research_dt_exday.py）"""
    disp = {x["code"] for x in ((load_data("disposition.json", {}) or {}).get("data") or []) if (x.get("endDate") or "") >= (ex.get("next") or "")}
    out = sorted((u for u in ex.get("upcoming", []) if u.get("tomorrow") and u.get("dt") and not u.get("ok") and u["code"] not in disp), key=lambda u: -u["y"])
    return [u for u in out if u["dt"] == "yes"][:(ex.get("exday") or {}).get("top", 10)], [u for u in out if u["dt"] == "no"]


def exdiv_alert(dry: bool, force: bool = False) -> int:
    """除權息黑K：明天除息、符合條件（殖利率 ≥ 4%、日均成交 ≥ 5000 萬、總公司分點近 30 天淨買超 ≥ 2%）的放空候選，以及明天該回補的部位；沒有就不發"""
    ex = load("exdiv.json", {}) or {}
    asof, nxt = ex.get("asof"), ex.get("next")
    if asof != last_trading_day() and not force:
        print(f"除權息資料還沒更新（{asof}）")
        return 0
    try:
        state = json.loads(EXDIV_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if asof in state["sent"] and not force:
        print(f"{asof} 的除權息黑K已推過")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    cand = [u for u in ex.get("upcoming", []) if u["tomorrow"] and u["ok"]]
    nohq_bk = [u for u in ex.get("upcoming", []) if u["tomorrow"] and u.get("hqMissing")]   # 總公司分點沒抓到、無法判斷
    cover = [a for a in ex.get("active", []) if a.get("exit") == nxt and not a.get("low")]
    soon = [u for u in ex.get("upcoming", []) if u["ok"] and not u["tomorrow"]][:8]
    dtx, dtno = exday_cands(ex)   # 除息日當沖空（試行，docs/research/dt_exday_v2.md）
    if not cand and not cover and not dtx and not dtno and not nohq_bk and not force:
        print("明天沒有除息候選、也沒有要回補的部位")
        if not dry:
            state["sent"] = sorted(set(state["sent"]) | {asof})[-60:]
            EXDIV_STATE.parent.mkdir(parents=True, exist_ok=True)
            EXDIV_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
        return 0
    btd = ex.get("backtest") or {}
    bt = next((g for g in btd.get("hqGroups", []) if "總公司淨買 ≥" in g["group"] and "有個股期" in g["group"]), None) \
        or next((g for g in btd.get("groups", []) if "有個股期" in g["group"] and "4%" in g["group"]), None)
    m = Msg(("【預覽】" if force else "") + "📉 除權息黑K", f"{md(nxt)} 除息日開盤放空・持有 {ex.get('hold', 4)} 天", accent="#E5484D",
            url=f"{SITE}/exdiv/", button="開啟除權息黑K")
    SS, ctx = _scorer(nxt) if nxt else (None, None)
    weak = [u for u in cand if u.get("weakMkt")]   # 除息前一天加權跌 ≥ 1% → 全部不做（2026-12-13 使用者同意）
    cand, x_low = _rank(SS, ctx, "exdiv", sorted((u for u in cand if not u.get("weakMkt")), key=lambda u: -(u["y"] or 0)))
    hold = ex.get("hold", 4)
    m.section(f"{md(nxt)} 除息放空候選（空 {hold} 天）", f"{len(cand)} 檔" + (f"・低分不推 {len(x_low)}" if x_low else ""))
    if weak:
        m.line(f"今天加權跌 ≥ 1%，照規則不做，已排除 {len(weak)} 檔", color="#64748B")
    if cand:
        import build_margin
        out_day = build_margin.add_trading_days(Path(os.environ.get("JSS_DATA_DIR", ROOT / "data")), nxt, hold - 1, [])
        for u in cand:
            hq = f"總公司 30 日 {u['hq']:+.1f}%" if u.get("hq") is not None else ""
            m.plan(u["name"], u["code"], f"空（{hold} 天）", f"{md(nxt)} 09:00 開盤", "開盤市價（個股期；除息前停券，現股不能融券）",
                   f"{md(out_day)} 收盤（第 {hold} 天）", "收盤市價回補", "不設停損（回測不設）", score=_sc(u),
                   why=_join(f"現金股利 {u['cash']:g} 元・殖利率 {u['y']:.2f}%", hq, "有個股期" if u["sf"] else "⚠️ 無個股期：現股空不到（除息前停券，且平盤以下不能融券／借券賣出）", f"日均 {u['valYi']:g} 億", _scwhy(u)),
                   color="#D97706")
    else:
        m.line("明天沒有符合條件的除息股" + ("（或分數低於門檻）" if x_low else ""), color="#64748B")
    if nohq_bk:
        m.line(f"⚠️ {'、'.join(u['name'] for u in nohq_bk)}：殖利率、成交都符合，但總公司分點資料沒抓到（富邦分點網站連不上），"
               "沒辦法判斷，先不列、不要當成符合", color="#D97706")
    if SS and (cand or x_low):
        _low_note(m, SS, "exdiv", x_low)
    if cand:   # 2026-12-25 加：金管會 2026-11-23 起禁止平盤以下融券、借券賣出（轉載資料，沒查到解除公告）
        m.note("提醒：2026-11-23 起平盤以下不能融券、借券賣出；這個策略只用個股期貨空，個股期不受影響。沒有個股期的候選現股空不到")
    if dtno and not dtx:   # 0 檔也要寫原因
        m.section(f"{md(nxt)} 除息日當沖空（個股期・試行）", "0 檔")
    if dtx:
        m.section(f"{md(nxt)} 除息日當沖空（個股期・試行）", f"{len(dtx)} 檔")
        m.line("✅ 進場條件：除息日 09:00 股票開盤時用個股期貨空 1 口、13:25 前回補；殖利率 ≥ 3%、有個股期、20 日均成交 ≥ 5000 萬、股價 ≥ 10；"
               "而且除息前 20 天漲 ≥ 4%，或總公司分點 30 天買超 ≥ 2%（有人為股利先買，領完就走）；"
               "停損＝股票碰到除息參考價 +7.5%。現股做不了（除息日幾乎都暫停先賣後買）", bold=True)
        for u in dtx:
            ref = u["close"] - u["cash"]
            m.plan(u["name"], u["code"], "空（個股期當沖）", f"{md(nxt)} 09:00 股票開盤", "期貨市價空 1 口（股票試撮接近漲停不做）", "13:25 前", "期貨市價回補",
                   f"股票 {_tick_floor(ref * (1 + DT_STOP / 100)):g}（參考價約 {ref:.2f} +{DT_STOP:g}%）",
                   why=_join(f"殖利率 {u['y']:.2f}%（現金 {u['cash']:g} 元）", f"20 天漲 {u['r20']:+.1f}%" if u.get("r20") is not None else "",
                             f"總公司 30 日 {u['hq']:+.1f}%" if u.get("hq") is not None else "", f"日均 {u['valYi']:g} 億", "權息：參考價以券商為準" if "權" in (u.get("kind") or "") else ""),
                   color="#E5484D")
        m.note(EXDAY_BT)
    if dtno:
        nohq = [u["name"] for u in dtno if u.get("hq") is None]
        if len(dtno) > len(nohq):
            m.line(f"當沖空另有 {len(dtno) - len(nohq)} 檔除息前 20 天沒漲到 4%、總公司也沒買超 2%，照規則不做", color="#64748B")
        if nohq:
            m.line(f"⚠️ {'、'.join(nohq)}：沒漲到 4%，總公司買超資料沒抓到，沒辦法判斷，先不列", color="#D97706")
    if cover:
        m.section(f"⏰ {md(nxt)} 收盤回補", f"{len(cover)} 檔")
        m.cols("除息日", "目前損益")
        for a in cover:
            m.stock(a["name"], a["code"], md(a["date"]), f"{a['ret']:+.2f}%", color=sign_tone(a["ret"]))
    if soon:
        m.section("之後兩週的候選")
        for u in soon:
            m.stock(u["name"], u["code"], md(u["date"]), f"{u['y']:.2f}%", color="#D97706")
    if bt:
        m.note(f"回測（{bt['n']} 次，{bt['group']}）：放空 4 天平均 {bt['avg']:+.2f}%、勝率 {bt['win']:.0f}%，扣個股期成本 {bt['netFut']:+.2f}%")
    print(m.text())
    if not dry:
        if not send_telegram(m):
            print("（沒有設定任何推播管道，只印出內容）")
        if not force:
            state["sent"] = sorted(set(state["sent"]) | {asof})[-60:]
            EXDIV_STATE.parent.mkdir(parents=True, exist_ok=True)
            EXDIV_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


BROKER_STATE = ROOT / "data" / "notify" / "broker-sent.json"
BROKER_ALERT = ["富邦新店", "永豐內湖", "康和總公司", "元大松江", "凱基信義", "凱基松山", "凱基三多", "兆豐中壢", "台新西松"]
BROKER_MIN = 5e4  # 仟元＝5000 萬


def broker_alert(dry: bool, force: bool = False) -> int:
    """重點分點當日買賣超 ≥ 5000 萬的個股（週一到五 20:00）。資料來源 data/broker/<日期>.json（fetch_broker.py，金額單位仟元）；
    每個分點的買超、賣超各別列（ETF 和個股放在一起，ETF 會標出來），多個分點同時買／賣同一檔的另外標出"""
    now = datetime.now(TPE_TZ)
    today = now.date().isoformat()
    if not force and (now.weekday() >= 5 or today in _holidays()):
        print("今天休市，不發分點通知")
        return 0
    try:
        state = json.loads(BROKER_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if today in state["sent"] and not force:
        print("今天的分點通知已發過")
        return 0
    if now.hour * 60 + now.minute > 23 * 60 + 45 and not force:
        print("已經超過 23:45，不發分點通知")
        return 0
    files = sorted((ROOT / "data" / "broker").glob("20*.json"))
    doc = json.loads(files[-1].read_text(encoding="utf-8")) if files else {}
    day = doc.get("date")
    if day != today and not force:
        print(f"分點資料還沒有今天的（最新 {day}）")
        return 0
    br = doc.get("branches", {})
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    wl = set(watchlist())
    hits: dict[str, list] = {}  # 代號 → [(分點, 淨額億)]
    per = []
    for label in BROKER_ALERT:
        rows = br.get(label)
        if rows is None:
            per.append((label, None, None))
            continue
        b, sl = [], []
        for code, name, buy, sell, bq, sq in rows:
            if buy is None or sell is None:
                continue
            net = buy - sell
            if abs(net) < BROKER_MIN:
                continue
            lots = (bq or 0) - (sq or 0) if bq is not None and sq is not None else None
            px = (buy if net > 0 else sell) / ((bq if net > 0 else sq) or 0) if ((bq if net > 0 else sq) or 0) else None
            item = (code, name, net / 1e5, lots, px)
            (b if net > 0 else sl).append(item)
            hits.setdefault(code, []).append((label, net / 1e5, name))
        b.sort(key=lambda x: -x[2])
        sl.sort(key=lambda x: x[2])
        per.append((label, b, sl))
    n = sum(len(x[1] or []) + len(x[2] or []) for x in per)
    n_etf = sum(1 for x in per for it in (x[1] or []) + (x[2] or []) if it[0].startswith("0"))
    m = Msg(("【預覽】" if force else "") + "🏦 分點大額進出", f"{md(day or today)}・單一分點買賣超 ≥ 5000 萬・{n} 筆" + (f"（含 ETF {n_etf} 筆）" if n_etf else ""), accent="#0EA5E9",
            url=f"{SITE}/broker/", button="開啟分點追蹤")
    multi = {c: v for c, v in hits.items() if len(v) >= 2}
    if multi:
        m.section("多個分點同時進出", f"{len(multi)} 檔")
        for c, v in sorted(multi.items(), key=lambda kv: -abs(sum(x[1] for x in kv[1]))):
            tot = sum(x[1] for x in v)
            m.stock(v[0][2], c, f"{len(v)} 個分點", f"{tot:+.2f} 億", color=sign_tone(tot), star=c in wl,
                    sub=("ETF・" if c.startswith("0") else "") + "、".join(f"{x[0]} {x[1]:+.2f}" for x in v))
    for label, b, sl in per:
        if b is None:
            m.section(label)
            m.line("今天沒有資料", color=FLAT)
            continue
        if not b and not sl:
            continue
        m.section(label, f"買 {len(b)}・賣 {len(sl)}")
        m.cols("張數", "淨額")
        for code, name, net, lots, px in b + sl:
            sub = "・".join(x for x in ("ETF" if code.startswith("0") else "", f"均價約 {px:,.2f}" if px and px < 100 else f"均價約 {px:,.1f}" if px else "") if x)
            m.stock(name, code, f"{lots:+,.0f} 張" if lots is not None else "", f"{net:+.2f} 億", color=sign_tone(net), star=code in wl, sub=sub)
    quiet = [label for label, b, sl in per if b is not None and not b and not sl]
    if quiet:
        m.note("沒有 5000 萬以上進出：" + "、".join(quiet))
    if not n:
        m.line("今天這些分點都沒有單一個股或 ETF 買賣超 5000 萬以上", color=FLAT)
    m.note("淨額＝該分點當日買進金額 − 賣出金額（富邦／MoneyDJ 分點明細，各分點買、賣超前 50 名）；ETF 和個股一起列（ETF 進出可能含申購贖回或造市）；★＝自選股")
    print(m.text())
    if dry:
        return 0
    if not force:
        target = now.replace(hour=20, minute=0, second=0, microsecond=0)
        if now < target:
            import time
            print(f"等到 20:00 再發（{(target - now).total_seconds() / 60:.0f} 分鐘）")
            time.sleep((target - now).total_seconds())
    if not send(m):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state["sent"] = sorted(set(state["sent"]) | {today})[-60:]
        BROKER_STATE.parent.mkdir(parents=True, exist_ok=True)
        BROKER_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


ACTIVE_STATE = ROOT / "data" / "notify" / "active-sent.json"


TRUST_STATE = ROOT / "data" / "notify" / "trust-flow-sent.json"


def trust_flow_alert(dry: bool, force: bool = False) -> int:
    """投信買賣盤拆解（週一到五晚上，active-cost.yml 晚間總結一起跑；2026-12-16 使用者要求）：
    當天投信買賣超金額最大的股票，拆成主動式 ETF／被動式 ETF（持股增減）／其他投信資金（投信合計扣掉 ETF，推測是一般基金、全權委託、閉鎖型基金或沒公布的 ETF）。
    只發 Telegram；每天只發一次（data/notify/trust-flow-sent.json）"""
    import build_trust_flow
    now = datetime.now(TPE_TZ)
    today = now.date().isoformat()
    if not force and (now.weekday() >= 5 or today in _holidays()):
        print("今天休市，不發投信買賣盤")
        return 0
    try:
        sent = json.loads(TRUST_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sent = []
    if today in sent and not force:
        print("今天的投信買賣盤已發過")
        return 0
    tf = build_trust_flow.compute(ROOT / "data")
    if not tf or (tf["date"] != today and not force):
        print(f"投信買賣超還沒有今天的（最新 {tf['date'] if tf else '無'}）")
        return 0
    md = f"{int(tf['date'][5:7])}/{int(tf['date'][8:10])}"
    t = tf["totals"]
    m = Msg(("【預覽】" if force else "") + "🏦 投信買賣盤拆解", f"{md}・{tf['nEtf']}／{tf['nEtfTotal']} 檔 ETF 已公布持股", accent="#0EA5E9")
    m.line(f"投信普通股合計 {t['trust']:+,.1f} 億＝主動ETF {t['active']:+,.1f}＋被動ETF {t['passive']:+,.1f}＋其他基金 {t['other']:+,.1f}")

    def who(r):
        parts = [f"{w[0]} {w[1].replace('主動', '')} {w[2]:+,}" for w in r["who"][:2]]
        if abs(r["other"]) >= max(50, abs(r["trust"]) * 0.2):
            parts.append(f"其他基金 {r['other']:+,}")
        return "・".join(parts) or f"其他基金 {r['other']:+,}（ETF 沒動）"
    for key, title in (("sells", "投信賣壓最大"), ("buys", "投信買盤最大")):
        rows = tf[key]
        m.section(title, f"{len(rows)} 檔")
        if not rows:
            m.note("0 檔（沒有投信買賣超 ≥ 0.5 億的股票）")
            continue
        m.cols("投信張數", "金額")
        for r in rows:
            m.stock(r["name"], r["code"], f"{r['trust']:+,} 張", f"{r['amt']:+.1f} 億", color="#E5484D" if r["amt"] < 0 else "#16A34A", sub=who(r))
    late = tf["lateEtfs"]
    m.note("其他基金＝投信合計 − 有公布持股的 ETF 增減，推測是一般基金、全權委託、閉鎖型基金或還沒公布的 ETF（拆不開）；ETF 增減含配股等非交易變動；張數為張、金額用收盤價估"
           + (f"；還沒公布今天持股的 ETF {len(late)} 檔：{'、'.join(late[:12])}{'…' if len(late) > 12 else ''}" if late else ""))
    print(m.text())
    if dry:
        return 0
    if send_telegram(m) and not force:
        TRUST_STATE.parent.mkdir(parents=True, exist_ok=True)
        TRUST_STATE.write_text(json.dumps((sent + [today])[-60:], ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


HOLDERS_STATE = ROOT / "data" / "notify" / "holders-lens-sent.json"


def holders_lens_alert(dry: bool, force: bool = False) -> int:
    """籌碼透視鏡（集保股權分散表每週一次；2026-12-19 使用者要求「網頁＋推播」）：
    新的一週集保資料抓到後發：大戶週增／週減前 10、換手（續買／回頭車／下車／續賣）、上週名單的成績單。
    只發 Telegram；每個資料週只發一次（data/notify/holders-lens-sent.json）。這是籌碼觀察，不是交易訊號。"""
    import build_holders_lens
    try:
        sent = json.loads(HOLDERS_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sent = []
    lz = build_holders_lens.compute(ROOT / "data")
    if not lz:
        print("集保全市場資料不到 2 週")
        return 0
    wk = lz["week"]
    if wk in sent and not force:
        print(f"{wk} 的籌碼透視鏡已發過")
        return 0
    if not force and (date.today() - date.fromisoformat(wk)).days > 6:
        print(f"集保最新一週 {wk} 太舊，不發")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    m = Msg(("【預覽】" if force else "") + "🔍 籌碼透視鏡", f"集保 {md(wk)} vs {md(lz['prev'])}・{lz['nStocks']:,} 檔上市櫃",
            accent="#14B8A6", url=f"{SITE}/holders-lens/", button="開啟籌碼透視鏡")
    tg = lambda r: ("・" + "・".join(r["tags"])) if r["tags"] else ""  # noqa: E731
    chg = lambda v: "—" if v is None else f"{v:+.1f}%"  # noqa: E731
    for key, title in (("up", "大戶週增 前 10"), ("down", "大戶週減 前 10")):
        rows = lz[key]
        m.section(title, f"{len(rows)} 檔" if key == "down" else "")
        if not rows:
            m.note("0 檔（沒有大戶減少 ≥ 1pp 的股票）" if key == "down" else "0 檔")
            continue
        m.cols("大戶Δ／千張Δ", "本週漲跌")
        for r in rows[:10]:
            m.stock(r["name"], r["code"], f"{r['d400']:+.2f}／{r['d1000']:+.2f}", chg(r["chg"]), color=sign_tone(r["chg"]),
                    sub=f"散戶 {r['dRetail']:+.2f}pp・人數 {r['dPeople']:+,}{tg(r)}")
    m.section("大戶換手（本週大戶變動 ≥ 1pp）")
    for k, why in (("續買", "上週增、本週再增"), ("回頭車", "上週減、本週增"), ("下車", "上週增、本週減"), ("續賣", "上週減、本週再減")):
        g = lz["swap"][k]
        names = "、".join(x["name"] or x["code"] for x in g["rows"][:6]) or "0 檔"
        m.line(f"{k} {g['n']} 檔（{why}）：本週平均 {chg(g['avg'])}・{names}")
    cards = lz["cards"]
    if cards:
        c = cards[-1]
        s = lz["summary"]
        m.section("成績單：上週大戶買組 vs 賣組", f"{md(c['entry'])}開→{md(c['exit'])}收")
        m.kv("大戶買組（增前 50）", f"{chg(c['big'])}（上漲 {c['bigUp']}/{c['bigN']}）", color=sign_tone(c["big"]))
        m.kv("大戶賣組（減前 50）", f"{chg(c['small'])}（上漲 {c['smallUp']}/{c['smallN']}）", color=sign_tone(c["small"]))
        m.kv("加權（收→收）", chg(c["taiex"]), color=sign_tone(c["taiex"]))
        m.line(f"累計 {s['weeks']} 週：買組勝 {s['bigWins']} 週；平均買組 {chg(s['bigAvg'])}、賣組 {chg(s['smallAvg'])}、加權 {chg(s['taiexAvg'])}")
    m.note("大戶＝400 張以上、千張＝1000 張以上、散戶＝50 張以下，單位 pp（百分點）；已剔除 ETF、興櫃、新上市／停牌、股本異動（有分級資料時）。"
           "成績單＝下個交易日開盤買、下個資料日收盤算，等權、不含成本，樣本只有十來週，是觀察紀錄不是交易訊號。")
    print(m.text())
    if dry:
        return 0
    if send_telegram(m) and not force:
        HOLDERS_STATE.parent.mkdir(parents=True, exist_ok=True)
        HOLDERS_STATE.write_text(json.dumps((sent + [wk])[-60:], ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


IDEAS_STATE = ROOT / "data" / "notify" / "ideas-sent.json"
RESEARCH_DAILY_STATE = ROOT / "data" / "notify" / "research-daily-sent.json"


def research_daily_alert(dry: bool, force: bool = False) -> int:
    """🔬 每日研究（每天 08:00，2026-12-19 使用者要求）：讀 data/research/ideas/index.json（研究排程凌晨 02:17 產出）。
    最新一天是今天或昨天、還沒推過 → 推每個想法一行（判定照原字串、一句話結果）；沒有新的 → 推「今天每日研究沒有產出」和原因。
    推過的記在 data/notify/research-daily-sent.json（結果記日期、沒產出記 none:今天）；--preview 重推最新一天、不記錄"""
    now = datetime.now(TPE_TZ)
    today = now.date().isoformat()
    yday = (now.date() - timedelta(days=1)).isoformat()
    idx = load_data("research/ideas/index.json", {}) or {}
    days = idx.get("days") or []
    latest = days[0] if days else None
    try:
        sent = json.loads(RESEARCH_DAILY_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sent = []
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    if latest and (force or (latest.get("date") in (today, yday) and latest["date"] not in sent)):
        items = latest.get("items") or []
        m = Msg(("【預覽】" if force else "") + "🔬 每日研究", f"{md(latest['date'])}・{len(items)} 個想法", accent="#8B5CF6")
        for it in items:
            v = it.get("verdict") or "—"
            bad = "不建議" in v or "沒有現象" in v
            m.line(f"・{'【' + it['kind'] + '】' if it.get('kind') else ''}{it.get('idea', '')}：{v}", bold=not bad, color="#6B7280" if bad else INK)
            if it.get("summary"):
                m.line(f"　{it['summary']}", color=FLAT)
        if not items:
            m.line("索引裡這天沒有列任何想法", color=FLAT)
        docs = sorted({it["doc"] for it in items if it.get("doc")})
        if docs:
            m.note("完整報告：" + "、".join(docs))
        m.line("只是研究，不會自動上線；要上線都要你確認", color=FLAT)
        key = latest["date"]
    else:
        key = f"none:{today}"
        if key in sent and not force:
            print("今天已推過「沒有產出」")
            return 0
        if latest and latest.get("date") == today and today in sent:   # 今天的結果已經推過
            print(f"最新一天 {latest['date']} 已推過")
            return 0
        last = latest.get("date") if latest else None
        m = Msg(("【預覽】" if force else "") + "🔬 每日研究", f"{md(today)}・沒有產出", accent="#8B5CF6")
        m.line("今天每日研究沒有產出", bold=True)
        m.line(f"原因：凌晨 02:17 的研究排程沒有寫出新結果（排程失敗、用量額度用完或沒跑；排程本身的錯誤原因這裡看不到）。"
               f"研究索引最新一天是 {md(last) if last else '—'}", color=FLAT)
        m.line("只是研究，不會自動上線", color=FLAT)
    print(m.text())
    if dry:
        return 0
    if send_telegram(m) and not force:
        sent = sorted(set(sent) | {key})[-120:]
        RESEARCH_DAILY_STATE.parent.mkdir(parents=True, exist_ok=True)
        RESEARCH_DAILY_STATE.write_text(json.dumps(sent, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


def ideas_alert(dry: bool, force: bool = False) -> int:
    """每日策略想法（研究排程每天 02:17 跑，報告 docs/research/ideas/YYYYMMDD.md 合併進 main 後由 ideas-notify.yml 觸發）：
    發總表摘要到 Telegram（2026-12-16 使用者要求）。每份報告只發一次（記在 data/notify/ideas-sent.json）；--preview 重發最新一份"""
    import re
    docs = sorted(f for f in (ROOT / "docs" / "research" / "ideas").glob("20*.md") if re.fullmatch(r"\d{8}\.md", f.name))
    if not docs:
        print("沒有每日策略想法報告")
        return 0
    try:
        sent = json.loads(IDEAS_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sent = []
    todo = [docs[-1]] if force else [f for f in docs[-3:] if f.stem not in sent]   # 只看最近 3 份，避免第一次上線把舊報告全發一遍
    if not force and not sent:
        todo = [docs[-1]]
    if not todo:
        print("每日策略想法都發過了")
        return 0
    for f in todo:
        lines = f.read_text(encoding="utf-8").splitlines()
        title = lines[0].lstrip("# ").strip() if lines else f.stem
        rows, verdict, in_tbl = [], "", False
        for ln in lines:
            if ln.startswith("## 總表"):
                in_tbl = True
                continue
            if in_tbl and ln.startswith("| ") and not ln.startswith("| #") and not ln.startswith("|---"):
                c = [x.strip() for x in ln.strip().strip("|").split("|")]
                if len(c) >= 6:
                    rows.append(c)
            elif in_tbl and ln.startswith("一句話"):
                verdict = re.sub(r"\*\*", "", ln.split("：", 1)[-1]).strip()
            elif in_tbl and ln.startswith("## "):
                break
        m = Msg(("【預覽】" if force else "") + "🧪 每日策略想法", title.replace("每日策略想法", "").strip(), accent="#8B5CF6")
        if verdict:
            m.line("結論：" + verdict, bold=True)
        if rows:
            m.section("總表", f"{len(rows)} 個想法")
            m.cols("判定", "夏普／每筆")
            for c in rows:
                good = "不建議" not in c[3]
                m.stock(c[1], c[0], re.sub(r"\*\*", "", c[3]), f"{c[4]}｜{c[5].split('（')[0]}", color=None if good else "#6B7280",
                        sub=f"{c[2]}・最大回撤 {c[6] if len(c) > 6 else '—'}・年化 {c[7] if len(c) > 7 else '—'}")
        else:
            m.line("報告裡找不到總表，請看 repo 的報告檔")
        m.note(f"完整報告：docs/research/ideas/{f.name}。只是研究，沒有改任何線上規則、參數、推播；要上線都要你確認。")
        print(m.text())
        if dry:
            continue
        if send_telegram(m) and not force:
            sent.append(f.stem)
    if not dry and not force:
        IDEAS_STATE.parent.mkdir(parents=True, exist_ok=True)
        IDEAS_STATE.write_text(json.dumps(sorted(set(sent))[-60:], ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


def active_alert(dry: bool, force: bool = False) -> int:
    """主動 ETF 停損＋融資斷頭（週一到五，active-cost.yml 每晚 22:00 更新完成本後發）：
    新跌破 -40% 的部位、疑似停損賣出（DD ≤ -30% 又減碼／出清）、套牢最集中的個股、大盤融資維持率與低於 130% 的熱門股"""
    import tempfile
    import build_active_dd
    import build_margin
    now = datetime.now(TPE_TZ)
    today = now.date().isoformat()
    if not force and (now.weekday() >= 5 or today in _holidays()):
        print("今天休市，不發停損監控")
        return 0
    try:
        state = json.loads(ACTIVE_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": [], "below": None}
    if today in state["sent"] and not force:
        print("今天的停損監控已發過")
        return 0
    ad = build_active_dd.compute(ROOT / "data")
    if not ad:
        print("沒有主動 ETF 成本資料")
        return 0
    if ad["asof"] != today and not force:
        print(f"主動 ETF 持股還沒有今天的（最新 {ad['asof']}）")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    wl = set(watchlist())
    big = [r for r in ad["rows"] if r["dd"] <= ad["stop"] and r["lots"] >= 50]
    keys = {f"{r['etf']}:{r['code']}" for r in big}
    first = state.get("below") is None
    new = [r for r in big if f"{r['etf']}:{r['code']}" not in set(state.get("below") or [])]
    sells = [x for x in ad["sells"] if x["asof"] == ad["asof"]]
    m = Msg(("【預覽】" if force else "") + "✂️ 主動ETF停損＋融資斷頭",
            f"{md(ad['asof'])}・DD ≤ -40% {ad['count']['stop']} 個部位・-30～-40% {ad['count']['warn']} 個", accent="#F59E0B",
            url=f"{SITE}/active-stop/", button="開啟停損監控")
    if sells:
        m.section("疑似停損賣出", f"{len(sells)} 筆")
        m.cols("減碼", "DD")
        for x in sells[:12]:
            m.stock(x["name"], x["code"], "出清" if x["out"] else f"{x['c1']:+,} 張", f"{x['dd']:.0f}%", color="#E5484D" if x["dd"] <= -40 else "#D97706",
                    star=x["code"] in wl, sub=f"{x['etf']} {x['etfName']}" + {"續賣": "・明天可能續賣", "停手": "・可能停手"}.get(x.get("nextSell"), ""))
        if any(x.get("nextSell") for x in sells):
            m.note("可能續賣＝（這波連續減碼 ≥ 2 天或剩餘 ≥ 0.25 天成交量）且今天賣出 < 原本部位 50%。"
                   "回測：可能續賣組隔天續賣率 63%、該股隔天平均 −1.39%（扣大盤）；可能停手組 36%、−0.20%。只是參考判斷，樣本 215 筆，不是交易策略。")
    if new:
        m.section("首次列入：DD 已到 -40%" if first else "新跌破 -40%", f"{len(new)} 個部位")
        m.cols("持股", "DD")
        for r in sorted(new, key=lambda r: r["dd"])[:12]:
            m.stock(r["name"], r["code"], f"{r['lots']:,} 張", f"{r['dd']:.0f}%", color="#E5484D", star=r["code"] in wl,
                    sub=f"{r['etf']} {r['etfName']}・成本 {r['cost']:,.1f}" + (f"・{md(r['below'])} 跌破、期限 {md(r['due'])}" if r.get("below") else ""))
        if len(new) > 12:
            m.note(f"另有 {len(new) - 12} 個部位，請看網頁")
    # 停損期限快到：跌破 -40% 後第 5 個交易日（假設）落在今天起 5 個交易日內的部位，依期限排；附上近 5 天 ETF 實際增減（看有沒有真的在賣）
    soon_end = None
    try:
        import build_margin as _bm
        soon_end = _bm.add_trading_days(ROOT / "data", today, 5, [])
    except Exception:  # noqa: BLE001
        soon_end = (now.date() + timedelta(days=7)).isoformat()
    due = sorted([r for r in ad["rows"] if r.get("due") and today <= r["due"] <= (soon_end or today) and r["lots"] >= 50],
                 key=lambda r: (r["due"], r["dd"]))
    if due:
        g = {}
        for r in due:
            x = g.setdefault(r["code"], {"name": r["name"], "code": r["code"], "n": 0, "lots": 0, "c5": 0, "due": r["due"], "dd": r["dd"]})
            x["n"] += 1
            x["lots"] += r["lots"]
            x["c5"] += r.get("c5") or 0
            x["due"] = min(x["due"], r["due"])
            x["dd"] = min(x["dd"], r["dd"])
        gs = sorted(g.values(), key=lambda x: -x["lots"])
        m.section("停損期限快到（5 個交易日內）", f"{len(gs)} 檔股票・{len(due)} 個部位")
        m.cols("合計張數", "近 5 天")
        for x in gs[:10]:
            m.stock(x["name"], x["code"], f"{x['lots']:,}", "沒動" if x["c5"] == 0 else f"{x['c5']:+,} 張",
                    color="#E5484D" if x["c5"] < 0 else None, star=x["code"] in wl,
                    sub=f"{x['n']} 檔 ETF・最早期限 {md(x['due'])}・最深 DD {x['dd']:.0f}%")
        if len(gs) > 10:
            m.note(f"另有 {len(gs) - 10} 檔，請看網頁")
    top = [a for a in ad["stocks"] if a["warn"]][:5]
    if top:
        m.section("套牢最集中", "被幾檔 ETF 套在 -30% 以下")
        m.cols("檔數", "最深")
        for a in top:
            m.stock(a["name"], a["code"], f"{a['warn']}/{a['n']} 檔", f"{a['etfs'][0][1]:.0f}%", color="#E5484D" if a["stop"] else "#D97706",
                    star=a["code"] in wl, sub=f"合計 {a['riskLots']:,} 張" + (f"・最早停損期限 {md(a['due'])}" if a.get("due") else ""))
    with tempfile.TemporaryDirectory() as tmp:
        build_margin.build(ROOT / "data", Path(tmp))
        try:
            mg = json.loads((Path(tmp) / "margin.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            mg = None
    if mg:
        mk = mg["market"]
        m.section("融資斷頭", md(mg["date"]))
        for label, v in (("上市融資維持率", mk.get("tw")), ("上櫃融資維持率", mk.get("otc"))):
            if v:
                m.kv(label, f"{v}%（再跌 {(1 - 130 / v) * 100:.1f}% 到 130%）", color="#E5484D" if v < 140 else "#D97706" if v < 150 else None)
        low = sorted([r for r in mg.get("rows", []) if r.get("hot") and not r.get("etf") and r["maint"] < 130], key=lambda r: r["maint"])
        if low:
            m.cols("推估維持率", "預計斷頭日")
            for r in low[:8]:
                m.stock(r["name"], r["code"], f"{r['maint']:.0f}%", md(r["force"]) if r.get("force") else "—", color="#E5484D",
                        star=r["code"] in wl, sub=f"{md(r['below'])} 跌破 130%・追繳價 {r['call']:,}" if r.get("below") else f"追繳價 {r['call']:,}")
            if len(low) > 8:
                m.note(f"熱門股共 {len(low)} 檔低於 130%")
    m.note("DD＝收盤 ÷ 回推平均建倉成本 − 1；疑似停損＝最新一天減碼 ≥ 50 張或出清、且 DD ≤ -30%；停損期限＝跌破 -40% 後第 5 個交易日（假設；實際上多數 ETF 跌破後沒有賣，近 20 天反而淨加碼，「近 5 天」負數才是真的在賣）；預計斷頭日＝跌破 130% 後第 3 個交易日；融資維持率為推估值；★＝自選股")
    print(m.text())
    if dry:
        return 0
    if not send(m):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state["sent"] = sorted(set(state["sent"]) | {today})[-60:]
        state["below"] = sorted(keys)
        ACTIVE_STATE.parent.mkdir(parents=True, exist_ok=True)
        ACTIVE_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


ETF_STATE = ROOT / "data" / "notify" / "etf-sent.json"


def etf_alert(dry: bool, force: bool = False) -> int:
    """每日 ETF 持股變化摘要（週一到五 20:00）：主動 ETF 合計買賣超（扣除申購贖回）、新建倉／出清、
    各主動 ETF 最大動作、被動 ETF 成分異動、ETF 資金流入流出。同一份持股日期只發一次"""
    core = load("etf/core.json", {}) or {}
    act = load("etf/active.json", {}) or {}
    aum = load("etf/aum.json", {}) or {}
    etfs = core.get("etfs", [])
    names = {c: n.rstrip("*") for c, n in {**core.get("names", {}), **act.get("names", {})}.items()}
    now = datetime.now(TPE_TZ)
    if now.weekday() >= 5 and not force:
        print("週末不發 ETF 摘要")
        return 0
    if now.hour * 60 + now.minute > 23 * 60 + 45 and not force:
        print("已經超過 23:45，不發 ETF 摘要")
        return 0
    ev = {int(k): v[-1] for k, v in act.get("events", {}).items() if v}
    if not ev:
        print("沒有主動式 ETF 持股資料")
        return 0
    day = max(e[0] for e in ev.values())
    try:
        state = json.loads(ETF_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if day in state["sent"] and not force:
        print(f"{day} 的 ETF 持股變化已推過（新的持股還沒公布）")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    short = lambda i: re.sub(r"^主動", "", etfs[i]["n"])  # noqa: E731
    wl = set(watchlist())

    # 主動 ETF：同一天的變化加總（扣除申購贖回後的股數 × 收盤價）
    agg: dict[str, dict] = {}
    per = []
    today_ev = {i: e for i, e in ev.items() if e[0] == day}
    for i, (d, pd, ratio, rows) in today_ev.items():
        moves = []
        for code, raw, adj, px in rows:
            # 原始股數沒變的只是申購贖回造成的比例差（持股還沒跟著調整），不算買賣；小於 500 萬也略過
            if not px or not raw or not adj or abs(adj * px) < 5e6:
                continue
            v = adj * px / 1e8
            a = agg.setdefault(code, {"v": 0.0, "buy": [], "sell": [], "new": [], "out": []})
            a["v"] += v
            (a["buy"] if v > 0 else a["sell"]).append(i)
            moves.append((code, v))
        moves.sort(key=lambda x: -abs(x[1]))
        if moves:
            per.append((i, moves))
    # 新建倉／出清：看原始股數從 0 變有、從有變 0
    chg = {i: rows for i, rows in core.get("changes", [])}
    for i in today_ev:
        for code, ps, cs, pw, cw, val in chg.get(i, []):
            if code in agg:
                if not ps and cs:
                    agg[code]["new"].append(i)
                elif ps and not cs:
                    agg[code]["out"].append(i)
    buys = sorted((x for x in agg.items() if x[1]["v"] >= 0.05), key=lambda x: -x[1]["v"])[:8]
    sells = sorted((x for x in agg.items() if x[1]["v"] <= -0.05), key=lambda x: x[1]["v"])[:8]
    m = Msg(("【預覽】" if force else "") + "📊 ETF 持股變化", f"{md(day)} 持股・主動 ETF {len(today_ev)} 檔有更新", accent="#8B5CF6",
            url=f"{SITE}/etf-flow/", button="開啟 ETF 頁")

    def ws(ids):
        return "、".join(etfs[i]["c"] for i in ids[:4]) + (f" 等 {len(ids)} 檔" if len(ids) > 4 else "")

    m.section("主動 ETF 合計買超", "扣除申購贖回")
    if buys:
        m.cols("買／賣檔數", "金額")
        for code, a in buys:
            tag = ("新建倉：" + ws(a["new"]) + "・") if a["new"] else ""
            m.stock(names.get(code, code), code, f"{len(a['buy'])}／{len(a['sell'])}", f"+{a['v']:.2f} 億", color=sign_tone(1), sub=tag + "買：" + ws(a["buy"]), star=code in wl)
    else:
        m.line("沒有明顯買超", color=FLAT)
    m.section("主動 ETF 合計賣超", "扣除申購贖回")
    if sells:
        m.cols("買／賣檔數", "金額")
        for code, a in sells:
            tag = ("出清：" + ws(a["out"]) + "・") if a["out"] else ""
            m.stock(names.get(code, code), code, f"{len(a['buy'])}／{len(a['sell'])}", f"{a['v']:.2f} 億", color=sign_tone(-1), sub=tag + "賣：" + ws(a["sell"]), star=code in wl)
    else:
        m.line("沒有明顯賣超", color=FLAT)
    # 其他新建倉／出清（不在上面兩張表裡的）
    shown = {c for c, _ in buys + sells}
    newo = [(c, a) for c, a in agg.items() if c not in shown and (a["new"] or a["out"])]
    if newo:
        m.section("其他新建倉／出清")
        for c, a in sorted(newo, key=lambda x: -abs(x[1]["v"]))[:6]:
            txt = "・".join(x for x in (("新建倉 " + ws(a["new"])) if a["new"] else "", ("出清 " + ws(a["out"])) if a["out"] else "") if x)
            m.line(f"{'★' if c in wl else ''}{names.get(c, c)} {c}：{txt}（{a['v']:+.2f} 億）", color=sign_tone(a["v"]))
    # 各主動 ETF 最大動作（依規模）
    per.sort(key=lambda x: -(etfs[x[0]].get("aum") or 0))
    if per:
        m.section("各主動 ETF 最大動作", f"前 {min(8, len(per))} 大")
        for i, moves in per[:8]:
            b = [x for x in moves if x[1] > 0][:2]
            sl = [x for x in moves if x[1] < 0][:2]
            txt = "　".join(x for x in ("買 " + "、".join(f"{names.get(c, c)} {v:+.1f}億" for c, v in b) if b else "",
                                         "賣 " + "、".join(f"{names.get(c, c)} {v:+.1f}億" for c, v in sl) if sl else "") if x)
            m.stock(etfs[i]["c"], short(i), "", f"{(etfs[i].get('aum') or 0) / 1e8:,.0f} 億", color=FLAT, sub=txt)
    # 被動 ETF：成分股新增／刪除（同一天）
    pas = []
    for i, rows in chg.items():
        if etfs[i]["k"] != "P" or etfs[i]["d"] != day:
            continue
        add = [r[0] for r in rows if not r[1] and r[2]]
        rm = [r[0] for r in rows if r[1] and not r[2]]
        if add or rm:
            pas.append((i, add, rm))
    if pas:
        m.section("被動 ETF 成分異動")
        for i, add, rm in sorted(pas, key=lambda x: -(etfs[x[0]].get("aum") or 0))[:6]:
            txt = "・".join(x for x in (("納入 " + "、".join(names.get(c, c) for c in add[:5])) if add else "",
                                         ("刪除 " + "、".join(names.get(c, c) for c in rm[:5])) if rm else "") if x)
            m.stock(etfs[i]["c"], etfs[i]["n"], "", "", color=FLAT, sub=txt)
    # 資金流入流出（申購贖回金額）
    rows = [r for r in aum.get("rows", []) if r[7]]
    if rows and aum.get("date"):
        m.section(f"ETF 資金流向（{md(aum['date'])}）")
        for lab, rs in (("流入", sorted(rows, key=lambda r: -r[7])[:4]), ("流出", sorted(rows, key=lambda r: r[7])[:3])):
            rs = [r for r in rs if (r[7] > 0) == (lab == "流入")]
            if rs:
                m.kv(lab, "、".join(f"{r[0]} {r[7] / 1e8:+.0f}億" for r in rs), color=sign_tone(rs[0][7]))
    m.note("主動 ETF 金額＝股數變化（已扣除申購贖回造成的等比例增減）× 收盤價；★＝自選股")
    print(m.text())
    if dry:
        return 0
    if not force:
        target = now.replace(hour=20, minute=0, second=0, microsecond=0)
        if now < target:
            import time
            print(f"等到 20:00 再發（{(target - now).total_seconds() / 60:.0f} 分鐘）")
            time.sleep((target - now).total_seconds())
    if not send(m):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state["sent"] = sorted(set(state["sent"]) | {day})[-60:]
        ETF_STATE.parent.mkdir(parents=True, exist_ok=True)
        ETF_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


RISK_STATE = ROOT / "data" / "notify" / "risk-alerted.json"


def risk_triggers(rk: dict) -> dict:
    """目前成立的風險條件：key → 說明。條件消失後再出現會重新提醒"""
    out = {}
    if rk.get("tempLabel") in ("偏高", "高"):
        out[f"temp:{rk['tempLabel']}"] = f"風險溫度 {rk['temp']:.0f}，進入「{rk['tempLabel']}」"
    for i in rk.get("indicators", []):
        if i["level"] != "正常" and i.get("core"):
            unit = "bp" if i["unit"] == "bp" else ""
            out[f"{i['id']}:{i['level']}"] = f"{i['name']} {i['value']:,.{i['dec']}f}{unit}，達{i['level']}門檻"
    hy = next((i for i in rk.get("indicators", []) if i["id"] == "hy"), None)
    if hy and (hy.get("chg20") or 0) >= 50:
        out["hy:widen"] = f"高收益債利差 20 日擴大 {hy['chg20']:.0f}bp"
    vix = next((i for i in rk.get("indicators", []) if i["id"] == "vix"), None)
    if vix and vix.get("chg1") and vix["value"] - vix["chg1"] > 0 and vix["chg1"] / (vix["value"] - vix["chg1"]) >= 0.2:
        out[f"vix:jump:{vix['date']}"] = f"VIX 單日大漲 {vix['chg1'] / (vix['value'] - vix['chg1']) * 100:.0f}%（{vix['value']:.1f}）"
    for c in rk.get("credit", []):
        if c["sym"] in rk.get("cdsJumps", []):
            out[f"cds:{c['sym']}"] = f"{c['name']} 股價隱含 CDS 5 日 +{c['chg5']:.0f}bp（{c['v5']:.0f} → {c['value']:.0f}bp）"
    return out


def risk_alert(dry: bool, force: bool = False) -> int:
    """市場風險警示：有新的風險條件成立就推（夜間 23:00～07:30 不推，留到早上）"""
    rk = load("risk.json", {}) or {}
    if rk.get("temp") is None:
        print("沒有風險資料")
        return 0
    now = datetime.now(TPE_TZ)
    quiet = now.hour >= 23 or now.hour * 60 + now.minute < 7 * 60 + 30
    try:
        state = json.loads(RISK_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = None
    cur = risk_triggers(rk)
    if state is None and not force:  # 第一次執行：現有條件當作已提醒
        state = {"active": sorted(cur)}
        if not dry:
            RISK_STATE.parent.mkdir(parents=True, exist_ok=True)
            RISK_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
        print("第一次執行，記錄目前條件：", list(cur))
        return 0
    new = [k for k in cur if force or k not in set((state or {}).get("active", []))]
    if not new:
        print("沒有新的風險警示")
    elif quiet and not force:
        print("夜間不推播，留到早上：", new)
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    if new:
        t = rk["temp"]
        m = Msg(("【預覽】" if force else "") + "🚨 市場風險警示", f"美股 {md(rk['asof'])} 收盤・風險溫度 {t:.0f}（{rk['tempLabel']}）",
                accent="#E5484D", url=f"{SITE}/risk/", button="開啟市場風險監控")
        m.section("新觸發", f"{len(new)} 項")
        for k in new:
            m.line(f"⚠ {cur[k]}", color="#E5484D", bold=True)
        others = [v for k, v in cur.items() if k not in new]
        if others:
            m.section("持續中")
            for v in others[:6]:
                m.line(f"・{v}", color="#D97706")
        moved = sorted((c for c in rk.get("credit", []) if c["value"] >= 50), key=lambda c: -c["chg5"])[:6]
        if moved:
            m.section("科技廠股價隱含 CDS")
            m.cols("5 日變化", "目前")
            for c in moved:
                m.stock(c["name"], c["sym"], f"{c['chg5']:+.0f}bp", f"{c['value']:.0f}bp", color=sign_tone(c["chg5"]))
        m.note("股價隱含 CDS 由 CreditGrades 模型以股價、波動度與負債估算，非市場實際 CDS 報價；只看變化方向與幅度")
        print(m.text())
        if not dry and not send(m):
            print("（沒有設定任何推播管道，只印出內容）")
    if not dry and not force:
        state = {"active": sorted(cur)}
        RISK_STATE.parent.mkdir(parents=True, exist_ok=True)
        RISK_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


INTEL_STATE = ROOT / "data" / "notify" / "intel-alerted.json"


def intel_alert(dry: bool) -> int:
    try:
        state = json.loads(INTEL_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = None
    rep = load("intel/reports.json", {}) or {}
    rows = rep.get("rows") or []
    first = state is None
    if first:  # 第一次執行：現有的都當作推過，避免一次灌爆
        state = {"reports": [r[13] for r in rows]}
    seen = set(state["reports"])
    wl = set(watchlist())
    msgs = []

    # 1) 新券商報告（FactSet 共識只推自選股的）
    new = [r for r in rows if r[13] not in seen and (r[9] == "broker" or r[1] in wl)]
    if new:
        m = Msg("📑 新券商報告", f"{len(new)} 份", accent="#8b5cf6", url=f"{SITE}/reports/", button="開啟券商報告")
        m.cols("券商", "目標價")
        for r in new[:12]:
            d, code, name, broker, rating, tgt, prev, up = r[:8]
            chg = "" if prev is None else ("維持" if prev == tgt else f"{'調升' if tgt > prev else '調降'}（前次 {prev:g}）")
            info = "・".join(x for x in (f"潛在 {up:+.1f}%" if up is not None else "", chg, rating or "") if x)
            hl = (r[11][0][:70] + ("…" if len(r[11][0]) > 70 else "")) if r[11] else ""
            color = sign_tone(tgt - prev) if prev is not None and prev != tgt else "#0F172A"
            m.stock(name, code, broker[:6], f"{tgt:g}", color=color, star=code in wl, sub="\n".join(x for x in (info, hl) if x))
        if len(new) > 12:
            m.note(f"還有 {len(new) - 12} 份，見網站")
        msgs.append(m)

    # 國際類股大波動不另外推：統一由 08:00 盤前快報（--morning）涵蓋

    for m in msgs:
        print(m.text() + "\n")
        if not dry and not first and not send(m):
            print("（沒有設定任何推播管道，只印出內容）")
    if not msgs:
        print("沒有新的券商報告")
    if not dry:
        state["reports"] = sorted(seen | {r[13] for r in rows})[-3000:]
        INTEL_STATE.parent.mkdir(parents=True, exist_ok=True)
        INTEL_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0



BRIEF_STATE = ROOT / "data" / "notify" / "brief-sent.json"


def brief_alert(dry: bool, force: bool = False) -> int:
    """📰 每日重要資訊快報（2026-12-20 使用者要求，只發 Telegram）：每天 07:00 後第一次執行發一次，涵蓋最近 24 小時
    大廠合作案、資本支出上修下修、各國政府政策、財測／展望、券商目標價調升調降。資料：build_brief.digest()（fetch_brief.py、fetch_intel.py）。
    每類最多 6 則照重要性分數排（報導家數、大廠數、有沒有金額）；某類沒有也寫「0 則」。發過的日期記在 data/notify/brief-sent.json"""
    import build_brief
    now = datetime.now(TPE_TZ)
    today = now.date().isoformat()
    try:
        st_ = json.loads(BRIEF_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st_ = {}
    sent, sent_tg = st_.get("dates") or [], set(st_.get("targets") or [])
    if not force:
        if today in sent:
            print(f"{today} 快報已發過")
            return 0
        if now.hour < 7:
            print("07:00 前不發")
            return 0
    dg = build_brief.digest(Path(os.environ.get("JSS_DATA_DIR", ROOT / "data")))
    cats = dg["cats"]
    n_news = sum(len(cats[c]) for c, _ in build_brief.CATS[:-1])
    tg_all = [r for r in cats["target"] if r["id"] not in sent_tg]   # 目標價：最近 4 天裡還沒推過的
    moved = [r for r in tg_all if r["chg"]]
    m = Msg(("【預覽】" if force else "") + "📰 每日重要資訊", f"{now.month}/{now.day}・最近 24 小時 {n_news} 則新聞、目標價調整 {len(moved)} 檔",
            accent="#0891B2", url=f"{SITE}/brief/" if SITE else None, button="開啟快報")
    arrow = {1: "⬆️ ", -1: "⬇️ ", 0: ""}
    for c, name in build_brief.CATS[:-1]:
        xs = cats[c]
        m.section(name, f"{len(xs)} 則")
        if not xs:
            m.line("0 則（最近 24 小時沒有抓到這類新聞）", color=FLAT)
            continue
        for x in xs[:6]:
            src = x["srcs"][0] + (f" 等 {len(x['srcs'])} 家" if len(x["srcs"]) > 1 else "")
            tw = "、".join(f"{n}{c_}" for c_, n in x["codes"][:3])
            m.line(f"・{arrow.get(x['dir'], '')}{x['title']}", bold=x["score"] >= 4)
            m.line(f"　{x['time']}｜{src}" + (f"｜台股：{tw}" if tw else ""), color=FLAT)
        if len(xs) > 6:
            m.note(f"還有 {len(xs) - 6} 則，見網站")
    m.section("券商目標價", f"調整 {len(moved)} 檔")
    first = len(tg_all) - len(moved)
    if not moved:
        m.line("0 檔有寫前次目標價的調升／調降" + (f"（另有 {first} 份首次或未註明前次，見網站）" if first else ""), color=FLAT)
    else:
        m.cols("券商", "目標價")
        for r in moved[:8]:
            up = r["chg"] > 0
            m.stock(r["name"], r["code"], r["broker"][:7], f"{r['prev']:g}→{r['target']:g}", color=sign_tone(r["chg"]),
                    sub=f"{int(r['date'][5:7])}/{int(r['date'][8:])} {'調升' if up else '調降'} {r['chg']:+.1f}%" + (f"・{r['rating']}" if r.get("rating") else ""))
        if len(moved) > 8 or first:
            m.note("、".join(x for x in (f"還有 {len(moved) - 8} 檔調整" if len(moved) > 8 else "", f"{first} 份首次或未註明前次" if first else "") if x) + "，見網站")
    m.note("新聞標題自動分類，重要性＝報導家數＋提到的大廠＋有沒有金額；只是資訊整理，不是交易訊號")
    print(m.text())
    if dry:
        return 0
    if send_telegram(m) and not force:
        st_ = {"dates": sorted(set(sent) | {today})[-60:], "targets": sorted(sent_tg | {r["id"] for r in tg_all})[-3000:]}
        BRIEF_STATE.parent.mkdir(parents=True, exist_ok=True)
        BRIEF_STATE.write_text(json.dumps(st_, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


BRIEF_URGENT_STATE = ROOT / "data" / "notify" / "brief-urgent-sent.json"


def brief_urgent_alert(dry: bool, force: bool = False) -> int:
    """🚨 重要資訊即時通知（2026-12-20 使用者要求：特別重要會影響股市的不用等每日快報）：
    最近 12 小時、build_brief.urgent() 判定特別重要、還沒推過的新聞 → 立刻發 Telegram（一次最多 5 則）。
    第一次執行只記錄不發（避免灌爆）；推過的 id 記在 data/notify/brief-urgent-sent.json。--preview 不管推過沒，把最近 24 小時最重要的 3 則發一次"""
    import build_brief
    try:
        sent = set(json.loads(BRIEF_URGENT_STATE.read_text(encoding="utf-8")))
        first = False
    except (OSError, ValueError):
        sent, first = set(), True
    dg = build_brief.digest(Path(os.environ.get("JSS_DATA_DIR", ROOT / "data")), hours=24 if force else 12)
    names = dict(build_brief.CATS)
    allx = [(c, x) for c, _ in build_brief.CATS[:-1] for x in dg["cats"][c]]
    if force:
        todo = sorted(allx, key=lambda cx: -cx[1]["score"])[:3]
    else:
        todo = sorted(((c, x) for c, x in allx if x["urgent"] and x["id"] not in sent), key=lambda cx: -cx[1]["score"])
    if not todo:
        print("沒有新的特別重要資訊")
        return 0
    m = Msg(("【預覽】" if force else "") + "🚨 重要資訊即時", f"{len(todo)} 則", accent="#DC2626",
            url=f"{SITE}/brief/" if SITE else None, button="開啟快報")
    arrow = {1: "⬆️ ", -1: "⬇️ ", 0: ""}
    for c, x in todo[:5]:
        src = x["srcs"][0] + (f" 等 {len(x['srcs'])} 家" if len(x["srcs"]) > 1 else "")
        tw = "、".join(f"{n}{c_}" for c_, n in x["codes"][:3])
        m.line(f"【{names[c]}】{arrow.get(x['dir'], '')}{x['title']}", bold=True)
        m.line(f"　{x['date'][5:].replace('-', '/')} {x['time']}｜{src}｜重要性 {x['score']}" + (f"｜台股：{tw}" if tw else ""), color=FLAT)
    if len(todo) > 5:
        m.note(f"還有 {len(todo) - 5} 則，見網站")
    m.note("判定：重要性 ≥ 6，或 3 家以上媒體報導＋關稅／出口管制／降息／資本支出／財測等字眼＋提到大廠或台股。只是資訊，不是交易訊號")
    print(m.text())
    if dry:
        return 0
    if first and not force:
        print("第一次執行：只記錄、不發")
    elif not send_telegram(m):
        return 0
    if not force:
        BRIEF_URGENT_STATE.parent.mkdir(parents=True, exist_ok=True)
        BRIEF_URGENT_STATE.write_text(json.dumps(sorted(sent | {x["id"] for _, x in todo})[-3000:], indent=0), encoding="utf-8")
    return 0


REBAL_STATE = ROOT / "data" / "notify" / "rebalance-sent.json"
REBAL_NAMES = {"00919": "群益台灣精選高息", "0050": "元大台灣50", "0051": "元大中型100", "0056": "元大高股息",
               "00929": "復華台灣科技優息"}


def rebalance_alert(dry: bool, force: bool = False) -> int:
    """（發 Telegram，不佔 LINE 額度）ETF 換股預估（00919、0050、0051、0056、00929），週一到五 19:00；同一個資料日只發一次。"""
    pred_dir = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data")) / "rebalance" / "pred"
    docs = []
    for code in REBAL_NAMES:
        try:
            docs.append(json.loads((pred_dir / f"{code}.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    if not docs:
        print("沒有換股預估資料")
        return 0
    asof = max(d.get("asof") or "" for d in docs)
    try:
        state = json.loads(REBAL_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if asof in state["sent"] and not force:
        print(f"{asof} 的換股預估已推過")
        return 0
    md = f"{int(asof[5:7])}/{int(asof[8:10])}"
    m = Msg(("【預覽】" if force else "") + "🔄 ETF 換股預估", f"{md} 收盤資料・公開資料每日重算", accent="#4f8cff",
            url=f"{SITE}/etf-flow/?tab=predict", button="開啟換股預估")
    for d in docs:
        code = d["etf"]
        title = f"{code} {REBAL_NAMES.get(code, '')}" + (f"（{d['review']}定審）" if d.get("review") else "")
        if not d.get("ready", True):
            m.section(title, "資料補齊中")
            m.line("缺：" + "、".join(d.get("missing") or []), color=FLAT)
            continue
        m.section(title, f"納入 {len(d['add'])}・剔除 {len(d['del'])}")
        if d["add"] or d["del"]:
            m.cols("預估張數", "量能倍數")
        for r in d["add"]:
            m.stock(r["name"], r["code"], f"{r['lots']:,.0f}" if r.get("lots") is not None else "—",
                    f"{r['mult']:.1f}x" if r.get("mult") is not None else "—", up=True, sub="納入")
        for r in d["del"]:
            m.stock(r["name"], r["code"], f"{r['lots']:,.0f}" if r.get("lots") is not None else "—",
                    f"{r['mult']:.1f}x" if r.get("mult") is not None else "—", up=False, sub="剔除")
        if not d["add"] and not d["del"]:
            m.line("目前預估沒有成分股異動", color=FLAT)
    m.note("預估張數＝權重調整×ETF 規模÷股價；量能倍數＝預估張數÷扣除當沖後的日成交量。"
           "依指數規則用證交所、櫃買、公開資訊觀測站公開資料計算，僅供參考，以指數公司公告為準。")
    print(m.text())
    if dry:
        return 0
    if not send_telegram(m):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state["sent"] = sorted(set(state["sent"]) | {asof})[-60:]
        REBAL_STATE.parent.mkdir(parents=True, exist_ok=True)
        REBAL_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


INDEX_STATE = ROOT / "data" / "notify" / "index-sent.json"
INDEX_MIN_AUM = 1e10  # 追蹤 ETF 規模 ≥ 100 億才提醒（MSCI 一律提醒）


def index_alert(dry: bool, force: bool = False) -> int:
    """被動式 ETF 指數調整：生效日落在今天起 5 個交易日內就提醒一次（同一個指數＋生效日只發一次）；
    已公告的列出納入／剔除，有換股預估的（00919、0050、0051、0056、00929）附預估張數與量能倍數"""
    import build_margin
    data = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
    now = datetime.now(TPE_TZ)
    today = now.date().isoformat()
    if not force and (now.weekday() >= 5 or today in _holidays()):
        print("今天休市，不發指數調整提醒")
        return 0
    rows = (json.loads((data / "etf" / "index_schedule.json").read_text(encoding="utf-8")) or {}).get("rows", [])
    end = build_margin.add_trading_days(data, today, 5, [])
    try:
        aum = json.loads((data / "etf" / "aum.json").read_text(encoding="utf-8")).get("days") or {}
        last = aum[max(aum)] if aum else {}
    except (OSError, ValueError):
        last = {}
    size = {c: (v[1] or 0) * (v[3] or 0) for c, v in last.items()}
    try:
        state = json.loads(INDEX_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    todo = []
    for r in rows:
        if not (today < r["effective"] <= end):
            continue
        big = sorted([c for c in r.get("etfs") or [] if size.get(c, 0) >= INDEX_MIN_AUM], key=lambda c: -size[c])
        if not big and r.get("provider") != "MSCI":
            continue
        key = f"{r['index']}|{r['effective']}"
        has_list = bool(r.get("add") or r.get("del"))
        if has_list:
            key += "|名單"  # 公告後抓到名單：再提醒一次正式名單（第一次提醒通常還沒公告）
        if key in state["sent"] and not force:
            continue
        todo.append((r, big, key))
    if not todo:
        print(f"今天起到 {end} 沒有需要提醒的指數調整")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    wl = set(watchlist())
    m = Msg(("【預覽】" if force else "") + ("📅 ETF 成分股調整：已公告名單" if all(k.endswith("|名單") for _, _, k in todo) else "📅 ETF 成分股調整：5 個交易日內生效"), f"{md(today)} 提醒・{len(todo)} 個指數", accent="#0EA5E9",
            url=f"{SITE}/etf-flow/", button="開啟 ETF 資金流")
    for r, big, _ in sorted(todo, key=lambda x: (x[0]["effective"], -sum(size.get(c, 0) for c in x[1]))):
        nm = r["index"].replace("臺灣指數公司", "").replace("特選臺灣上市上櫃", "").replace("特選", "").replace("指數", "").strip()
        tot = sum(size.get(c, 0) for c in big)
        m.section(nm, f"{md(r['effective'])} 生效")
        m.kv("ETF", ("、".join(f"{c}（{size[c] / 1e8:,.0f} 億）" for c in big[:4]) if big else "（MSCI 追蹤基金）") + (f"・合計 {tot / 1e8:,.0f} 億" if len(big) > 1 else ""))
        m.kv("公告日", md(r["announce"]) + ("（已公告）" if r["announce"] <= today else "（還沒公告）"))
        pred = None
        for c in big:
            try:
                pred = json.loads((data / "rebalance" / "pred" / f"{c}.json").read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                continue
        if r.get("add") or r.get("del"):
            if r.get("add"):
                m.line("納入：" + "、".join(f"{'★' if c in wl else ''}{n} {c}" for c, n in r["add"][:12]) + (f" 等 {len(r['add'])} 檔" if len(r["add"]) > 12 else ""), color="#16A34A")
            if r.get("del"):
                m.line("剔除：" + "、".join(f"{'★' if c in wl else ''}{n} {c}" for c, n in r["del"][:12]) + (f" 等 {len(r['del'])} 檔" if len(r["del"]) > 12 else ""), color="#DC2626")
        elif pred and pred.get("ready", True) and (pred.get("add") or pred.get("del")):
            m.line(f"預估（{md(pred['asof'])} 資料，以公告為準）", color=FLAT)
            m.cols("預估張數", "量能倍數")
            for x, up in [(x, True) for x in pred["add"][:6]] + [(x, False) for x in pred["del"][:6]]:
                m.stock(x["name"], x["code"], f"{abs(x['lots']):,.0f}" if x.get("lots") is not None else "—",
                        f"{abs(x['mult']):.1f}x" if x.get("mult") is not None else "—", up=up, sub="預估納入" if up else "預估剔除", star=x["code"] in wl)
        else:
            m.line("成分股名單要等公告" if r["announce"] > today else "公告沒有成分股異動，或名單還沒抓到", color=FLAT)
    m.note("ETF 通常在生效日前一個交易日收盤調整持股；預估張數＝權重調整×ETF 規模÷股價，量能倍數＝預估張數÷扣除當沖後的日成交量。★＝自選股")
    print(m.text())
    if dry:
        return 0
    if not send(m):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state["sent"] = (state["sent"] + [k for _, _, k in todo])[-300:]
        INDEX_STATE.parent.mkdir(parents=True, exist_ok=True)
        INDEX_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


BOOK_STATE = ROOT / "data" / "notify" / "bookbuild-sent.json"


def bookbuild_alert(dry: bool, force: bool = False) -> int:
    """詢圈／競拍：兩週內開始（或進行中）的可轉債與股票承銷，加上申報生效、還沒詢圈的可轉債；
    有新案子（第一次出現）或明天開始的才發（併入 22:00 晚間總結）。資料：data/cb/cases.json（fetch_cb.py，證券商公會承銷公告）"""
    import build_margin
    data = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
    now = datetime.now(TPE_TZ)
    today = now.date().isoformat()
    if not force and (now.weekday() >= 5 or today in _holidays()):
        print("今天休市，不發詢圈通知")
        return 0
    try:
        doc = json.loads((data / "cb" / "cases.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("沒有詢圈資料")
        return 0
    end = (now.date() + timedelta(days=14)).isoformat()
    tmr = build_margin.add_trading_days(data, today, 1, [])
    rows = [dict(c, _stk=False) for c in doc.get("cases", [])] + [dict(c, _stk=True) for c in doc.get("stocks", [])]
    win = sorted([c for c in rows if c.get("start") and c.get("end") and c["end"] >= today and c["start"] <= end], key=lambda c: (c["start"], c["company"]))
    try:
        state = json.loads(BOOK_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"seen": [], "pre": [], "remind": []}
    seen, pre_seen, remind = set(state.get("seen", [])), set(state.get("pre", [])), set(state.get("remind", []))
    new = [c for c in win if c["id"] not in seen]
    soon = [c for c in win if c["start"] == tmr and c["id"] not in remind]
    cut = (now.date() - timedelta(days=45)).isoformat()
    pkey = lambda p: f"{p.get('code')}|{p.get('effectiveDate')}|{p.get('amount')}"  # noqa: E731
    pre = list({pkey(p): p for p in doc.get("pre", []) if p.get("status") == "生效" and (p.get("effectiveDate") or "") >= cut}.values())
    pre_new = [p for p in pre if pkey(p) not in pre_seen]
    if not (new or soon or pre_new) and not force:
        print(f"沒有新的詢圈案（兩週內 {len(win)} 件、申報生效待詢圈 {len(pre)} 件都通知過）")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}" if d else "—"  # noqa: E731
    wl = set(watchlist())
    m = Msg(("【預覽】" if force else "") + "📝 詢圈／競拍：兩週內", f"{md(today)}・{len(win)} 件進行中或兩週內開始" + (f"・新 {len(new)} 件" if new else ""),
            accent="#8B5CF6", url=f"{SITE}/cb-watch/", button="開啟可轉債追蹤")
    if win:
        m.section("兩週內／進行中", f"{len(win)} 件")
        m.cols("期間", "條件")
        nid = {c["id"] for c in new}
        for c in win[:14]:
            name = c.get("short") or re.sub(r"(股份)?有限公司.*$", "", c["company"])
            if c["_stk"]:
                cond = f"{c['priceLo']:g}～{c['priceHi']:g} 元" if c.get("priceHi") else (f"底價 {c['priceLo']:g}" if c.get("priceLo") else "—")
                what = f"{c['type']}・{c['method']}"
            else:
                cond = f"{c['premiumLo']:g}～{c['premiumHi']:g}%" if c.get("premiumLo") else (f"底價 {c['minPrice']:g}" if c.get("minPrice") else "—")
                what = f"{c.get('kind', 'CB')} {c['method']}・{(c.get('units') or 0) / 1000:,.0f} 億" if c.get("units") else f"{c.get('kind', 'CB')} {c['method']}"
            tag = "🆕 " if c["id"] in nid else ("⏰ " if c["start"] == tmr else "")
            m.stock(tag + name, c.get("code") or "", f"{md(c['start'])}～{md(c['end'])}", cond, star=(c.get("code") or "") in wl,
                    sub=f"{what}・{c.get('lead', '')}" + ("・明天開始" if c["start"] == tmr else "・進行中" if c["start"] <= today else ""))
        if len(win) > 14:
            m.note(f"另有 {len(win) - 14} 件，請看網頁")
    if pre_new:
        m.section("申報生效、還沒詢圈（可能近期開始）", f"{len(pre_new)} 件")
        for p in pre_new[:8]:
            m.kv(f"{p.get('name')} {p.get('code')}", f"{p.get('cbType', '')} {p.get('amount') or 0:g} 億・{md(p.get('effectiveDate'))} 生效・{p.get('underwriter') or ''}")
    m.note("詢圈＝詢價圈購（可轉債條件是轉換溢價率區間）；競拍＝競價拍賣（底價）。來源：證券商業同業公會承銷公告、金管會申報案件。🆕＝第一次出現、⏰＝明天開始、★＝自選股")
    print(m.text())
    if dry:
        return 0
    if not send(m):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state = {"seen": sorted(seen | {c["id"] for c in win})[-500:], "pre": sorted(pre_seen | {pkey(p) for p in pre})[-300:],
                 "remind": sorted(remind | {c["id"] for c in soon})[-500:]}
        BOOK_STATE.parent.mkdir(parents=True, exist_ok=True)
        BOOK_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


NEWHIGH_STATE = ROOT / "data" / "notify" / "newhigh-sent.json"


def new_high_alert(dry: bool, force: bool = False) -> int:
    """新高法（scan_new_high.py 每晚 22:00 掃完）：今天 13:15 符合、收盤已買的、等買點的突破龍頭（明天 13:15 的條件）、
    明天開盤到期該賣的部位；三種都沒有就不發（2026-12-23 使用者決定：13:15 判斷、收盤買，訊號日 +12 個交易日開盤賣）。只看合格的（龍頭＋大盤在 60 日線上）。回測：scripts/research_new_high.py"""
    import build_margin
    data = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
    now = datetime.now(TPE_TZ)
    today = now.date().isoformat()
    try:
        doc = json.loads((data / "strategy" / "new_high.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("沒有新高法掃描結果")
        return 0
    if doc.get("date") != today and not force:
        print(f"新高法掃描不是今天的（{doc.get('date')}）")
        return 0
    try:
        state = json.loads(NEWHIGH_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if doc["date"] in state["sent"] and not force:
        print("今天的新高法已發過")
        return 0
    tmr = build_margin.add_trading_days(data, doc["date"], 1, [])
    sig = [r for r in doc["signals"] if r["qualified"]]
    watch = [r for r in doc["watch"] if r["qualified"]]
    due = [r for r in doc["holding"] if r["qualified"] and r.get("sell") == tmr]
    hold = [r for r in doc["holding"] if r["qualified"] and r.get("sell") != tmr]
    if not (sig or watch or due) and not force:
        print(f"新高法：沒有合格的新買點／等買點／明天要賣的（大盤 {'在' if doc['marketOk'] else '不在'} 60 日線上）")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}" if d else "—"  # noqa: E731
    wl = set(watchlist())
    m = Msg(("【預覽】" if force else "") + "🚀 新高法", f"{md(doc['date'])}・大盤{'在' if doc['marketOk'] else '跌破'} 60 日線" +
            f"・新買點 {len(sig)}・等買點 {len(watch)}", accent="#10B981")
    SS, ctx = _scorer(tmr)
    sig, _ = _rank(SS, ctx, "newHigh", sig)       # 只排序（中間分數樣本內外不一致，不設門檻）
    watch, _ = _rank(SS, ctx, "newHigh", watch)
    import newhigh_intraday as NHI   # 最多同時 10 檔（2026-12-27 使用者決定）
    n_tmr = len(hold) + len(sig)      # 明天 13:15 時還持有的（明天開盤賣的已扣掉）
    free_tmr = max(0, NHI.SLOTS - n_tmr)
    m.line(f"名額：明天 13:15 持有 {n_tmr} 檔（上限 {NHI.SLOTS}；明天開盤賣 {len(due)} 檔已扣掉）→ 空格 {free_tmr} 檔"
           + ("，等買點的明天不買" if free_tmr == 0 and watch else f"，等買點超過空格照分數取前 {free_tmr} 檔" if watch and len(watch) > free_tmr else ""),
           bold=free_tmr == 0)
    if sig:
        m.section("今天 13:15 符合、收盤已買（紙上）", f"{len(sig)} 檔")
        for r in sig:
            m.plan(r["name"], r["code"], "多（已買）", f"{md(r['buy'])} 收盤集合競價", f"收盤 {r['buyClose']:g}", f"{md(r['sell'])} 09:00 開盤（訊號日 +12 個交易日）", "開盤市價",
                   "不設停損（回測不設；同時最多 10 檔）", score=_sc(r), star=r["code"] in wl, color="#10B981",
                   why=_join(f"{md(r['date'])} 突破 +{r['chg']}%・量 {r['volX']} 倍", r.get("sector") or "",
                             f"營收加速 {r['accel']:+.0f}" if r.get("accel") is not None else "沒有營收資料", _scwhy(r)))
    if watch:
        m.section("突破龍頭、等買點（明天 13:15 判斷，符合會再推）", f"{len(watch)} 檔" + ("・已滿 10 檔，明天不買" if free_tmr == 0 else ""))
        for r in watch:
            m.plan(r["name"], r["code"], "多（觀察）", f"{md(tmr)} 13:25～13:30 收盤集合競價（13:15 符合才買）",
                   f"漲停價（條件：13:15 現價 ≥ {r['prior']:g} 前高、> {r.get('avg4', r['needAbove']):g} 4 日均、≤ 開盤 × 1.003、沒漲停）",
                   f"{md(build_margin.add_trading_days(data, tmr, 12, []))} 09:00 開盤（訊號日 +12 個交易日）", "開盤市價",
                   "不設停損（回測不設）", score=_sc(r), star=r["code"] in wl, color="#10B981",
                   why=_join(f"{md(r['date'])} 突破 +{r['chg']}%・量 {r['volX']} 倍・前高 {r['prior']:g}・剩 {r['daysLeft']} 天", _scwhy(r)))
    if SS and (sig or watch):
        m.note(SS.short_text("newHigh"))
    if due:
        m.section("明天 09:00 開盤賣（到期）", f"{len(due)} 檔")
        for r in due:
            m.kv(f"{r['name']} {r['code']}", f"{md(r['buy'])} 買 {r['buyClose']:g}・目前 {r['ret']:+.1f}%")
    if hold:
        m.section("持有中", f"{len(hold)} 檔")
        for r in hold:
            m.kv(f"{r['name']} {r['code']}", f"{md(r['buy'])} 買・第 {r['day']} 天・{r['ret']:+.1f}%・{md(r['sell'])} 開盤賣")
    m.note("規則：成交額前 50、創一年新高、站上 120 日線、放量長紅（漲 ≥ 4%、量 ≥ 2 倍）、同產業龍頭、加權指數在 60 日線上、營收沒有明顯減速；"
           "突破後 1～3 天 13:15 現價收黑／十字（≤ 開盤 × 1.003）、守住前高、站上 5 日線、沒漲停 → 收盤集合競價買；訊號日 +12 個交易日 09:00 開盤賣。"
           "回測 2020-03 起（真實 1 分 K）672 筆：夏普 1.32、年化 +28.4%、DD −25.0%、每筆 +3.21%；約 12% 收盤後不符合也照買。最多同時 10 檔（2026-12-27 起）：滿了不買，有檔開盤賣出那天收盤就能補；同一天超過空格照分數（20 日、5 日漲幅大的優先）。")
    print(m.text())
    if dry:
        return 0
    if not send_telegram(m):   # 策略推播一律 Telegram（2026-12-12）
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        NEWHIGH_STATE.parent.mkdir(parents=True, exist_ok=True)
        NEWHIGH_STATE.write_text(json.dumps({"sent": (state["sent"] + [doc["date"]])[-60:]}, ensure_ascii=False), encoding="utf-8")
    return 0


COMMOD_STATE = ROOT / "data" / "notify" / "commodity-sent.json"
# 代號：名稱、單日門檻 %、相關台股族群（週資料的 SCFI 用單週）
COMMODITIES = {
    "CL=F": ("原油", 4.0, "塑化、油電燃氣、航空"), "HG=F": ("銅", 3.0, "電線電纜、PCB 銅箔基板"),
    "GC=F": ("黃金", 2.5, "金銀珠寶、避險"), "SI=F": ("白銀", 4.0, "金屬、太陽能銀漿"), "PL=F": ("白金", 4.0, "汽車觸媒"),
    "BDI": ("BDI 散裝運價", 6.0, "散裝航運"), "SCFI": ("SCFI 貨櫃運價（週）", 5.0, "貨櫃航運"), "BDRY": ("乾散貨運價 ETF", 6.0, "散裝航運"),
    # 2026-12-27 補舊「商品報價」任務的缺口：材料價格的替代指標（股價／ETF，不是報價本身）
    "MU": ("美光（DRAM 指標）", 5.0, "記憶體"), "LIT": ("鋰電 ETF（碳酸鋰指標）", 4.0, "電池材料"),
    "LYB": ("LyondellBasell（塑化指標）", 4.0, "塑化"), "600176.SS": ("中國巨石（玻纖布指標）", 4.0, "玻纖布、CCL"),
}


def commodity_alert(dry: bool, force: bool = False) -> int:
    """商品報價大幅異動：最新一天（SCFI 為一週）漲跌 ≥ max(門檻, 2.5 倍近 20 期波動)，或 5 期累積 ≥ max(門檻×2, 2.5×波動×√5)；
    同一個代號同一個資料日只發一次（08:00 盤前推送，另外 fetch-intel 每次執行也檢查，約每 2～3 小時）。資料：data/intel/us.json（fetch_intel.py）"""
    import math
    import statistics as st_
    data = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
    try:
        ser = json.loads((data / "intel" / "us.json").read_text(encoding="utf-8")).get("series", {})
    except (OSError, ValueError):
        print("沒有商品資料")
        return 0
    try:
        state = json.loads(COMMOD_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    hits = []
    for sym, (name, floor, sect) in COMMODITIES.items():
        s = [x for x in ser.get(sym) or [] if x[1]]
        if len(s) < 25:
            continue
        r = [(s[i][1] / s[i - 1][1] - 1) * 100 for i in range(1, len(s))]
        sd = st_.pstdev(r[-21:-1]) or 0.0001
        d1, d5 = r[-1], (s[-1][1] / s[-6][1] - 1) * 100
        th1, th5 = max(floor, 2.5 * sd), max(floor * 2, 2.5 * sd * math.sqrt(5))
        key = f"{sym}|{s[-1][0]}"
        if (abs(d1) >= th1 or abs(d5) >= th5) and (key not in state["sent"] or force):
            hits.append({"sym": sym, "name": name, "sect": sect, "date": s[-1][0], "px": s[-1][1], "d1": d1, "d5": d5, "z": d1 / sd, "key": key,
                         "why": "單日" if abs(d1) >= th1 else "5 期累積"})
    if not hits:
        print("商品報價沒有大幅異動")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    m = Msg(("【預覽】" if force else "") + "🛢️ 商品報價大幅異動", f"{len(hits)} 項・" + "、".join(h["name"] for h in hits[:4]), accent="#D97706",
            url=f"{SITE}/global/", button="開啟國際行情")
    m.cols("最新價", "漲跌")
    for h in sorted(hits, key=lambda h: -abs(h["z"])):
        m.stock(h["name"], "", f"{h['px']:,.2f}", f"{h['d1']:+.1f}%", up=h["d1"] > 0,
                sub=f"{md(h['date'])}・5 期 {h['d5']:+.1f}%・波動的 {abs(h['z']):.1f} 倍（{h['why']}）・相關：{h['sect']}")
    m.note("門檻：單日漲跌 ≥ 該商品平常（近 20 期）波動 2.5 倍且超過最低門檻（原油 4%、銅 3%、黃金 2.5%、白銀／白金 4%、運價 5～6%），或 5 期累積達門檻兩倍")
    print(m.text())
    if dry:
        return 0
    if not send_telegram(m):   # 只發 Telegram（2026-12-27 起）
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state["sent"] = (state["sent"] + [h["key"] for h in hits])[-300:]
        COMMOD_STATE.parent.mkdir(parents=True, exist_ok=True)
        COMMOD_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


OPT_STATE = ROOT / "data" / "notify" / "options-sent.json"


# 偏多／偏空判讀：跟網站 src/components/intel/IntlDashboard.tsx 的 optView／adjTotal 同一套（#623，使用者 12-24 看不懂選擇權資訊）
def _opt_intrinsic(o: dict, spot: float) -> float:
    return max(0.0, spot - o["k"] if o["cp"] == "C" else o["k"] - spot)


def _opt_deep_itm(o: dict, spot) -> bool:
    """深度價內：成交價幾乎全是內含價值（時間價值 ≤ 成交價 10%），或價內 30% 以上 → 多半是套利／提前履約／替代持股，不判方向"""
    if spot is None or not o.get("last"):
        return False
    iv = _opt_intrinsic(o, spot)
    return iv > 0 and (o["last"] - iv <= o["last"] * 0.1 or (o.get("otm") is not None and o["otm"] <= -30))


def _opt_view(o: dict, spot) -> tuple[str, str]:
    if spot is None:
        return "不知道", "沒有標的現價"
    if _opt_deep_itm(o, spot):
        return "中性", f"深度價內（內含價值 {_opt_intrinsic(o, spot):.2f}／成交 {o['last']:g}），多半是套利或替代持股"
    side = o.get("side") or ""
    if side == "買方":
        return ("偏多", "主動買買權") if o["cp"] == "C" else ("偏空", "主動買賣權（押跌或避險）")
    if side == "賣方":
        return ("偏空", "主動賣買權") if o["cp"] == "C" else ("偏多", "主動賣賣權")
    return "看不出", "成交在買賣價中間"


def _opt_adj_total(t: dict, x: str) -> str:
    """橘字「賣權（買權）總成交是 20 天平均幾倍」：扣掉前 10 大合約裡的深度價內單再算一次（≥ 20% 才標）"""
    cp = "P" if "賣權" in x else "C" if "買權" in x else None
    if not cp:
        return ""
    tot = t.get("putPrem" if cp == "P" else "callPrem") or 0
    base = t.get("putPremBase" if cp == "P" else "callPremBase")
    deep = sum(o["prem"] for o in t.get("top") or [] if o["cp"] == cp and _opt_deep_itm(o, t.get("spot")))
    if not tot or deep / tot < 0.2:
        return ""
    rest = f"，扣掉後約 {(tot - deep) / base:.1f} 倍" if base else ""
    return f"（其中至少 ${deep / 1e6:,.0f}M、{deep / tot * 100:.0f}% 是深度價內的單，看不出方向{rest}）"


def options_alert(dry: bool, force: bool = False) -> int:
    """美股異常大額選擇權（台股相關美股，前一個美股交易日收盤後的全天資料）：新建倉大單、超大額、長天期、個股整體暴增；
    同一個美股交易日只發一次，沒有異常不發（併入 08:00 盤前推送）。資料：public/data/intel/options_flow.json"""
    doc = load("intel/options_flow.json", {}) or {}
    if not doc.get("tickers"):
        print("沒有選擇權資料")
        return 0
    asof = doc.get("asof")
    if not doc.get("final") and not force:
        print(f"{asof} 還是盤中資料，等收盤後的")
        return 0
    try:
        state = json.loads(OPT_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if asof in state["sent"] and not force:
        print(f"{asof} 的選擇權異常已推過")
        return 0
    flags = [dict(f, sym=sym, tw=o.get("tw"), spot=o.get("spot")) for sym, o in doc["tickers"].items() for f in o.get("flags", []) if o.get("asof") == asof]
    totals = [(sym, t + _opt_adj_total(o, t) + (f"・現價 {o['spot']:g}" if o.get("spot") is not None else ""), o.get("tw"))
              for sym, o in doc["tickers"].items() for t in o.get("totalFlags", []) if o.get("asof") == asof]
    if not flags and not totals:
        print(f"{asof} 沒有異常大額選擇權")
        if not dry and not force:
            state["sent"] = (state["sent"] + [asof])[-60:]
            OPT_STATE.parent.mkdir(parents=True, exist_ok=True)
            OPT_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    ym = lambda d: f"{d[2:4]}/{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    m = Msg(("【預覽】" if force else "") + "🎯 美股異常大額選擇權", f"美股 {md(asof)} 收盤・{len(flags)} 筆合約" + (f"・{len(totals)} 檔整體暴增" if totals else ""),
            accent="#0EA5E9", url=f"{SITE}/global/", button="開啟國際行情")
    if totals:
        m.section("個股整體暴增")
        for sym, t, tw in totals:
            m.kv(sym, t + (f"・相關台股：{'、'.join(tw['members'][:3])}" if tw and tw.get("members") else ""))
    if flags:
        top = sorted(flags, key=lambda f: -f["prem"])
        cnt: dict[str, int] = {}
        for f in top[:20]:   # 跟網站一樣統計前 20 筆
            lab = _opt_view(f, f.get("spot"))[0]
            cnt[lab] = cnt.get(lab, 0) + 1
        ndir = cnt.get("偏多", 0) + cnt.get("偏空", 0)
        m.section("異常合約", "依成交金額")
        m.line(f"判讀（前 {min(20, len(top))} 筆）：偏多 {cnt.get('偏多', 0)}、偏空 {cnt.get('偏空', 0)}、中性 {cnt.get('中性', 0)}、"
               f"看不出 {cnt.get('看不出', 0) + cnt.get('不知道', 0)}" + ("，沒有看得出方向的大單" if not ndir else ""), bold=True)
        m.cols("成交金額", "量／未平倉")
        for f in top[:10]:
            name = f"{f['sym']} {'Call' if f['cp'] == 'C' else 'Put'} {f['k']:g}"
            lab, why = _opt_view(f, f.get("spot"))
            m.stock(name, ym(f["exp"]), f"${f['prem'] / 1e6:,.1f}M", f"{f['vol']:,}／{f['oi']:,}", up=f["cp"] == "C",
                    sub=f"【{lab}】{why}・現價 " + (f"{f['spot']:g}" if f.get("spot") is not None else "不知道") + "｜" + ("・".join(f["why"]) + ((f"・價外 {f['otm']:.0f}%" if f["otm"] > 0.5 else f"・價內 {-f['otm']:.0f}%" if f["otm"] < -0.5 else "・價平") if f.get("otm") is not None else "")
                   + (f"・台股：{'、'.join(f['tw']['members'][:3])}" if f.get("tw") and f["tw"].get("members") else "")))
    m.note("怎麼看：主動買 Call、主動賣 Put＝偏多；主動買 Put、主動賣 Call＝偏空；成交在買賣價中間＝看不出；深度價內（價格幾乎全是內含價值，或價內 30% 以上）"
           "多半是套利或替代持股＝中性。這是推測、不是確定方向；現價＝標的股票前一個美股交易日收盤價。")
    m.note("成交金額≈成交量×最後價×100（公開資料，每個合約的全天合計，沒有逐筆時間與買賣方）；量／未平倉 > 1 多半是新建倉。"
           "一週內到期的不列。大單也可能是避險或價差組合的一腳，只供參考")
    print(m.text())
    if dry:
        return 0
    if not send(m):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state["sent"] = (state["sent"] + [asof])[-60:]
        OPT_STATE.parent.mkdir(parents=True, exist_ok=True)
        OPT_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


SETTLE_STATE = ROOT / "data" / "notify" / "settlement-sent.json"


def settlement_push_day(settle: date) -> date:
    """結算前一週的週五（結算週週一往前 3 天）；遇休市往前找交易日"""
    hol = _holidays()
    d = settle - timedelta(days=settle.weekday() + 3)
    while d.weekday() >= 5 or d.isoformat() in hol:
        d -= timedelta(days=1)
    return d


def settlement_alert(dry: bool, force: bool = False) -> int:
    """結算策略：每月結算前一週週五晚上推控盤倍數排行（排除黑名單、金融股）"""
    sd = load("settlement.json", {}) or {}
    if not sd.get("rows") or not sd.get("settle"):
        print("沒有結算策略資料")
        return 0
    now = datetime.now(TPE_TZ)
    today = now.date()
    push = settlement_push_day(date.fromisoformat(sd["settle"]))
    if not force and today != push:
        print(f"今天不是推播日（{sd['month']} 結算 {sd['settle']}，推播日 {push}）")
        return 0
    if not force and sd.get("date") != today.isoformat():
        print(f"結算資料還沒更新到今天（{sd.get('date')}）")
        return 0
    if not force and sd.get("dtDate") != sd.get("date") and now.hour * 60 + now.minute < 22 * 60:
        print("當沖資料還沒到，等下一次（22:00 後就不等了）")
        return 0
    try:
        state = json.loads(SETTLE_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if sd["month"] in state["sent"] and not force:
        print(f"{sd['month']} 的結算策略已推過")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    rows = [r for r in sd["rows"] if not r.get("black") and not r.get("fin") and r.get("ctrlX") is not None]
    down = sorted([r for r in rows if r["ctrlX"] < 0], key=lambda r: r["ctrlX"])[:10]
    up = sorted([r for r in rows if r["ctrlX"] > 0], key=lambda r: -r["ctrlX"])[:5]
    m = Msg(("【預覽】" if force else "") + "🎯 結算策略：控盤觀察", f"{sd['month'][:4]}/{sd['month'][4:]} 結算 {md(sd['settle'])}・依 {md(sd['date'])} 收盤",
            accent="#7C3AED", url=f"{SITE}/settlement/", button="開啟結算策略")
    m.kv("距結算", f"{sd['daysLeft']} 個交易日（本期 {md(sd['start'])} 起 {sd['days']} 天）")
    if sd.get("dtDate") and sd["dtDate"] != sd["date"]:
        m.kv("當沖比", f"暫用 {md(sd['dtDate'])}", color=FLAT)

    def add(r):
        tag = "／".join(r["dir"]) + ("・同向" if r.get("same") else "")
        basis = f"・折溢價 {r['basis'] * 100:+.2f}%" if r.get("basis") is not None else ""
        m.stock(r["name"], r["code"], f"{r['ctrlX']:+.2f}x", f"{r['ctrlSh']:+,} 張", color=sign_tone(r["ctrlX"]),
                sub=f"{tag}{basis}・控盤 {r['ctrl']:+,.0f}M" + ("・處置中" if r.get("disp") else ""))

    m.section("往下控（控盤倍數最負）", f"{len(down)} 檔")
    if down:
        m.cols("倍數", "控盤張數")
    for r in down:
        add(r)
    if up:
        m.section("往上拉（控盤倍數最正）", f"{len(up)} 檔")
        m.cols("倍數", "控盤張數")
        for r in up:
            add(r)
    m.note("控盤倍數＝（特法多空價值差＋自營買賣超金額）換算張數 ÷ 換手量；方向依序為 折溢價／特法未平倉／自營庫存，"
           "同向＝（溢、空、多）或（折、多、空）。已排除黑名單與金融股。")
    text = m.text()
    print(text)
    if force:
        return 0 if dry else (send_telegram(m) and 0)   # 策略推播一律 Telegram（2026-12-13 修：原本走 LINE）
    if not dry:
        if not send_telegram(m):
            print("（沒有設定任何推播管道，只印出內容）")
        state["sent"] = sorted(set(state["sent"]) | {sd["month"]})[-24:]
        SETTLE_STATE.parent.mkdir(parents=True, exist_ok=True)
        SETTLE_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


WEEK_EVENTS_STATE = ROOT / "data" / "notify" / "week-events-sent.json"
CAT_ICON = {"休市": "⛔", "結算": "⚖️", "總經": "🌐", "財報": "📊", "IPO": "🆕", "法說": "🎤", "展會": "🎪", "ETF": "🔄", "除息": "💰", "營收": "📈", "其他": "📌"}


def _week_events(today: date, end: date | None = None):
    """跟首頁「本週＋下週重點大事」同一份（scripts/build_home.py week_events）→ [{"d", "cat", "text", "hi"}]"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_home
    wk = build_home.week_events(ROOT / "data", load("exdiv.json", {}) or {}, today, end)
    return [{**i, "d": day["d"]} for day in wk["days"] for i in day["items"]]


def _event_line(m, e, show_date=True):
    d = date.fromisoformat(e["d"])
    parts = [("★" if e.get("hi") else "") + CAT_ICON.get(e["cat"], "・"), f"{d.month}/{d.day}（{WEEK[d.weekday()]}）" if show_date else "", e["text"]]
    m.line(" ".join(x for x in parts if x), color=INK if e.get("hi") else FLAT, bold=bool(e.get("hi")))


def week_events_alert(dry: bool, force: bool = False) -> int:
    """週日晚上：接下來兩週（本週、下週）的重點大事"""
    now = datetime.now(TPE_TZ)
    today = now.date()
    if today.weekday() != 6 and not force:
        print("重點大事週日晚上發")
        return 0
    try:
        state = json.loads(WEEK_EVENTS_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if today.isoformat() in state["sent"] and not force:
        print("這週的重點大事已發過")
        return 0
    start = today if force else today + timedelta(days=1)   # 週日發：從明天（週一）開始；預覽從今天
    wk1_end_ = start + timedelta(days=6 - start.weekday())
    evs = _week_events(start, wk1_end_ + timedelta(days=7))
    wk1_end = start + timedelta(days=6 - start.weekday())
    wk2_end = wk1_end + timedelta(days=7)
    m = Msg(("【預覽】" if force else "") + "🗓️ 本週／下週重點大事", f"{start.month}/{start.day}～{wk2_end.month}/{wk2_end.day}・★ 是對台股影響較大的",
            accent="#0E7490", url=f"{SITE}/us-events/", button="開啟美國事件夜盤")
    for lab, a, b in (("本週", start, wk1_end), ("下週", wk1_end + timedelta(days=1), wk2_end)):
        xs = [e for e in evs if a.isoformat() <= e["d"] <= b.isoformat()]
        m.section(f"{lab}（{a.month}/{a.day}～{b.month}/{b.day}）", f"{len(xs)} 件")
        if not xs:
            m.line("沒有排定的重點事件", color=FLAT)
        for e in xs[:30]:
            _event_line(m, e)
        if len(xs) > 30:
            m.line(f"…另有 {len(xs) - 30} 件，見首頁", color=FLAT)
    m.note("和首頁「本週＋下週重點大事」同一份；時間都是台灣時間，美股財報「盤後」＝台灣隔天清晨。"
           "央行理監事會等沒有固定規則的可加在 config/events_manual.json。")
    print(m.text())
    if dry:
        return 0
    if not send(m):
        print("（沒有設定任何推播管道，只印出內容）")
    if not force:
        state["sent"] = sorted(set(state["sent"]) | {today.isoformat()})[-30:]
        WEEK_EVENTS_STATE.parent.mkdir(parents=True, exist_ok=True)
        WEEK_EVENTS_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


EXPO_STATE = ROOT / "data" / "notify" / "expo-sent.json"
EXPO_AHEAD = 14   # ★ 展會開幕前幾天先提醒一次


def expo_due(events: list[dict], today: date, sent: list[str]) -> list[tuple[str, str, dict]]:
    """今天要提醒的展會 → [(key, 階段, 展會)]。階段：eve＝開幕前最後一個交易日（全部都推）、ahead＝開幕前 14 天內第一次（只有 ★）、
    changed＝官網找不到原本的日期。key 含開幕日，日期改了會重新提醒"""
    out = []
    t = today.isoformat()
    for e in events:
        if not e.get("start"):
            continue
        base = f"{e['id']}|{e['start']}"
        if (e.get("check") or {}).get("state") == "changed" and t < e["start"] and f"{base}|changed" not in sent:
            out.append((f"{base}|changed", "changed", e))
        if e["eve"] <= t < e["start"]:
            if f"{base}|eve" not in sent:
                out.append((f"{base}|eve", "eve", e))
        elif e["hi"] and t < e["eve"] and today >= date.fromisoformat(e["start"]) - timedelta(days=EXPO_AHEAD) and f"{base}|ahead" not in sent:
            out.append((f"{base}|ahead", "ahead", e))
    return out


def expo_alert(dry: bool, force: bool = False) -> int:
    """概念股展會提醒（每天傍晚；只發 Telegram）：★ 開幕前 14 天一次、開幕前最後一個交易日一次；官網日期字樣不見了也提醒"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_expo
    today = datetime.now(TPE_TZ).date()
    evs = build_expo.load_events(ROOT / "data")["events"]
    try:
        state = json.loads(EXPO_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    due = expo_due(evs, today, state["sent"])
    if force and not due:
        due = [("", "ahead", e) for e in evs if e.get("start") and e["start"] > today.isoformat()][:3]
    if not due:
        print("今天沒有要提醒的展會")
        return 0
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}（{WEEK[date.fromisoformat(d).weekday()]}）"  # noqa: E731
    m = Msg(("【預覽】" if force else "") + "🎪 概念股展會提醒", f"{len(due)} 則", accent="#DB2777", url=f"{SITE}/expo/", button="開啟展會行事曆")
    for lab, stage in (("⚠️ 日期可能有變", "changed"), ("下一個交易日前開幕", "eve"), (f"{EXPO_AHEAD} 天內開幕", "ahead")):
        for _, s, e in due:
            if s != stage:
                continue
            left = (date.fromisoformat(e["start"]) - today).days
            m.section(("★" if e["hi"] else "") + e["name"], f"{lab}・還有 {left} 天")
            m.kv("日期", f"{md(e['start'])}～{md(e['end'])}・{e['place']}")
            if s == "changed":
                m.line("官網上找不到原本的日期字樣，可能改期或改版，請以官網為準", color=INK)
                continue
            m.kv("題材", e["theme"])
            img = "、".join(f"{x['name']} {x['code']}" for x in e["stocks"] if x["img"])
            add = "、".join(f"{x['name']} {x['code']}" for x in e["stocks"] if not x["img"])
            if img:
                m.kv("概念股", img)
            if add:
                m.kv("補充" if img else "相關股", add)
            if e["status"] == "tentative" or e.get("note"):
                m.line(("日期待再確認：" if e["status"] == "tentative" else "") + (e.get("note") or ""), color=FLAT)
    m.note("展會是題材時間表，不是買賣訊號；概念股多半是依主要業務對應，不等於參展名單。海外展是當地日期。")
    print(m.text())
    if dry:
        return 0
    if not send_telegram(m):
        print("（沒有送出）")
        return 0   # 不記已發，明天再試
    if not force:
        state["sent"] = (state["sent"] + [k for k, _, _ in due])[-300:]
        EXPO_STATE.parent.mkdir(parents=True, exist_ok=True)
        EXPO_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


USEV_STATE = ROOT / "data" / "notify" / "usevent-sent.json"


def us_event_alert(dry: bool, force: bool = False) -> int:
    """隔天晚上（夜盤）有美國重大事件 → 前一天傍晚推 LINE：時間、預估／前值、歷史上公布後台指期夜盤怎麼走"""
    doc = load("us-events.json", {}) or {}
    now = datetime.now(TPE_TZ)
    tomorrow = (now.date() + timedelta(days=1)).isoformat()

    def night_of(t: str) -> str:
        x = datetime.fromisoformat(t)
        return (x.date() if x.hour >= 15 else x.date() - timedelta(days=1)).isoformat()  # 凌晨的（FOMC）算前一天晚上的夜盤
    ups = [u for u in doc.get("upcoming") or [] if night_of(u["t"]) == tomorrow or (force and night_of(u["t"]) >= now.date().isoformat())]
    if force:
        ups = ups[:3]
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import us_market
    mk = us_market.status(date.fromisoformat(tomorrow))
    mk = mk if mk and mk[0] in ("closed", "early") else None
    if not ups and not mk:
        print(f"{tomorrow} 晚上沒有美國重大事件")
        return 0
    try:
        state = json.loads(USEV_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    keys = [f"{u['key']}|{u['t']}" for u in ups] + ([f"usmkt|{tomorrow}"] if mk else [])
    if not force and all(k in state["sent"] for k in keys):
        print("已推過")
        return 0
    kinds, stats = doc.get("kinds") or {}, doc.get("stats") or {}
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    wk = "一二三四五六日"
    when = lambda t: f"{md(t)}（{wk[datetime.fromisoformat(t).weekday()]}）{t[11:16]}"  # noqa: E731
    mk_name = (f"美股休市（{mk[1]}）" if mk[0] == "closed" else f"美股提早收盤（{mk[1]}）") if mk else None
    names = "、".join(([mk_name] if mk_name else []) + list(dict.fromkeys(kinds.get(u["key"], u["key"]) for u in ups)))
    m = Msg(("【預覽】" if force else "") + f"🇺🇸 明晚美國重大事件：{names}", f"台指期夜盤 {md(tomorrow)} 晚上・歷史走勢參考",
            accent="#B91C1C", url=f"{SITE}/us-events/", button="開啟美國事件夜盤")
    if mk and mk[0] == "closed":
        m.section("美股休市", mk[1])
        m.line("美股沒開：夜盤「美股段突破」訊號暫停（回測的區間是美股開盤後 20 分鐘，休市不適用）", color=INK)
        m.line("台指期夜盤照常交易，但量少、容易被單筆大單拉動；隔天早上的大小型股預測會把美股漲跌當成 0", color=FLAT)
    elif mk:
        m.section("美股提早收盤", mk[1])
        m.line(f"美東 13:00 收盤＝台灣 {us_market.tw_close_hour(date.fromisoformat(tomorrow)):02d}:00；夜盤突破訊號照發，但建議那時就平倉（之後流動性很差）", color=INK)
    infl = {"cpi", "ppi", "pce"}
    for u in ups:
        k = u["key"]
        m.section(kinds.get(k, k), when(u["t"]))
        if u.get("period"):
            m.kv("數據期間", u["period"])
        if k == "fomc":
            if u.get("previous") is not None:
                m.kv("目前利率", f"{u['previous']}%")
        elif u.get("forecast") is not None or u.get("previous") is not None:
            m.kv(u.get("main") or "預估／前值", f"預估 {u.get('forecast') if u.get('forecast') is not None else '—'}・前值 {u.get('previous') if u.get('previous') is not None else '—'}")
        st_ = stats.get(k)
        if st_:
            a = st_["all"]
            m.kv(f"歷史 {a['n']} 次・公布後 30 分平均波動", f"{a['abs30']:.2f}%" if a.get("abs30") is not None else "—")
            hi, lo = ("升息", "降息") if k == "fomc" else (("高於預期（通膨升溫）", "低於預期（通膨降溫）") if k in infl else ("高於預期", "低於預期"))
            for g, lab in (("beat", hi), ("miss", lo)):
                b = st_.get(g) or {}
                if b.get("n") and b.get("r60") is not None:
                    m.kv(f"　{lab}（{b['n']} 次）60 分後", f"{b['r60']:+.2f}%・上漲 {b['up60']:.0f}%" if b.get("up60") is not None else f"{b['r60']:+.2f}%",
                         color=sign_tone(b["r60"]))
        last = next((e for e in doc.get("events") or [] if e["key"] == k), None)
        if last:
            m.kv(f"上次 {md(last['t'])}", f"實際 {last.get('actual')}／預估 {last.get('forecast')}・60 分後 {last['r60']:+.2f}%" if last.get("r60") is not None and k != "fomc"
                 else (f"60 分後 {last['r60']:+.2f}%" if last.get("r60") is not None else "—"), color=sign_tone(last.get("r60")))
    m.note("漲跌是台指期夜盤相對公布前一刻；2020/3 起統計。歷史平均不代表這次方向，公布前後波動放大，注意部位與停損。")
    print(m.text())
    if dry:
        return 0
    if force:
        send(m)
        return 0
    if not send(m):
        print("（沒有設定任何推播管道，只印出內容）")
    state["sent"] = (state["sent"] + [k for k in keys if k not in state["sent"]])[-100:]
    USEV_STATE.parent.mkdir(parents=True, exist_ok=True)
    USEV_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


DTREV_STATE = ROOT / "data" / "notify" / "daytrade-review-sent.json"


def daytrade_review_alert(dry: bool, force: bool = False) -> int:
    """當沖復盤（收盤行情到了就推）：今天推薦的標的開盤空、收盤補的結果，近 20 天實績，以及最近的參數調整"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import daytrade_lab as lab
    j = json.loads(lab.JOURNAL.read_text(encoding="utf-8")) if lab.JOURNAL.exists() else {}
    days = [d for d in sorted(j) if j[d].get("result")]
    if not days:
        print("還沒有可以復盤的日子")
        return 0
    d = days[-1]
    try:
        state = json.loads(DTREV_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {"sent": []}
    if not force and (d in state["sent"] or d != datetime.now(TPE_TZ).date().isoformat()):
        print(f"{d} 已推過或不是今天")
        return 0
    md = lambda x: f"{int(x[5:7])}/{int(x[8:10])}"  # noqa: E731
    res = j[d]["result"]
    m = Msg(("【預覽】" if force else "") + "📋 當沖復盤", f"{md(d)}（週{WEEK[date.fromisoformat(d).weekday()]}）・開盤空、收盤補・扣成本 {lab.COST}%",
            accent="#0F766E", url=f"{SITE}/daytrade-review/", button="開啟當沖復盤")
    tot = []
    for k in ("g85", "dtFade", "gWeak", "luLock"):
        rows = res.get(k)
        if rows is None or k in DROPPED_DT:
            continue
        trig = [r for r in rows if r.get("trig")]
        avg = sum(r["net"] for r in trig) / len(trig) if trig else None
        tot += [r["net"] for r in trig]
        m.section(lab.NAMES[k], f"{len(trig)}/{len(rows)} 檔觸發" + (f"・平均 {avg:+.2f}%" if avg is not None else ""))
        if rows:
            m.cols("開盤跳空", "空單淨損益")
        for r in rows:
            if r.get("net") is None:
                m.stock(r["name"], r["code"], "—", r.get("status", ""), color=FLAT)
                continue
            mark = "—" if not r["trig"] else ("✅" if r["net"] > 0 else "❌")
            m.stock(r["name"], r["code"], f"{r['gap']:+.1f}%", f"{mark} {r['net']:+.2f}%" if r["trig"] else "未觸發",
                    color=(sign_tone(-r["net"]) if r["trig"] else FLAT),
                    sub=f"開 {r['open']:g}・高 {r['high']:g}（{r['mae']:+.1f}%）・收 {r['close']:g}")
        if not rows:
            m.line("沒有推薦標的", color=FLAT)
        lv = lab.live_stats(j, k)
        if k == "luLock":
            for t_ in "AB":
                lt = lab.live_stats(j, k, 60, t_)
                if lt["n"]:
                    m.kv(f"{t_} 級近 {lt['days']} 個交易日", f"{lt['n']} 筆・平均 {lt['avg']:+.2f}%・勝率 {lt['win']:.0f}%", color=sign_tone(-lt["avg"]))
        if lv["n"]:
            m.kv(f"近 {lv['days']} 個交易日實績", f"{lv['n']} 筆・平均 {lv['avg']:+.2f}%・勝率 {lv['win']:.0f}%・累計 {lv['sum']:+.1f}%", color=sign_tone(-lv["avg"]))
    if tot:
        m.section("今天合計", f"{len(tot)} 筆・平均 {sum(tot) / len(tot):+.2f}%・{sum(1 for x in tot if x > 0)} 賺 {sum(1 for x in tot if x <= 0)} 賠")
    P = lab.params()
    recent = [h for h in P["history"] if h["date"] >= (date.fromisoformat(d) - timedelta(days=7)).isoformat()]
    for h in recent:
        diff = "、".join(f"{k} {h['from'].get(k)}→{v}" for k, v in h["to"].items() if h["from"].get(k) != v)
        m.kv(f"🔧 {md(h['date'])} 調整 {lab.NAMES[h['strategy']]}", diff, color="#0F766E")
    m.note("損益＝放空開盤價、收盤價回補（未計滑價）；85g 只有開盤落在設定區間才算觸發。參數每週六用近 120 個交易日回測檢討，"
           "前後半段都比較好、整體至少多 0.1% 才調整。" + ("（這天是回補模擬，不是實際推播的名單）" if j[d].get("sim") else ""))
    print(m.text())
    if dry:
        return 0
    if force:
        send_telegram(m)
        return 0
    if not send_telegram(m):
        print("（沒有設定任何推播管道，只印出內容）")
    state["sent"] = (state["sent"] + [d])[-60:]
    DTREV_STATE.parent.mkdir(parents=True, exist_ok=True)
    DTREV_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--flush", action="store_true", help="把 NOTIFY_BATCH 批次裡的通知合併成一次推送")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--insider-alert", action="store_true")
    ap.add_argument("--insider-month-alert", action="store_true")
    ap.add_argument("--buyback-alert", action="store_true", help="最新一日宣告庫藏股的公司")
    ap.add_argument("--intel-alert", action="store_true")
    ap.add_argument("--brief-urgent", action="store_true", help="🚨 特別重要的新聞即時推（brief-urgent.yml 每 30 分鐘；加 --preview 發最近 24 小時前 3 則）")
    ap.add_argument("--brief-alert", action="store_true", help="📰 每日重要資訊快報（每天 07:00 後第一次執行發；加 --preview 立刻發預覽）")
    ap.add_argument("--strategy-alert", action="store_true")
    ap.add_argument("--turnover-alert", action="store_true")
    ap.add_argument("--exdiv-alert", action="store_true", help="除權息黑K：明天除息的放空候選與明天要回補的部位")
    ap.add_argument("--daytrade-review", action="store_true", help="當沖復盤：收盤後推今天推薦標的的結果（加 --preview 立刻發預覽）")
    ap.add_argument("--week-events", action="store_true", help="週日晚上：本週／下週重點大事（加 --preview 立刻發預覽）")
    ap.add_argument("--expo-alert", action="store_true", help="概念股展會提醒：★ 開幕前 14 天、開幕前最後一個交易日（每天傍晚；加 --preview 立刻發預覽）")
    ap.add_argument("--us-event-alert", action="store_true", help="隔天晚上有美國重大事件就推（每天傍晚；加 --preview 立刻發預覽）")
    ap.add_argument("--settlement-alert", action="store_true", help="結算策略：每月結算前一週週五晚上推控盤排行（加 --preview 立刻發預覽）")
    ap.add_argument("--holders-lens-alert", action="store_true", help="籌碼透視鏡：集保新一週資料抓到後發一次（加 --preview 立刻發預覽）")
    ap.add_argument("--risk-alert", action="store_true", help="市場風險警示：風險溫度偏高、指標達警戒／危險、VIX 暴漲、信用利差擴大、科技廠隱含 CDS 跳升")
    ap.add_argument("--etf-alert", action="store_true", help="每日 ETF 持股變化摘要（週一到五 20:00；加 --preview 立刻發預覽）")
    ap.add_argument("--rebalance-alert", action="store_true", help="ETF 換股預估（週一到五 19:00；加 --preview 立刻發預覽）")
    ap.add_argument("--new-high-alert", action="store_true", help="新高法：合格買點、等買點、明天到期（併入 22:00 晚間總結；加 --preview 立刻發預覽）")
    ap.add_argument("--bookbuild-alert", action="store_true", help="詢圈／競拍：兩週內的可轉債與股票承銷（併入 22:00 晚間總結；加 --preview 立刻發預覽）")
    ap.add_argument("--options-alert", action="store_true", help="美股異常大額選擇權（併入 08:00 盤前推送；加 --preview 立刻發預覽）")
    ap.add_argument("--commodity-alert", action="store_true", help="商品報價大幅異動（併入 08:00 盤前推送；加 --preview 立刻發預覽）")
    ap.add_argument("--index-alert", action="store_true", help="被動式 ETF 指數調整：生效前 5 個交易日內提醒一次（週一到五 19:00；加 --preview 立刻發預覽）")
    ap.add_argument("--broker-alert", action="store_true", help="重點分點當日買賣超 ≥ 5000 萬（週一到五 20:00；加 --preview 立刻發預覽）")
    ap.add_argument("--trust-flow-alert", action="store_true", help="投信買賣盤拆解：主動／被動 ETF／其他基金（週一到五晚上；加 --preview 立刻發預覽）")
    ap.add_argument("--research-daily", action="store_true", help="🔬 每日研究結果（每天 08:00；讀 data/research/ideas/index.json；加 --preview 重推最新一天）")
    ap.add_argument("--ideas-alert", action="store_true", help="每日策略想法報告摘要（報告合併進 main 後發 Telegram；加 --preview 重發最新一份）")
    ap.add_argument("--active-alert", action="store_true", help="主動 ETF 停損＋融資斷頭（週一到五晚上；加 --preview 立刻發預覽）")
    ap.add_argument("--theme-ignite", action="store_true", help="族群點火（今天 RS 第一次創一年新高的族群；沒有就不發）")
    ap.add_argument("--dt-eve", action="store_true", help="當沖清單前一晚預覽（週一到五 21:00；加 --preview 不檢查資料與時間）")
    ap.add_argument("--g85-alert", action="store_true", help="85g 當沖標的（週一到五 08:30；加 --preview 立刻發預覽）")
    ap.add_argument("--morning", action="store_true", help="盤前快報：台指期夜盤、美股主要指數、類股龍頭與台股預估（08:00 發）")
    ap.add_argument("--preview", action="store_true", help="不管有沒有推過，把每日戰報、策略、高週轉三張卡片各發一次（測試排版用）")
    a = ap.parse_args()
    if a.flush:
        flush()
        return 0
    if a.check:
        return check()
    if a.insider_alert:
        return insider_alert(a.dry_run)
    if a.insider_month_alert:
        return insider_month_alert(a.dry_run)
    if a.trust_flow_alert:
        return trust_flow_alert(a.dry_run, force=a.preview)
    if a.holders_lens_alert:
        return holders_lens_alert(a.dry_run, force=a.preview)
    if a.ideas_alert:
        return ideas_alert(a.dry_run, force=a.preview)
    if a.research_daily:
        return research_daily_alert(a.dry_run, force=a.preview)
    if a.buyback_alert:
        return buyback_alert(a.dry_run)
    if a.brief_urgent:
        return brief_urgent_alert(a.dry_run, force=a.preview)
    if a.brief_alert:
        return brief_alert(a.dry_run, force=a.preview)
    if a.intel_alert:
        return intel_alert(a.dry_run)
    if a.strategy_alert:
        return strategy_alert(a.dry_run)
    if a.turnover_alert:
        return turnover_alert(a.dry_run)
    if a.broker_alert:
        return broker_alert(a.dry_run, force=a.preview)
    if a.rebalance_alert:
        return rebalance_alert(a.dry_run, force=a.preview)
    if a.index_alert:
        return index_alert(a.dry_run, force=a.preview)
    if a.bookbuild_alert:
        return bookbuild_alert(a.dry_run, force=a.preview)
    if a.new_high_alert:
        return new_high_alert(a.dry_run, force=a.preview)
    if a.commodity_alert:
        return commodity_alert(a.dry_run, force=a.preview)
    if a.options_alert:
        return options_alert(a.dry_run, force=a.preview)
    if a.active_alert:
        return active_alert(a.dry_run, force=a.preview)
    if a.dt_eve:
        return dt_eve_run(a.dry_run, force=a.preview)
    if a.theme_ignite:
        return theme_ignite_alert(a.dry_run, force=a.preview)
    if a.g85_alert:
        return g85_alert(a.dry_run, force=a.preview)
    if a.morning:
        return morning_brief(a.dry_run, force=a.preview)
    if a.etf_alert:
        return etf_alert(a.dry_run, force=a.preview)
    if a.exdiv_alert:
        return exdiv_alert(a.dry_run, force=a.preview)
    if a.risk_alert:
        return risk_alert(a.dry_run, force=a.preview)
    if a.daytrade_review:
        return daytrade_review_alert(a.dry_run, force=a.preview)
    if a.week_events:
        return week_events_alert(a.dry_run, force=a.preview)
    if a.expo_alert:
        return expo_alert(a.dry_run, force=a.preview)
    if a.us_event_alert:
        return us_event_alert(a.dry_run, force=a.preview)
    if a.settlement_alert:
        return settlement_alert(a.dry_run, force=a.preview)
    if a.preview:
        msg = compose()
        msg.title = "【預覽】" + msg.title
        print(msg.text())
        if not a.dry_run:
            send(msg)
        strategy_alert(a.dry_run, force=True)
        turnover_alert(a.dry_run, force=True)
        return 0
    msg = compose()
    print(msg.text())
    if a.dry_run:
        return 0
    if not send(msg):
        print("\n（沒有設定任何推播管道，只印出內容。設定方式見本檔開頭說明。）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

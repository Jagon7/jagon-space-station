#!/usr/bin/env python3
"""
用新聞驗證族群分類（2026-12-14 使用者提議：「族群分類可以去爬新聞」）
來源：鉅亨網公開搜尋 API（api.cnyes.com/media/api/v1/search，fetch_intel.py 也在用；不登入、不爬付費內容），每次間隔 0.5 秒
做法（每檔股票）：
  1 用股票名稱搜尋，最多 PAGES 頁（每頁 20 則），只留「真的提到這檔」的句子（含「名稱(代號-TW)」、或名稱＋代號都在句中、或名稱在標籤）
  2 同句共同提及：句中其他 (dddd-TW) 代號、以及標籤裡的股票名稱 → 同業清單（新聞把誰跟誰放在一起講）
  3 關鍵字：族群名稱／細產業名稱有沒有出現在這些句子
判定（每個「股票－族群」）：
  支持＝同句同業中屬於這個族群的比例 ≥ 20%，或關鍵字出現 ≥ 2 次
  不支持＝同句同業提及 ≥ 15 次、屬於這個族群的 < 5%、關鍵字 0 次
  其他＝資料不足
輸出：data/research/industry_news/cache/<代號>.json（原始句子快取，可續跑）、data/research/industry_news/verify.json、docs/research/industry_news.md
用法：python scripts/research_industry_news.py [--fetch] [--report]   （沒參數＝兩個都做）
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import theme_groups as tg  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "research" / "industry_news"
CACHE = OUT / "cache"
DOC = ROOT / "docs" / "research" / "industry_news.md"
PAGES = 3
MAX_PEERS = 3                                      # 一句提到超過 3 檔同業＝盤勢清單，不算
MIN_PEERS = 8                                      # 同業提及少於這個數 → 資料不足
NOISE = re.compile(r"漲停|跌停|處置|買超|賣超|盤中速報|盤後|漲幅|跌幅|權值股|大漲|大跌|上漲|下跌|紅盤|綠盤|開高|開低|走高|走低|法人|融資|融券|成交")
UA = {"User-Agent": "Mozilla/5.0 (research; industry classification check)"}
S = requests.Session()


def names() -> dict:
    out = {}
    for fp in sorted((DATA / "fund" / "revenue").glob("20*.json"))[-3:]:
        for c, v in json.loads(fp.read_text(encoding="utf-8")).items():
            if isinstance(v, list) and v and v[0]:
                out[c] = str(v[0]).strip()
    return out


def universe() -> set:
    s = set()
    for g in (tg.groups(), tg.groups(clean=True), tg.groups(filter_only=True)):
        for cs in g.values():
            s |= set(cs)
    return s


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&nbsp;", " ", html or ""))


def fetch_one(code: str, name: str) -> dict:
    sents, peers, n_items = [], Counter(), 0
    tagnames = Counter()
    for p in range(1, PAGES + 1):
        d = None
        for k in range(3):
            try:
                r = S.get("https://api.cnyes.com/media/api/v1/search", params={"q": name, "limit": 20, "page": p}, headers=UA, timeout=30)
                if r.status_code == 200:
                    d = r.json()
                    break
            except (requests.RequestException, ValueError):
                pass
            time.sleep(2 * (k + 1))
        time.sleep(0.5)
        items = ((d or {}).get("items") or {}).get("data") or []
        for it in items:
            if it.get("payment"):
                continue                                   # 付費內容不用
            txt = _text(it.get("title", "")) + "。" + _text(it.get("content", ""))
            kw = it.get("keyword") or []
            hit = False
            for s in re.split(r"[。；！？\n]", txt):
                if f"{code}-TW" in s or (name in s and code in s) or (name in s and len(name) >= 3):
                    sents.append(s.strip()[:200])
                    hit = True
                    for pc in re.findall(r"\((\d{4})-TW\)", s):
                        if pc != code:
                            peers[pc] += 1
            if hit or name in kw:
                n_items += 1
                for k2 in kw:
                    if k2 != name:
                        tagnames[k2] += 1
        last = ((d or {}).get("items") or {}).get("last_page") or 1
        if p >= last:
            break
    return {"code": code, "name": name, "items": n_items, "sents": sents[:300], "peers": dict(peers), "tags": dict(tagnames)}


def fetch(codes: list, nm: dict):
    CACHE.mkdir(parents=True, exist_ok=True)
    todo = [c for c in codes if not (CACHE / f"{c}.json").exists() and nm.get(c)]
    print(f"要抓 {len(todo)} 檔（已有 {len(codes) - len(todo)}）", flush=True)
    for i, c in enumerate(todo):
        try:
            rec = fetch_one(c, nm[c])
        except Exception as e:  # noqa: BLE001
            print("失敗", c, repr(e)[:120], flush=True)
            continue
        (CACHE / f"{c}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        if i % 50 == 0:
            print(f"{i}/{len(todo)} {c}{nm[c]} 新聞 {rec['items']}、句子 {len(rec['sents'])}、同業 {sum(rec['peers'].values())}", flush=True)


def _kw(g: str, leaves: dict) -> set:
    ks = {g} | set(leaves.get(g, ()))
    out = set()
    for k in ks:
        k2 = re.sub(r"(相關|產業|業|類)$", "", k)
        out |= {k, k2}
    return {k for k in out if len(k) >= 2}


def report(nm: dict):
    ind = json.loads((DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"]
    leafnames = defaultdict(set)                      # 族群名 → 細產業名（找關鍵字用）
    G = {"filter": tg.groups(filter_only=True), "clean": tg.groups(clean=True)}
    for gset in G.values():
        for g, cs in gset.items():
            for v in ind.values():
                for l in v["leaves"].values():
                    if len(set(l.get("codes") or []) & set(cs)) >= max(2, len(cs) // 2):
                        leafnames[g].add(l["name"])
    name2code = {v: k for k, v in nm.items() if len(v) >= 2}
    rec = {}
    for fp in CACHE.glob("*.json"):
        r = json.loads(fp.read_text(encoding="utf-8"))
        pe = Counter()                               # 從原句重算：排除清單句與盤勢句（台達電被判不支持電源的教訓）
        for s in r["sents"]:
            pcs = {pc for pc in re.findall(r"(\d{4})-TW", s) if pc != r["code"]}
            if not pcs or len(pcs) > MAX_PEERS or NOISE.search(s):
                continue
            pe.update(pcs)
        r["peerAll"] = pe
        rec[r["code"]] = r
    res = {}
    for kind, gset in G.items():
        rows = []
        for g, cs in gset.items():
            kws = _kw(g, leafnames)
            mem = set(cs)
            for c in cs:
                r = rec.get(c)
                if not r:
                    rows.append({"group": g, "code": c, "verdict": "沒抓到"})
                    continue
                pe = r["peerAll"]
                tot = sum(pe.values())
                ing = sum(n for p, n in pe.items() if p in mem)
                txt = "。".join(r["sents"])
                kh = sum(txt.count(k) for k in kws)
                share = ing / tot if tot else None
                if (share is not None and share >= 0.2) or kh >= 2:
                    v = "支持"
                elif tot >= MIN_PEERS and (share or 0) < 0.05 and kh == 0:
                    v = "不支持"
                else:
                    v = "資料不足"
                top = [p for p, _ in pe.most_common(6)]
                best = Counter()
                for g2, cs2 in gset.items():
                    s2 = set(cs2)
                    best[g2] = sum(n for p, n in pe.items() if p in s2)
                rows.append({"group": g, "code": c, "name": nm.get(c), "verdict": v, "peerShare": share, "peerTotal": tot, "kwHits": kh,
                             "topPeers": [f"{p}{nm.get(p, '')}" for p in top],
                             "newsGroups": [f"{g2}（{n}）" for g2, n in best.most_common(3) if n],
                             "example": next((s for s in r["sents"] if 2 <= len(re.findall(r"\d{4}-TW", s)) <= MAX_PEERS + 1 and not NOISE.search(s)), r["sents"][0] if r["sents"] else "")[:120]})
        res[kind] = rows
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "verify.json").write_text(json.dumps(res, ensure_ascii=False, indent=0, default=float), encoding="utf-8")
    cfg = json.loads((ROOT / "config" / "us_themes.json").read_text(encoding="utf-8"))
    used = {g for t in cfg["themes"] for g in t.get("tw", [])}
    L = ["# 用新聞驗證族群分類", "", f"> `scripts/research_industry_news.py` 產生；來源：鉅亨網公開搜尋 API（每檔最近約 {PAGES * 20} 則新聞）。",
         f"> 支持＝新聞同句提到的同業 ≥ 20% 在這個族群，或族群關鍵字出現 ≥ 2 次；不支持＝同句同業 ≥ {MIN_PEERS} 次但 < 5% 在這個族群、關鍵字 0 次。同業只算一句最多 {MAX_PEERS} 檔、且不含漲跌／籌碼字眼的句子（排除盤勢清單）。", "",
         "**結論（2026-12-14 人工複核）**：新聞同句共現雜訊大（集團股列表、表格相鄰欄、多產業公司），"
         "下表「不支持」多數經人工看是誤判（例：遠東新被列銀行同業、奇鋐／健策本來就跨散熱與機殼／導線架）。"
         "此表只當人工複核清單，**不自動寫進 config/industry_override.json**。", ""]
    for kind, title, only in (("clean", "美股族群熱度對應台股用的族群（clean 模式）", used), ("filter", "上線策略用的族群（族群最弱勢、族群點火；filter_only）", None)):
        rows = [r for r in res[kind] if (only is None or r["group"] in only)]
        cnt = Counter(r["verdict"] for r in rows)
        L += [f"## {title}", "", "判定分布：" + "、".join(f"{k} {v}" for k, v in cnt.most_common()), "",
              "| 族群 | 股票 | 同句同業在族群比例 | 同業提及 | 關鍵字 | 新聞最常把它放在 | 例句 |", "|---|---|---|---|---|---|---|"]
        for r in sorted((r for r in rows if r["verdict"] == "不支持"), key=lambda r: (r["group"], r["code"])):
            L.append(f"| {r['group']} | {r['code']} {r['name']} | {(r['peerShare'] or 0) * 100:.0f}% | {r['peerTotal']} | {r['kwHits']} | "
                     f"{'、'.join(r['newsGroups'])} | {r['example'].replace('|', '／')} |")
        L.append("")
    DOC.write_text("\n".join(L), encoding="utf-8")
    print("→", DOC, {k: Counter(r["verdict"] for r in v) for k, v in res.items()})


def main():
    nm = names()
    a = set(sys.argv[1:])
    if not a or "--fetch" in a:
        fetch(sorted(universe()), nm)
    if not a or "--report" in a:
        report(nm)


if __name__ == "__main__":
    main()

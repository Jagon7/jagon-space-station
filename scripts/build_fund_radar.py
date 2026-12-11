#!/usr/bin/env python3
"""
公告雷達：月營收、自結、法說會整併成一頁（/fund-radar）→ public/data/fund_radar.json

每一筆都給「好／偏好／普通／偏差／差」判讀，判讀依據都列出來：
  營收：年增率、月增率、年增率比前 3 個月平均高多少（加速／減速）、創幾個月新高、累計年增
    好＝年增 ≥ 30%、加速 ≥ 10 個百分點、月增 ≥ 0、創 36 個月新高（＝營收推播的條件）
    偏好＝年增 ≥ 20% 且加速 ≥ 5 個百分點；偏差＝年增 ≤ −10% 且減速 ≥ 5；差＝年增 ≤ −20% 且減速 ≥ 10
  自結：稅前淨利年增率（比去年同期自結，沒有就用去年同季季報）
    好＝年增 ≥ 30% 或轉虧為盈；差＝年減 ≥ 30% 或轉盈為虧
  法說：鉅亨網法說報導＋AI 摘要（含 Q&A）全文，算樂觀程度、跟上一次法說比、抓數字
    樂觀程度＝（正面字 − 負面字）÷（正面字 ＋ 負面字 ＋ 4），再換成「在近一年所有法說裡排第幾百分位」；跟上一次法說（同一家、相隔 ≥ 30 天）比差多少
    新出現／消失的關鍵字（例：這次多了「上修」、少了「供不應求」）；文中的年增／季增／毛利率數字；最近一個月營收年增、月增
    判讀＝分數加總（−2～+2）：用字百分位 ≥ 60% +2、≥ 40% +1、≥ 30% 0、≥ 15% −1、其他 −2；
    比上次法說掉 ≥ 0.3 −1、升 ≥ 0.3 +1；最近月營收年增 ≥ 30% +1、≤ −10% −1 → +2 好、+1 偏好、0 普通、−1 偏差、−2 差
    正負字合計 < 6（多半只有新聞標題）→ 不判讀
  ⚠ 關鍵字計分，不是逐字稿語意判讀（alphamemo 逐字稿有瀏覽器驗證，不能自動抓）
只收近 20 日均成交 ≥ 3,000 萬的股票；營收／自結只列「普通」以外的
"""
from __future__ import annotations

import json
import re
import statistics as st
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import fund_alert as FA

POS, NEG = FA.POS, FA.NEG
MIN_WORDS = 6   # 正面＋負面字少於 6 個（多半只有一兩則新聞標題）→ 資料太少，不判讀
NUM_RE = re.compile(r"(年增|年減|季增|季減|月增|月減|毛利率|營益率|營業利益率|EPS|每股盈餘)[^，。；、\d−-]{0,6}([−-]?\d+(?:\.\d+)?)\s*(%|％|個百分點|元|成|倍)?")


def _v(yoy, acc):
    if yoy is None or acc is None:
        return "普通"
    if yoy >= 0.30 and acc >= 0.10:
        return "好"
    if yoy >= 0.20 and acc >= 0.05:
        return "偏好"
    if yoy <= -0.20 and acc <= -0.10:
        return "差"
    if yoy <= -0.10 and acc <= -0.05:
        return "偏差"
    return "普通"


def rev_rows(liq: dict, hist: dict) -> tuple[str | None, list[dict]]:
    if not hist:
        return None, []
    months = sorted(hist)[-2:]
    out = []
    for m in months:
        before = [x for x in sorted(hist) if x < m]
        for c, v in hist[m].items():
            rev = v[3]
            ly = v[4] if v[4] else (hist.get(FA._ym_add(m, -12), {}).get(c) or [None] * 5)[3]
            if not rev or not ly or ly <= 0 or rev <= 0 or liq.get(c, 0) < FA.MIN_VAL:
                continue
            yoy = rev / ly - 1
            prev = (hist.get(FA._ym_add(m, -1), {}).get(c) or [None] * 5)[3]
            mom = rev / prev - 1 if prev else None
            py = [hist[x][c][3] / hist[x][c][4] - 1 for x in before[-3:] if c in hist[x] and hist[x][c][3] and hist[x][c][4] and hist[x][c][4] > 0]
            acc = yoy - st.mean(py) if len(py) == 3 else None
            past = [hist[x][c][3] for x in before[-FA.REV_LOOK:] if c in hist[x] and hist[x][c][3]]
            high = 0
            for x in reversed(past):
                if x >= rev:
                    break
                high += 1
            verdict = _v(yoy, acc)
            if verdict == "好" and not (mom is not None and mom >= 0 and high >= len(past) and len(past) >= 12):
                verdict = "偏好"
            if verdict == "普通":
                continue
            cum = v[5] / v[6] - 1 if v[5] and v[6] and v[6] > 0 else None
            why = [f"年增 {yoy:+.0%}", f"月增 {mom:+.0%}" if mom is not None else "月增 不知道",
                   f"前 3 月年增平均 {st.mean(py):+.0%}（{'加速' if acc >= 0 else '減速'} {abs(acc) * 100:.0f} 個百分點）" if acc is not None else "前 3 月 不知道"]
            if high >= 12:
                why.append(f"創 {high + 1} 個月新高" if high < len(past) else f"創 {len(past) + 1} 個月（有資料期間）新高")
            out.append({"code": c, "name": v[0], "ind": v[1], "month": m, "rev": rev, "yoy": yoy, "mom": mom, "acc": acc, "high": high,
                        "cum": cum, "verdict": verdict, "why": why, "note": (v[7] or "").strip()[:80]})
    order = {"好": 0, "偏好": 1, "偏差": 2, "差": 3}
    out.sort(key=lambda r: (r["month"] != months[-1], order[r["verdict"]], -(r["yoy"] or 0)))
    return months[-1], out


def self_rows(liq: dict) -> list[dict]:
    d = FA.DATA / "fund" / "selfreport"
    fs = sorted(d.glob("20*.json"))
    if not fs:
        return []
    sh = FA.shares()
    pick = [f for f in fs if "Q" not in f.stem][-2:] + [f for f in fs if "Q" in f.stem][-1:]
    out = []
    for f in pick:
        per = f.stem
        ly_per = f"{int(per[:4]) - 1}{per[4:]}"
        cur, ly = FA._load(f, {}) or {}, FA._load(d / f"{ly_per}.json", {}) or {}
        inc_ly = FA._load(FA.DATA / "fund" / "income" / f"{ly_per}.json", {}) or {} if "Q" in per else {}
        inc_prev = {}
        if "Q" in per and per[-1] != "1":
            inc_prev = FA._load(FA.DATA / "fund" / "income" / f"{int(per[:4]) - 1}Q{int(per[-1]) - 1}.json", {}) or {}
        for c, v in cur.items():
            pt = v[4]
            if pt is None or liq.get(c, 0) < FA.MIN_VAL:
                continue
            base, src = None, ""
            if c in ly and ly[c][4] is not None:
                base, src = ly[c][4], "去年同期自結"
            elif c in inc_ly and inc_ly[c][5] is not None:
                prev = (inc_prev.get(c) or [None] * 6)[5] if per[-1] != "1" else 0
                if prev is not None:
                    base, src = inc_ly[c][5] - prev, "去年同季季報"
            if base is None:
                continue
            yoy = pt / base - 1 if base > 0 else None
            if base <= 0 < pt:
                verdict, tag = "好", "轉虧為盈"
            elif pt <= 0 < base:
                verdict, tag = "差", "轉盈為虧"
            elif pt <= 0 and base <= 0:
                verdict, tag = ("偏好" if pt > base else "偏差"), ("虧損縮小" if pt > base else "虧損擴大")
            elif yoy >= 0.30:
                verdict, tag = "好", f"稅前年增 {yoy:+.0%}"
            elif yoy <= -0.30:
                verdict, tag = "差", f"稅前年減 {abs(yoy):.0%}"
            else:
                continue
            eps = pt * 1000 / sh[c] if sh.get(c) else None
            out.append({"code": c, "name": v[0], "per": per, "pt": pt, "base": base, "yoy": yoy, "verdict": verdict, "tag": tag,
                        "eps": eps, "src": src, "note": (v[6] or "").strip()[:80]})
    order = {"好": 0, "偏好": 1, "偏差": 2, "差": 3}
    out.sort(key=lambda r: (-int(r["per"].replace("Q", "").replace("-", "")[:6] or 0), order[r["verdict"]], -(r["yoy"] or 0)))
    return out


def _words(text: str, ws) -> Counter:
    return Counter({w: text.count(w) for w in ws if text.count(w)})


def _tone(p: int, n: int) -> float | None:
    """（正 − 負）÷（正 ＋ 負 ＋ 4）：字少的短新聞不會輕易到 ±1"""
    return (p - n) / (p + n + 4) if p + n else None


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[。；\n]", text) if 8 <= len(s.strip()) <= 160]


def conf_rows(today: str, hist: dict) -> list[dict]:
    items = (FA._load(FA.DATA / "intel" / "confnews.json", {}) or {}).get("items") or []
    by: dict = {}
    for it in items:
        if it.get("code"):
            by.setdefault((it["code"], it["date"]), []).append(it)
    evals = {}
    for (c, d), its in by.items():
        txt = " ".join((i.get("title") or "") + "。" + "。".join(i.get("points") or []) + "。" + (i.get("body") or "") for i in its)
        pw, nw = _words(txt, POS), _words(txt, NEG)
        p, n = sum(pw.values()), sum(nw.values())
        evals[(c, d)] = {"p": p, "n": n, "tone": _tone(p, n), "pw": pw, "nw": nw, "txt": txt, "its": its, "ai": any(i.get("kind") == "ai" for i in its)}
    cut = (date.fromisoformat(today) - timedelta(days=60)).isoformat()
    allt = sorted(e["tone"] for e in evals.values() if e["tone"] is not None and e["p"] + e["n"] >= MIN_WORDS)   # 近一年所有法說的樂觀程度，用來排百分位
    out = []
    for (c, d), e in evals.items():
        if d < cut:
            continue
        prevs = [x for x in evals if x[0] == c and x[1] <= (date.fromisoformat(d) - timedelta(days=30)).isoformat()]
        pk = max(prevs, key=lambda x: x[1]) if prevs else None
        pe = evals.get(pk) if pk else None
        delta = e["tone"] - pe["tone"] if pe and e["tone"] is not None and pe["tone"] is not None else None
        new_pos = sorted(set(e["pw"]) - set(pe["pw"])) if pe else []
        gone_pos = sorted(set(pe["pw"]) - set(e["pw"])) if pe else []
        new_neg = sorted(set(e["nw"]) - set(pe["nw"])) if pe else []
        nums = []
        for m in NUM_RE.finditer(e["txt"]):
            s = m.group(0).strip()
            if s not in nums:
                nums.append(s)
        ym = max((x for x in hist if x <= d[:7]), default=None)
        rv = (hist.get(ym) or {}).get(c) if ym else None
        r_yoy = rv[3] / rv[4] - 1 if rv and rv[3] and rv[4] and rv[4] > 0 else None
        prv = (hist.get(FA._ym_add(ym, -1)) or {}).get(c) if ym else None
        r_mom = rv[3] / prv[3] - 1 if rv and prv and rv[3] and prv[3] else None
        t = e["tone"]
        pct = sum(x <= t for x in allt) / len(allt) if t is not None and allt else None
        thin = e["p"] + e["n"] < MIN_WORDS
        basis = []
        if pct is None or thin:
            verdict = "普通"
            basis.append("正負字太少，不判讀")
        else:
            k = 2 if pct >= 0.6 else 1 if pct >= 0.4 else 0 if pct >= 0.3 else -1 if pct >= 0.15 else -2
            basis.append(f"用字樂觀程度第 {pct * 100:.0f} 百分位（{k:+d}）")
            if delta is not None and delta <= -0.3:
                k -= 1
                basis.append(f"比上次法說掉 {delta:.2f}（−1）")
            elif delta is not None and delta >= 0.3:
                k += 1
                basis.append(f"比上次法說升 {delta:+.2f}（+1）")
            if r_yoy is not None and r_yoy >= 0.30:
                k += 1
                basis.append(f"月營收年增 {r_yoy:+.0%}（+1）")
            elif r_yoy is not None and r_yoy <= -0.10:
                k -= 1
                basis.append(f"月營收年增 {r_yoy:+.0%}（−1）")
            verdict = {2: "好", 1: "偏好", 0: "普通", -1: "偏差", -2: "差"}[max(-2, min(2, k))]
        sents = _sentences(e["txt"])
        sc = [(sum(s.count(w) for w in POS) - sum(s.count(w) for w in NEG), s) for s in sents]
        best = [s for v, s in sorted(sc, key=lambda x: -x[0]) if v > 0][:3]
        worst = [s for v, s in sorted(sc, key=lambda x: x[0]) if v < 0][:3]
        its = e["its"]
        out.append({
            "code": c, "name": its[0].get("name") or c, "date": d, "verdict": verdict, "basis": basis, "thin": thin, "tone": t, "pct": None if thin else pct, "pos": e["p"], "neg": e["n"], "ai": e["ai"],
            "topPos": [w for w, _ in e["pw"].most_common(6)], "topNeg": [w for w, _ in e["nw"].most_common(6)],
            "prev": {"date": pk[1], "tone": pe["tone"], "pos": pe["p"], "neg": pe["n"]} if pe else None, "delta": delta,
            "newPos": new_pos, "gonePos": gone_pos, "newNeg": new_neg, "nums": nums[:8],
            "revMonth": ym, "revYoy": r_yoy, "revMom": r_mom, "good": best, "bad": worst,
            "titles": [i["title"] for i in its if i.get("title")][:3], "url": next((i["url"] for i in its if i.get("url")), None),
        })
    order = {"好": 0, "偏好": 1, "普通": 2, "偏差": 3, "差": 4}
    out.sort(key=lambda r: (r["date"]), reverse=True)
    out.sort(key=lambda r: (r["date"] < (date.fromisoformat(today) - timedelta(days=7)).isoformat(), order[r["verdict"]]))
    return out


def build(data_dir: Path, out_dir: Path):
    FA.DATA = Path(data_dir)
    today = datetime.now(FA.TPE).date().isoformat()
    try:
        liq = FA.liquidity()
        hist = FA.rev_hist()
        month, rev = rev_rows(liq, hist)
        slf = self_rows(liq)
        conf = conf_rows(today, hist)
    except Exception as ex:  # noqa: BLE001  網站建置不能因為這頁掛掉
        print(f"公告雷達：失敗 {ex}")
        return
    cnt = lambda rows: dict(Counter(r["verdict"] for r in rows))  # noqa: E731
    doc = {"updatedAt": datetime.now(FA.TPE).isoformat(timespec="minutes"), "today": today, "revMonth": month,
           "rev": rev, "self": slf, "conf": conf, "counts": {"rev": cnt(rev), "self": cnt(slf), "conf": cnt(conf)}}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "fund_radar.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"公告雷達：營收 {len(rev)}、自結 {len(slf)}、法說 {len(conf)} → public/data/fund_radar.json")


if __name__ == "__main__":
    import sys
    ROOT = Path(__file__).resolve().parent.parent
    build(FA.DATA, ROOT / "public" / "data")
    if "--show" in sys.argv:
        d = json.loads((ROOT / "public" / "data" / "fund_radar.json").read_text(encoding="utf-8"))
        print(d["counts"])
        for r in d["conf"][:6]:
            print(r["date"], r["name"], r["verdict"], r["tone"], r["delta"], r["newPos"], r["newNeg"], r["nums"][:3], r["revYoy"])

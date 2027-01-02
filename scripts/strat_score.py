#!/usr/bin/env python3
"""
策略因子評分：每個策略用「進場前就知道」的因子打分數 → 分數高的排前面；分數低於門檻＝那一檔今天不建議做（不硬推）

研究（2026-12-12 第三輪，docs/research/round3_2026-12-12.md）：
  每個策略的逐筆回測交易，標上訊號日收盤（或進場前一晚美股收盤）就知道的因子：前一天加權漲跌、前一晚費半／VIX、
  昨天收盤位置（收在當天高低區間的哪裡）、20／5 日漲幅、融資買進佔成交量、20 日均成交值、量比、股價、星期幾…
  用「樣本內」三分位切點分組，只採用樣本內 t ≥ 2、樣本外同方向（|t| ≥ 1）的因子；好的一組 +1、差的一組 −1、中間 0。
  門檻：從最低分往上，連續幾組「全期平均扣成本 ≤ +0.1%」（等於白做）就切掉；低分組都還賺的策略只排序、不設門檻。
  因子與切點都是用全部樣本挑出來的（不是乾淨的樣本外），實盤要看分數高低組的實際差距再檢討。

用法：
  import strat_score as SS
  ctx = SS.Ctx("2026-12-14")                 # 進場日；用它前一個交易日收盤的 data/daily，前一晚美股看 size_signal.json
  r = SS.score("g85", "2330", ctx)           # {'score': 1, 'lo': 0, 'hi': 2, 'status': 'ok'|'maybe'|'no', 'parts': [...], 'missing': [...]}
  keep, drop = SS.rank("g85", cands, ctx)    # cands 是 dict 清單（要有 code）；依分數排序、切掉低於門檻的；每個 dict 會加上 _score
  python scripts/strat_score.py 2026-12-14 g85 2330 2317   # 印出評分（不給代號就列規則）
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
SIZE_SIGNAL = DATA / "strategy" / "size_signal.json"

# 規則：(因子, (好的比較, 值), (差的比較, 值), 說明, 顯示格式)；比較 le＝≤、ge＝≥、eq＝等於
# 切點＝樣本內三分位（取整）；bt＝分數門檻上下兩組的回測（扣成本、每筆平均，樣本內／樣本外）
STRATS: dict[str, dict] = {
    "g85": {"name": "85g 開高走低（空）", "th": -1, "rules": [
        ("mprev", ("le", -0.001), ("ge", 0.004), "前一天加權", "pct"),
        ("sox", ("ge", 0.007), ("le", -0.001), "前一晚費半", "pct"),
        ("clpos", ("ge", 0.78), ("le", 0.38), "昨天收盤位置", "pos")],
        "bt": "分數 ≥ −1 每筆 +0.42%／+0.37%（樣本內／外）；≤ −2 −0.28%／−0.15%；≥ +1 +0.62%／+0.56%（全部 +0.33%／+0.30%）"},
    "gWeak": {"name": "空族群弱勢", "th": -1, "rules": [
        ("mprev", ("le", 0.001), ("ge", 0.007), "前一天加權", "pct"),
        ("vix", ("le", 13.5), ("ge", 18.0), "前一晚 VIX", "vix"),
        ("wd", None, ("eq", 0), "星期", "wd")],
        "bt": "分數 ≥ −1 每筆 +0.67%／+0.52%；≤ −2 −0.40%／+0.02%；≥ +1 +0.86%／+0.74%（全部 +0.50%／+0.39%）"},
    "exhaust": {"name": "散戶擁擠＋力竭反轉", "th": -1, "rules": [
        ("r20", ("ge", 0.32), ("le", 0.14), "20 日漲幅", "pct"),
        ("clpos", ("ge", 0.75), ("le", 0.33), "昨天收盤位置", "pos")],
        "bt": "分數 ≥ −1 每筆 +0.86%／+0.67%；−2 +0.19%／−0.34%；≥ +1 +0.95%／+0.82%（全部 +0.78%／+0.54%）"},
    "luLock": {"name": "漲停隔日黑K", "th": None, "rules": [
        ("mb", ("le", 0.07), ("ge", 0.10), "融資買進佔量", "share"),
        ("r20", ("le", 0.20), ("ge", 0.36), "20 日漲幅", "pct")],
        "bt": "低分組也還賺（≤ −1 每筆 +0.54%／+0.28%），只排序不設門檻；≥ +1 +1.68%／+1.65%（全部 +1.16%／+1.08%）"},
    "dtFade": {"name": "高當沖比開高走低", "th": 0, "rules": [
        ("mb", ("le", 0.05), ("ge", 0.07), "融資買進佔量", "share"),
        ("mprev", ("le", -0.001), ("ge", 0.004), "前一天加權", "pct")],
        "bt": "分數 ≥ 0 每筆 +0.61%／+0.45%；< 0 +0.24%／−0.08%；≥ +1 +0.88%／+0.59%（全部 +0.49%／+0.28%）"},
    "exdiv": {"name": "除權息黑K（空 4 天）", "th": -1, "rules": [
        ("val", ("ge", 8.6), ("le", 8.15), "20 日均成交", "val"),
        ("r20", ("ge", 0.04), ("le", -0.017), "20 日漲幅", "pct")],
        "bt": "分數 ≥ −1 每筆 +1.40%／+1.74%；−2 −0.15%／+0.03%；≥ +1 +2.33%／+2.68%（全部 +1.24%／+1.52%）"},
    "newHigh": {"name": "新高法", "th": None, "rules": [
        ("r20", ("ge", 0.31), ("le", 0.20), "20 日漲幅", "pct"),
        ("r5", ("ge", 0.157), ("le", 0.095), "5 日漲幅", "pct")],
        "bt": "只排序：+2 分最好（+4.57%／+4.10%），中間分數樣本內外不一致，不設門檻（全部 +1.33%／+2.52%）"},
    "panic": {"name": "恐慌開盤搶反彈", "th": None, "rules": [
        ("vix", ("ge", 28.0), ("le", 20.0), "前一晚 VIX", "vix"),
        ("px", ("le", 42.0), ("ge", 83.0), "股價", "num"),
        ("clpos", ("le", 0.07), ("ge", 0.32), "昨天收盤位置（低的好）", "pos")],
        "bt": "只排序（加昨收 −9% 停損後，樣本內／外）：≥ +1 每筆 +3.51%／+0.83%、−3 +0.08%／+0.47%（全部 +1.93%／+1.26%）；加停損後，2021 起高分沒有比較好"},
    "mcpre": {"name": "連跌開低搶反彈（掛單版）", "th": 0, "rules": [
        ("vix", ("ge", 24.6), ("le", 15.7), "前一晚 VIX", "vix"),
        ("volx", ("le", 0.84), ("ge", 1.73), "昨天量比（量縮的好）", "x")],
        "bt": "分數 ≥ 0 每筆 +2.45%／+1.75%；< 0 +0.04%／−0.55%；≥ +1 +2.83%／+2.53%（全部 +1.59%／+1.39%）"},
    "bigfade": {"name": "熱門股強勢隔日回吐（研究）", "th": -2, "rules": [
        ("r60", ("ge", 0.37), ("le", 0.10), "60 日漲幅", "pct"),
        ("dtr", ("ge", 0.38), ("le", 0.14), "當沖比", "pct"),
        ("mprev", ("le", 0.0007), ("ge", 0.0065), "前一天加權", "pct"),
        ("wd", None, ("eq", 0), "星期", "wd")],
        "bt": "分數 ≥ −2 每筆 +0.54%／+0.20%；≤ −3 −0.08%／−1.07%；≥ +1 +0.80%／+0.35%"},
    "euphoria": {"name": "狂歡開盤放空", "th": -1, "rules": [
        ("wd", None, ("eq", 0), "星期", "wd"),
        ("val", ("le", 8.23), ("ge", 8.68), "20 日均成交（小的好）", "val")],
        "bt": "分數 ≥ −1 每筆 +0.64%／+0.50%；−2 −1.31%／−0.45%；+1 +0.99%／+0.88%"},
}
WD = "一二三四五六日"


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Ctx:
    """進場日 trade 的評分資料：最近 62 個交易日的 data/daily（不含進場日）＋前一晚美股（size_signal.json，當天早上才有）"""

    def __init__(self, trade: str, ndays: int = 62):
        self.trade = trade
        files = sorted(f for f in (DATA / "daily").glob("20*.json") if f.stem < trade)
        docs = []
        for f in reversed(files):
            j = _load(f, {}) or {}
            if j.get("q") and not j.get("partial"):
                docs.append(j)
            if len(docs) >= ndays:
                break
        self.docs = docs[::-1]
        self.asof = self.docs[-1]["date"] if self.docs else None
        self._st: dict[str, dict] = {}
        self._mk: dict | None = None
        sz = _load(SIZE_SIGNAL, {}) or {}
        ft = sz.get("features") or {} if sz.get("date") == trade else {}
        self.sox = ft["sox"] / 100 if ft.get("sox") is not None else None     # size_signal 存的是 %
        self.vix = ft.get("vixLv")   # VIX 水準（門檻 13.5／18 等是水準）；features.vix 是漲跌幅 %，2026-12-15～12-31 誤讀它（2026-12-31 使用者同意修正）

    def market(self) -> dict:
        if self._mk is None:
            mk: dict = {"wd": date.fromisoformat(self.trade).weekday()}
            if self.docs:
                d = self.docs[-1]
                ix = d.get("ix") or []
                if len(ix) > 1 and ix[1] is not None:
                    mk["mprev"] = ix[1] / 100       # data/daily 的 ix＝[收盤, 漲跌 %]
                up = n = 0
                for c, x in d["q"].items():
                    if len(c) == 4 and c.isdigit() and c[0] != "0" and x[6] is not None and x[7]:
                        n += 1
                        up += x[6] > 0
                if n:
                    mk["breadth"] = up / n
            if self.sox is not None:
                mk["sox"] = self.sox
            if self.vix is not None:
                mk["vix"] = self.vix
            self._mk = mk
        return self._mk

    def stock(self, code: str) -> dict:
        if code in self._st:
            return self._st[code]
        f: dict = {}
        q = [d["q"].get(code) for d in self.docs]
        last = q[-1] if q else None
        if last and last[5]:
            _, _, o, h, lo, c, chg, vol, val = last[:9]
            f["px"] = c
            if h and lo and h > lo:
                f["clpos"] = (c - lo) / (h - lo)
            rets = []   # 每天對參考價的報酬（data/daily 的漲跌是點數；收盤 − 漲跌＝參考價，除權息自動還原）
            for x in q:
                rets.append(x[5] / (x[5] - x[6]) if x and x[5] and x[6] is not None and x[5] - x[6] > 0 else None)
            for k in (5, 20, 60):
                seg = rets[-k:]
                if len(seg) == k and all(seg):
                    f[f"r{k}"] = math.prod(seg) - 1
            vals = [x[8] for x in q[-20:] if x and x[8]]
            if len(vals) >= 15:
                f["val"] = math.log10(sum(vals) / len(vals))
            vols = [x[7] for x in q[-21:-1] if x and x[7] is not None]
            if len(vols) >= 15 and sum(vols) > 0 and vol is not None:
                f["volx"] = vol / (sum(vols) / len(vols))
            mm = (self.docs[-1].get("m") or {}).get(code)
            if mm and len(mm) > 5 and mm[5] is not None and vol:
                f["mb"] = mm[5] / vol       # 融資買進（張）÷ 成交量（張）
        self._st[code] = f
        return f

    def factors(self, code: str, extra: dict | None = None) -> dict:
        return {**self.market(), **self.stock(code), **(extra or {})}


def _cmp(op, v, x) -> bool:
    return x <= v if op == "le" else x >= v if op == "ge" else x == v


def _fmt(kind: str, x) -> str:
    if kind == "pct":
        return f"{x * 100:+.1f}%".replace("-", "−")
    if kind == "share":
        return f"{x * 100:.1f}%"
    if kind == "pos":
        return f"{x * 100:.0f}%"
    if kind == "val":
        return f"{10 ** x / 1e8:.1f} 億"
    if kind == "vix":
        return f"{x:.1f}"
    if kind == "x":
        return f"{x:.2f} 倍"
    if kind == "wd":
        return f"週{WD[int(x)]}"
    return (f"{x:g}" if isinstance(x, (int, float)) else str(x)).replace("-", "−")


def score(strat: str, code: str, ctx: Ctx, extra: dict | None = None) -> dict:
    """extra：呼叫端已知的因子（例：當沖比 dtr）。缺的因子算 0 分，列在 missing；lo／hi＝缺的因子全差／全好時的分數"""
    S = STRATS[strat]
    f = ctx.factors(code, extra)
    sc, parts, missing = 0, [], []
    for key, good, bad, label, kind in S["rules"]:
        x = f.get(key)
        if x is None or (isinstance(x, float) and not math.isfinite(x)):
            missing.append(label)
            continue
        if good and _cmp(*good, x):
            sc += 1
            parts.append(f"+1 {label} {_fmt(kind, x)}")
        elif bad and _cmp(*bad, x):
            sc -= 1
            parts.append(f"−1 {label} {_fmt(kind, x)}")
    nmiss = len(missing)
    hi = sc + sum(1 for k, g, b, lab, _ in S["rules"] if lab in missing and g)
    lo = sc - sum(1 for k, g, b, lab, _ in S["rules"] if lab in missing and b)
    th = S["th"]
    status = "ok" if th is None or lo >= th else "maybe" if hi >= th else "no"
    return {"score": sc, "lo": lo, "hi": hi, "status": status, "parts": parts, "missing": missing, "n_missing": nmiss}


def label(r: dict) -> str:
    """推播用：「+1 分」或「+1 分（待明早美股：0～+2）」"""
    s = _sg(r["score"]) + " 分"
    if r["missing"]:
        s += f"（{'、'.join(r['missing'])}還不知道：{_sg(r['lo'])}～{_sg(r['hi'])}）"
    return s


def _sg(n: int) -> str:
    return "0" if n == 0 else f"{n:+d}".replace("-", "−")


def why(r: dict) -> str:
    return "・".join(r["parts"]) if r["parts"] else "因子都在中間（0 分）"


def rank(strat: str, cands: list[dict], ctx: Ctx, key=None, extra=None) -> tuple[list[dict], list[dict]]:
    """依分數排序（同分照原順序）；status＝no 的移到 drop。每個 dict 加 _score（score() 的結果）。
    extra(c) → 該檔已知的因子 dict（可省略）"""
    out = []
    for i, c in enumerate(cands):
        r = score(strat, c["code"], ctx, extra(c) if extra else None)
        out.append((-(r["score"]), i, {**c, "_score": r}))
    out.sort(key=lambda z: (z[0], z[1]))
    keep = [z[2] for z in out if z[2]["_score"]["status"] != "no"]
    drop = [z[2] for z in out if z[2]["_score"]["status"] == "no"]
    return keep, drop


def rule_text(strat: str) -> str:
    """推播 note 用：這個策略怎麼打分數、門檻多少"""
    S = STRATS[strat]
    op = {"le": "≤", "ge": "≥", "eq": "＝"}
    bits = []
    for key, good, bad, lab, kind in S["rules"]:
        g = f"{op[good[0]]} {_fmt(kind, good[1])} +1" if good else ""
        b = f"{op[bad[0]]} {_fmt(kind, bad[1])} −1" if bad else ""
        bits.append(f"{lab} " + "、".join(x for x in (g, b) if x))
    th = S["th"]
    return ("評分：" + "；".join(bits) + "。" + (f"分數 ≥ {_sg(th)} 就推薦（負分只是排比較後面；低於門檻的回測扣成本後幾乎不賺、全期每筆 ≤ +0.1%，不推）" if th is not None else "只排序、不設門檻（負分也照推）")
            + f"。回測：{S['bt']}")


def short_text(strat: str) -> str:
    """推播 note 用（短）：評分用哪些因子、門檻、回測一句"""
    S = STRATS[strat]
    th = S["th"]
    return (f"順位分數＝{'、'.join(r[3] for r in S['rules'])}各 ±1 加總（好的 +1、差的 −1、中間 0；樣本內外同方向的因子）；"
            + (f"≥ {_sg(th)} 分就推，負分只是排比較後面、不是不能做；低於 {_sg(th)} 分的不列（回測扣成本後幾乎不賺，全期每筆 ≤ +0.1%）。" if th is not None
               else "只排序、不設門檻：負分也照推，只是排比較後面。") + f"回測：{S['bt']}")


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 0
    trade, strat, codes = argv[0], argv[1], argv[2:]
    ctx = Ctx(trade)
    print(f"進場日 {trade}・資料到 {ctx.asof}・前一晚費半 {ctx.sox}・VIX {ctx.vix}・市場 {ctx.market()}")
    print(rule_text(strat))
    for c in codes:
        r = score(strat, c, ctx)
        print(c, label(r), r["status"], why(r))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

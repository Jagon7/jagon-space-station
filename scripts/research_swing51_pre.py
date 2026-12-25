#!/usr/bin/env python3
"""
波段第二輪：2008-07～2011 保留期（兩輪都沒看過的資料）。只在 Actions 跑：
  Yahoo 日線從 2007 年起另外抓到 /tmp/pre（不動共用的 2011 年起快取），營收接上 rev0（2007～2010），其他資料用連結
  資料實體截斷在 2011-12-30。法人、資產負債、現金流、季報 EPS 都沒有 2013 年以前的 → 用到的策略只能寫「沒辦法測」
  限制：只有現在還掛牌的股票（存活者偏差），當時漲跌停 7%；單看方向，不看絕對報酬
用法：research_swing51_pre.py [ids…]
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get("JSS_DATA_DIR") or HERE.parent / "data").resolve()
DST = Path("/tmp/pre/data")
END, START = "2011-12-30", "2008-07-01"


def setup():
    (DST / "research").mkdir(parents=True, exist_ok=True)
    for a, b, skip in ((SRC, DST, {"research"}), (SRC / "research", DST / "research", {"yahoo_adj", "revenue_hist.json"})):
        for p in a.iterdir():
            q = b / p.name
            if p.name not in skip and not q.exists():
                q.symlink_to(p)
    import gzip
    raw = json.loads((SRC / "research" / "revenue_hist.json").read_text(encoding="utf-8"))
    r0 = json.loads(gzip.decompress((SRC / "research" / "swing51" / "rev0.json.gz").read_bytes()))
    for m, v in r0.items():
        raw.setdefault(m, v or {})
    (DST / "research" / "revenue_hist.json").write_text(json.dumps(raw), encoding="utf-8")
    env = {**os.environ, "JSS_DATA_DIR": str(DST), "YAHOO_PERIOD1": "1167609600"}
    subprocess.run([sys.executable, "-u", str(HERE / "fetch_yahoo_adj.py")], env=env, check=True)


def main(ids):
    setup()
    os.environ["JSS_DATA_DIR"] = str(DST)
    sys.path.insert(0, str(HERE))
    import research_swing50_ideas as X
    import research_swing50_lib as L
    import research_swing50_rebuild as B
    import research_swing51 as S
    import research_swing51_rebuild as RB
    from research_swing51_rebuild import CANDS
    import numpy as np
    L.P.START, L.P.CACHE = "2007-01-01", Path("/tmp/pre/px.npz")
    L.load(END)
    assert L.G["days"][0] < "2007-03"

    # 2013 年以前沒有季報資料：益本比改用證交所／櫃買每月公布的本益比（虧損＝空白）；現金流類條件沒有資料 → 當作都符合（名稱標「無現金流條件」）
    @X.memo
    def ep():
        x = np.full(L.G["C"].shape, np.nan)
        ms = L.month_starts()
        for d, v in L._gz(S.OUT / "pb.json.gz").items():
            t = L.G["di"].get(d)
            k = next((m for m in ms if t is not None and m > t), None)
            for c, q in v.items() if k is not None else ():
                j = L.G["ci"].get(c)
                if j is not None and q[0]:
                    x[k, j] = 1 / q[0]
        return L.pd.DataFrame(x).ffill(limit=30).to_numpy()
    B.ep = ep
    RB.cash = lambda: np.where(L.G["U"], 1.0, np.nan)
    px = {d: r for d, _, _, r in S.Y.L._gz(S.OUT / "yh.json.gz")["0050.TW"]}     # 第一輪的 0050 檔從 2011-12 起，這裡用 Yahoo 2005 起的
    v = np.array([px.get(d) or np.nan for d in L.G["days"]])
    v = L.pd.Series(v).ffill().bfill().to_numpy()
    r = np.r_[0, v[1:] / v[:-1] - 1]
    L.G["R50"] = np.where(np.abs(r) > .08, 0, r)
    print("交易日", L.G["days"][0], L.G["days"][-1], "股票", len(L.G["codes"]), "股池中位", int(np.median(L.G["U"].sum(1))), flush=True)
    todo = [(c.id, c.name, lambda c=c: c.fn(**{k: x for k, x in c.params.items() if k != "N"}), False) for c in CANDS]
    todo += [(c.id, c.name + "（第一輪）", lambda c=c: c.fn(**{k: x for k, x in c.params.items() if k != "N"}), True) for c in B.CANDS if c.id in ("sw_month_start", "sw_slow_climb")]
    # 只有這些的條件在 2008～2011 有資料（或只少現金流條件）；其餘寫「沒辦法測」
    can = {"sx_rev_cash": "（無現金流條件）", "sx_newhigh_value": "", "sx_early_rev": "（無現金流條件）", "sw_month_start": "", "sw_slow_climb": ""}
    todo = [(i, nm + can[i], fn, old) for i, nm, fn, old in todo if i in can]
    out = {}
    for i, nm, fn, old in todo:
        if ids and i not in ids:
            continue
        try:
            o = fn()
            x = S.ev(o, START)
            x["slot"] = S.slot(o, START)
        except Exception as e:  # noqa: BLE001
            x = {"error": repr(e)[:200], "t": None}
        x["name"] = nm
        out[i] = x
        s = x.get("slot") or {}
        print(i, nm, "進場", x.get("new"), "淨超額", S.f(x.get("net"), 1), "t", S.f(x.get("t")), "半", S.f(x.get("h1"), 1), S.f(x.get("h2"), 1), "｜10 格 夏普", S.f(s.get("sharpe")), "年化", S.f(s.get("ann"), 1), "DD", S.f(s.get("mdd"), 0), x.get("error", ""), flush=True)
    b = L.G["R50"][np.array(L.G["days"]) >= START]
    out["_0050"] = {"sharpe": float(b.mean() / b.std() * 245 ** .5), "ann": float((np.prod(1 + b) ** (245 / len(b)) - 1) * 100)}
    print("0050 含息", out["_0050"])
    (SRC / "research" / "swing51" / "pre.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


if __name__ == "__main__":
    main(set(sys.argv[1:]))

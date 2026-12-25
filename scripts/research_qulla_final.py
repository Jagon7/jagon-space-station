#!/usr/bin/env python3
"""
Qullamaggie 三種交易：八步驗證、制式報告、三種合併；規格 docs/research/qulla/prereg.md；只算、不下單
  主版本＝盤中追價（照圖，1 分 K，2020-03 起）；副版本＝收盤買（日線，2012-06 起）也跑同一套八步驗證，寫在報告裡
用法：python scripts/research_qulla_final.py bo｜ep｜ps｜all
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_qulla as M  # noqa: E402
import research_qulla_lib as Q  # noqa: E402
from bt import Spec, report, run_pipeline  # noqa: E402

G = Q.G
SIZING = "每筆最多虧淨值 1%：股數＝淨值 1% ÷（進場價 − 停損價），單檔上限淨值 20%，不借錢，錢用完就不買"
DATA = ["個股還原日線 Yahoo（data/research/yahoo_adj，只有現在還掛牌的股票）", "永豐 1 分 K data/research/intraday_1m（2020-03 起，這次補抓缺的股票日）", "月營收、季報（截止日後才用）", "處置股、融券餘額"]
CAP = "本金 100 萬：單檔最多 20 萬，通常同時 1～5 檔"
SP = {
    "bo": dict(id="sw_qm_breakout", name="Qullamaggie 突破（橫盤後過上沿）", hypothesis="強勢股漲一波後量縮整理，過整理高點時還有人沒上車，趨勢會再走一段",
               idea="過去 1～3 個月大漲過的股票，橫盤兩週到兩個月、低點墊高、波動收斂，盤中一過整理區上沿就追，停損放當天最低點；賠小賺大，靠少數幾筆大賺。",
               economics="誰虧錢給你：整理期間賣掉的人、過高後才回補的空單和更晚追的人。為什麼沒被套利掉：勝率只有兩三成，多數人撐不過連續小賠；一檔能放的錢有限。什麼情況失效：大盤轉弱、突破變成出貨點（假突破多）、大家都盯同一條線。",
               universe="普通股、20 日均成交值 ≥ 5,000 萬、股價 ≥ 10 元；1／3／6 個月漲幅任一前 10%、ADR ≥ 4%",
               grid={"rank": [.8, .9, .95], "adr": [.03, .04, .05], "age": [5, 10, 15], "width": [.75, 1.0, 1.5]}),
    "ep": dict(id="sw_qm_ep", name="Qullamaggie EP 跳空（好消息跳空）", hypothesis="市場沒料到的好消息要好幾天才反映完，跳空那天跟進還有肉",
               idea="營收好的股票某天突然跳空大漲又爆量，過開盤 5 分鐘高點就追，停損放當天最低點，抱到跌破 10 日線。",
               economics="誰虧錢給你：看到跳空就先獲利了結的人。為什麼沒被套利掉：大資金要分好幾天才買得完。什麼情況失效：消息前一晚就被大家看到、開盤一次反映完；台股早盤常開高走低，追的人變成別人的出場對象。",
               universe="普通股、20 日均成交值 ≥ 5,000 萬、股價 ≥ 10 元；最近一期已公布月營收年增 ≥ 25%",
               grid={"gap": [.04, .05, .06], "pace": [.67, 1.0, 1.5], "rev": [0.0, .25, .5], "width": [1.0, 1.5, 2.0]}),
    "ps": dict(id="sw_qm_parabolic", name="Qullamaggie 拋物線做空", hypothesis="短期漲太多、最後連漲好幾天的股票，一走弱就會快速跌回均線",
               idea="15 天內漲 50% 以上、最後連漲至少 3 天的股票，盤中開始走弱就放空，停損放當天最高點，跌到 10 日線、20 日線分批回補。",
               economics="誰虧錢給你：最後一段追高的散戶。為什麼沒被套利掉：券源少、軋空虧損沒有上限。什麼情況失效：台股有漲跌停，強勢股的漲勢會被切成好幾天，走弱一天後常再創高；強勢股隔夜容易開高，空單每晚都在付錢。",
               universe="普通股、20 日均成交值 ≥ 5,000 萬、股價 ≥ 10 元；前一天有融券餘額、不在處置中、前一天沒跌停",
               grid={"up": [.4, .5, .6], "run": [2, 3, 4], "maxd": [10, 20, 40]}),
}
RULE = {
    "bo": ("盤中價格同時超過「開盤 5 分鐘最高」和「橫盤上沿」→ 下一分鐘開盤價買；紅燈不做；停損寬度 > 1 倍 ADR 不做", "第 5 個交易日收盤有賺賣一半、停損移到成本；收盤跌破 10 日線全賣"),
    "ep": ("開盤跳空 5% 以上（沒開漲停），累積量跟得上「20 分鐘一天量」，過開盤 5 分鐘最高 → 下一分鐘開盤價買；停損寬度 > 1.5 倍 ADR 不做；紅燈部位減半", "第 5 個交易日收盤有賺賣一半、停損移到成本；收盤跌破 10 日線全賣"),
    "ps": ("跌破開盤 5 分鐘最低／衝高 3% 後第一根 5 分鐘黑 K／反彈到當日均價線又跌回，最早出現的一種 → 下一分鐘開盤價空", "碰前一天 10 日線補一半、20 日線補完，最多抱 20 個交易日"),
}
BENCH: dict = {}


def spec(kd, mode):
    s, B, mn = SP[kd], M.BASES[kd], mode == "min"
    grid = s["grid"]
    if not mn:
        grid = {("vol" if k == "pace" else k): ([2.0, 3.0, 4.0] if k == "pace" else v) for k, v in grid.items()}
    return Spec(id=s["id"] + ("" if mn else "_close"), name=s["name"] + ("" if mn else "・收盤版"), kind="swing", hypothesis=s["hypothesis"], universe=s["universe"],
                entry=RULE[kd][0] if mn else "同條件改成收盤確認、收盤買（做空：第一根收黑收跌的隔天開盤空）", exit=RULE[kd][1],
                stop="做空：進場前當天最高點，盤中碰到就補" if kd == "ps" else "進場前當天最低點，盤中碰到就賣；跳空穿過用開盤價",
                sizing=SIZING, execution="1 分 K：訊號那一分鐘走完、下一分鐘開盤價成交，另扣來回滑價 0.2%；漲停買不到、跌停賣不掉順延" if mn else "收盤價成交，收漲停買不到、跌停賣不掉順延",
                data=DATA, start=Q.M_START if mn else Q.START, is_end=M.CUT[mode], params={k: B[k] for k in grid}, grid=grid, cost="stock_swing", capital_note=CAP,
                script="scripts/research_qulla_final.py", live="未上線", oos_clean=False, idea=s["idea"], economics=s["economics"])


def runner(kd, mode):
    B, st = M.BASES[kd], Q.M_START if mode == "min" else Q.START

    def run(params, cost_mult=1.0, seed=None):
        R = M.one({**B, **params}, mode, mult=cost_mult, seed=seed, start=st)[2]
        R.extra["curves"] = {"0050 含息": {d: v for d, v in BENCH.items() if d >= st}}
        return R
    return run


def go(kd, X=None, only=None):
    BENCH.update(Q.L.bench_0050())
    res = {}
    for mode in ([only] if only else ["close", "min"]):
        sp = spec(kd, mode)
        out = run_pipeline(sp, runner(kd, mode), n_random=5, walk_forward=True, train_years=2 if mode == "min" else 5)
        r = runner(kd, mode)(sp.params)
        res[mode] = {"steps": {k: v for k, v in out["steps"].items() if k != "base_extra"}, "gate": out["gate"], "alpha": Q.L.alpha(r.rets(), BENCH), "open": r.extra["open"],
                     "best": sorted(r.trades, key=lambda t: -t["ret"])[:8], "worst": sorted(r.trades, key=lambda t: t["ret"])[:5],
                     "0050": Q.acct(Q.Result(eq={d: BENCH[d] for d in r.eq if d in BENCH}))}
        print(kd, mode, out["gate"]["verdict"], [c["name"] for c in out["gate"]["checks"] if c["ok"] is False], res[mode]["alpha"], flush=True)
        if mode == "close":
            report.charts(out)
        else:
            T = X.TEXT[kd] if X else {}
            md = report.build(out, T.get("conclusion", "（草稿）"), T.get("opts", []), T.get("apply", ""), T.get("cases"), T.get("data", ""), T.get("bias", ""), T.get("live", ""))
            report.save(out, md + "\n" + T.get("extra", ""))
    M.dump(f"final_{kd}" + (f"_{only}" if only else ""), res)


def combo():
    """三種放在同一個帳戶（盤中版）、只做兩種多單、和 0050 比"""
    BENCH.update(Q.L.bench_0050())
    S, o, cv = {}, {}, {}
    for kd in ("bo", "ep", "ps"):
        E = M.events(M.BASES[kd], "min")
        S[kd] = (E, Q.paths(E, M.BASES[kd]), M.BASES[kd])
    for nm, ks in {"突破": ["bo"], "EP": ["ep"], "做空": ["ps"], "突破＋EP": ["bo", "ep"], "三種一起": ["bo", "ep", "ps"]}.items():
        R = Q.book([S[k] for k in ks], Q.M_START)
        o[nm] = {"all": Q.acct(R), "IS": Q.acct(R, None, M.CUT["min"]), "OOS": Q.acct(R, "2024-01-01"), "alpha": Q.L.alpha(R.rets(), BENCH)}
        cv[nm] = R.eq
        print(nm, o[nm], flush=True)
    cv["0050 含息"] = {d: v for d, v in BENCH.items() if d >= Q.M_START}
    o["0050 含息"] = {"all": Q.acct(Q.Result(eq=cv["0050 含息"]))}
    M.dump("combo", o)
    fig(cv)


def fig(cv):
    from datetime import date
    plt = report.plt_setup()
    if plt is None:
        return
    C = {"突破": "#1f6feb", "EP": "#e36209", "做空": "#cf222e", "三種一起": "#1a7f37", "0050 含息": "#8b949e"}
    f, ax = plt.subplots(2, 1, figsize=(10, 7.5), dpi=150, sharex=True, gridspec_kw={"height_ratios": [2.2, 1], "hspace": .15})
    for nm, c in C.items():
        ds = sorted(cv[nm])
        v = np.array([cv[nm][d] for d in ds]) / cv[nm][ds[0]]
        x = [date.fromisoformat(d) for d in ds]
        ax[0].plot(x, v, color=c, lw=1.8, label=f"{nm}（{v[-1]:.2f} 倍）")
        ax[1].plot(x, (v / np.maximum.accumulate(v) - 1) * 100, color=c, lw=1.2)
    ax[0].set_yscale("log")
    report.logfmt(ax[0])
    ax[0].set_title("三種交易各放一個帳戶、放在同一個帳戶（盤中追價版，已扣成本；起點＝1 倍，對數刻度）", loc="left", fontsize=11)
    ax[1].set_title("回撤（%）", loc="left", fontsize=11)
    ax[0].legend(frameon=False, loc="upper left")
    for a in ax:
        a.axvline(date(2024, 1, 1), color="#d29922", ls="--", lw=1)
        a.grid(alpha=.3)
        for s in ("top", "right"):
            a.spines[s].set_visible(False)
    (report.DOCS / "img").mkdir(parents=True, exist_ok=True)
    f.savefig(report.DOCS / "img" / "qulla_combo.png", bbox_inches="tight")


if __name__ == "__main__":
    a = time.time()
    Q.L.load()
    Q.feats()
    kd = sys.argv[1]
    m = np.zeros(G["C"].shape, bool)
    for nm, p in M.WIDE.items():
        if nm in M.FETCH and ("主版本" in nm if kd == "all" else nm[:2] == kd):
            m |= Q.need_mask(p)
    only = sys.argv[2] if len(sys.argv) > 2 else None        # close＝只跑收盤版，不需要 1 分 K
    if only != "close":
        print(Q.load_bars(m))
    try:
        import research_qulla_texts as X
    except ImportError:
        X = None
    combo() if kd == "all" else go(kd, X, only)
    print("秒", round(time.time() - a))

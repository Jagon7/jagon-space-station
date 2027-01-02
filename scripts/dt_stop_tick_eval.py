"""一次性分析：dt_entry.short_at 的停損價（昨收 +7.5%）沒有往下取到一檔，和推播（取到一檔）差多少。
只比較、不改規則。weekly-review.yml script=dt_stop_tick_eval.py 跑（要 yahoo_adj 日線和 1 分 K）。
限制：yahoo_adj 是還原價，早年價格不在實際檔位上，取檔位只是近似；2024 起還原幅度小、比較接近實際。"""
import math
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dt_entry as DE  # noqa: E402
import weekly_review as W  # noqa: E402
from build_strategy import tick  # noqa: E402
from bt import validate as V  # noqa: E402

ORIG = DE.short_at


def floored(strat, o1, h1, c1, pc, bars=None, stop_pct=DE.STOP_PCT):
    raw = pc * (1 + stop_pct / 100)
    t = tick(raw)
    fl = math.floor(raw / t + 1e-6) * t
    return ORIG(strat, o1, h1, c1, pc, bars, (fl / pc - 1) * 100)


def summ(res, since=None):
    tr = [t for t in res.trades if not since or t["in"] >= since]
    r = [t["ret"] * 100 for t in tr]
    m = V.metrics(res, since) if since else V.metrics(res)
    return {"n": len(r), "avg": st.mean(r) if r else None, "stop": sum(t["stopped"] for t in tr) / len(tr) if tr else None,
            "sharpe": (m or {}).get("sharpe"), "mdd": (m or {}).get("mdd")}


def main():
    import research_live_sop as L
    for name in ("g85", "luLock", "gWeak"):
        spec = L.JOBS[name][0]
        run = W._dt_timed_run(name, [spec.params])
        DE.short_at = ORIG
        a = run(spec.params)
        DE.short_at = floored
        b = run(spec.params)
        DE.short_at = ORIG
        ka = {(t["in"], t["code"]): t for t in a.trades}
        kb = {(t["in"], t["code"]): t for t in b.trades}
        diff = [(k, ka[k]["ret"] * 100, kb[k]["ret"] * 100, ka[k]["stopped"], kb[k]["stopped"]) for k in ka if k in kb and abs(ka[k]["ret"] - kb[k]["ret"]) > 1e-9]
        only = len(set(ka) ^ set(kb))
        print(f"== {name}（{spec.name}）")
        for lab, since in (("全期", None), ("2024 起", "2024-01-01")):
            x, y = summ(a, since), summ(b, since)
            print(f"  {lab}：現行（不取檔） {x['n']} 筆 每筆 {x['avg']:+.3f}% 停損率 {x['stop']:.1%} 夏普 {x['sharpe']:.2f} DD {x['mdd']:.1f}%"
                  f" ｜ 取到一檔 {y['n']} 筆 每筆 {y['avg']:+.3f}% 停損率 {y['stop']:.1%} 夏普 {y['sharpe']:.2f} DD {y['mdd']:.1f}%")
        print(f"  結果不同的交易 {len(diff)} 筆（其中變成停損 {sum(1 for d in diff if d[4] and not d[3])} 筆）；只出現在一邊的 {only} 筆")
        for k, r0, r1, s0, s1 in sorted(diff)[-8:]:
            print(f"    {k[0]} {k[1]}：{r0:+.2f}% → {r1:+.2f}%（停損 {s0}→{s1}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

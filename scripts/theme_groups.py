#!/usr/bin/env python3
"""
族群定義（盤中「強勢股鎖漲停 → 空族群最弱勢」用）：MoneyDJ 產業分類（data/industry/moneydj.json），比細產業寬一點
  1. 先套 MERGE：跨產業別、同一題材的細產業併成一個族群（例：記憶體＝DRAM、非揮發性記憶體、DRAM／FLASH／SRAM 記憶體 IC、
     記憶體模組、DRAM／FLASH 模組、記憶卡（IC）、SSD 控制 IC）
  2. 其他細產業：同一產業別裡成分股重疊度（交集／較小那組）≥ OVERLAP 的細產業併在一起（例：DRAM模組＋FLASH模組）
  3. 太大的總表細產業（如「IC設計」99 檔）不用；併完 3～MAX_N 檔才算族群；同名族群取檔數多的
用法：import theme_groups as tg; tg.groups() → {族群名: [代號...]}；python scripts/theme_groups.py 2408 印出某檔所屬族群
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OVERLAP = 0.6
MIN_N, MAX_N = 3, 30
MERGE = {
    "記憶體": r"DRAM|FLASH|SRAM|記憶體|記憶卡|SSD控制",
}


def _official(data_dir: Path) -> dict:
    """官方產業別（月營收檔的產業欄，最近 3 個月）"""
    out = {}
    for fp in sorted((data_dir / "fund" / "revenue").glob("20*.json"))[-3:]:
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for c, v in doc.items():
            if isinstance(v, list) and len(v) > 1 and v[1]:
                out[c] = re.sub(r"（.*?）|\(.*?\)", "", v[1]).strip()
    return out


def _primary(ind: dict) -> dict:
    """每檔在 MoneyDJ 出現最多次的大產業（並列都算）→ {代號: {大產業}}"""
    cnt: dict = {}
    for g in ind.values():
        for l in g["leaves"].values():
            for c in l.get("codes") or []:
                cnt.setdefault(c, {}).setdefault(g["name"], 0)
                cnt[c][g["name"]] += 1
    return {c: {k for k, n in m.items() if n == max(m.values())} for c, m in cnt.items()}


def _majority(vals) -> set:
    from collections import Counter
    c = Counter(vals)
    if not c:
        return set()
    m = max(c.values())
    return {k for k, n in c.items() if n == m}


def _clean(out: dict, ind: dict, data_dir: Path) -> dict:
    """排除「本業不在這個族群」的成員（2026-12-14，醫材族群混進 IC 載板景碩）：
    該股 MoneyDJ 主要大產業 ∩ 族群成員的多數主要大產業＝空，而且官方產業別 ≠ 族群多數官方產業別 → 排除。
    再套人工例外 config/industry_override.json：{"exclude": {族群: [代號]}, "include": {族群: [代號]}}"""
    prim, off = _primary(ind), _official(data_dir)
    try:
        ov = json.loads((ROOT / "config" / "industry_override.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ov = {}
    res = {}
    for g, cs in out.items():
        gp = _majority(p for c in cs for p in prim.get(c, ()))
        go = _majority(off[c] for c in cs if off.get(c))
        keep = [c for c in cs if (prim.get(c, set()) & gp) or (off.get(c) in go)]
        keep = [c for c in keep if c not in set((ov.get("exclude") or {}).get(g, []))]
        keep = sorted(set(keep) | set((ov.get("include") or {}).get(g, [])))
        if len(keep) >= MIN_N:
            res[g] = keep
    return res


def groups(data_dir: Path | None = None, clean: bool = False, filter_only: bool = False) -> dict:
    """clean=False：原本的族群（族群點火 2026-12-25 起改用 main_groups）
    clean=True（顯示用，例：美股族群熱度對應台股）：
      ① 合併的族群改用「成員最多的細產業」命名（名稱要涵蓋全部成員；原本取最短的名字會把 20 檔輔助醫材叫成「隱形眼鏡」）
      ② 原本的細產業（3～MAX_N 檔）也保留成獨立族群（名字沒被用掉的話）
      ③ 排除本業不在這個族群的成員（_clean）
    filter_only=True：族群與名稱跟 clean=False 一樣，只做 ③（族群弱勢用，見 weak_groups）"""
    data_dir = data_dir or DATA
    fp = data_dir / "industry" / "moneydj.json"
    if not fp.exists():
        return {}
    ind = json.loads(fp.read_text(encoding="utf-8"))["industries"]
    out, used = {}, set()
    raw: dict = {}
    for name, pat in MERGE.items():
        cs = set()
        for g in ind.values():
            for lid, l in g["leaves"].items():
                if re.search(pat, l["name"]):
                    cs |= set(l["codes"])
                    used.add(lid)
        out[name] = sorted(cs)
    for g in ind.values():
        leaves = [(lid, l["name"], set(l["codes"])) for lid, l in g["leaves"].items()
                  if lid not in used and MIN_N <= len(set(l["codes"])) <= MAX_N]
        parent = list(range(len(leaves)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i in range(len(leaves)):
            for j in range(i + 1, len(leaves)):
                a, b = leaves[i][2], leaves[j][2]
                if len(a & b) / min(len(a), len(b)) >= OVERLAP and len(a | b) <= MAX_N:
                    parent[find(i)] = find(j)
        comp = {}
        for i, x in enumerate(leaves):
            comp.setdefault(find(i), []).append(x)
        for xs in comp.values():
            cs = set().union(*(x[2] for x in xs))
            for x in xs:
                if x[1] not in raw or len(raw[x[1]]) < len(x[2]):
                    raw[x[1]] = sorted(x[2])
            if not (MIN_N <= len(cs) <= MAX_N):
                continue
            if clean:
                name = max(xs, key=lambda x: (len(x[2]), -len(x[1])))[1]
            else:
                name = min((x[1] for x in xs), key=len) if len(xs) > 1 else xs[0][1]
            if name not in out or len(out[name]) < len(cs):
                out[name] = sorted(cs)
    if filter_only:
        return _clean(out, ind, data_dir)
    if not clean:
        return out
    for n, cs in raw.items():
        if n not in out:
            out[n] = cs
    return _clean(out, ind, data_dir)


def weak_groups(data_dir: Path | None = None) -> dict:
    """族群弱勢用的族群：MoneyDJ 併寬、一檔可屬多個族群、排除本業不符成員。
    2026-12-25 曾換成 main_groups，當晚使用者決定換回（09:20 進場口徑夏普 1.98 vs 1.80）。要換族群只改這裡，復盤、總表、1 分 K 清單會一起變"""
    return groups(data_dir, filter_only=True)


def main_groups() -> dict:
    """每檔只歸一個主要業務（config/main_business.json，2026-12-25 使用者要求檢查分類）→ {主要業務: [代號]}，只留 MIN_N 檔以上的。
    族群點火、首頁族群五檔用這份；族群弱勢用 weak_groups（2026-12-25 使用者決定）"""
    doc = json.loads((ROOT / "config" / "main_business.json").read_text(encoding="utf-8"))
    return {g: cs for g, cs in doc["groups"].items() if len(cs) >= MIN_N}


def check() -> int:
    """config/us_themes.json 的每個台股族群：要存在（clean 模式），列出成員＋MoneyDJ 主要產業＋官方產業別，人工看一眼"""
    cfg = json.loads((ROOT / "config" / "us_themes.json").read_text(encoding="utf-8"))
    C = groups(clean=True)
    ind = json.loads((DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"]
    prim, off = _primary(ind), _official(DATA)
    bad = 0
    for t in cfg["themes"]:
        for g in t.get("tw", []):
            if g not in C:
                print(f"✗ {t['name']}／{g}：族群不存在（clean 模式）")
                bad += 1
                continue
            print(f"{t['name']}／{g}（{len(C[g])} 檔）：" + "、".join(f"{c}[{'/'.join(sorted(prim.get(c, [])))}｜{off.get(c, '?')}]" for c in C[g]))
    print("沒問題" if not bad else f"{bad} 個族群不存在")
    return bad


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(1 if check() else 0)
    G = groups()
    print(f"{len(G)} 個族群；檔數分布：", sorted(len(v) for v in G.values())[::max(1, len(G) // 15)])
    for code in sys.argv[1:]:
        print(code, [g for g, cs in G.items() if code in cs])
    print("記憶體", G["記憶體"])

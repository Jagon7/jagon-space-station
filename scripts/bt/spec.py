"""策略規格與回測結果的固定格式"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

KINDS = ("daytrade", "swing", "rotation", "futures", "asset")


@dataclass
class Spec:
    """研究開始前先填好（假設、規則、資料、樣本內外切點、參數範圍），之後只能改 params 的值、不能改 is_end"""
    id: str                      # 英文代號，檔名用：dual_momentum_vol
    name: str                    # 中文名稱
    kind: str                    # daytrade／swing／rotation／futures／asset
    hypothesis: str              # 為什麼會賺錢（市場行為、誰在虧錢給你）；寫不出來就不要做
    universe: str                # 標的範圍與篩選（含流動性門檻）
    entry: str                   # 進場條件（訊號在哪個時間點算得出來）
    exit: str                    # 出場條件
    stop: str                    # 停損規則（沒有寫「不設停損」＋原因）
    sizing: str                  # 每筆資金、最多同時幾筆、加碼規則
    execution: str               # 成交假設：訊號時點→成交價（例：收盤決定、隔天開盤成交、漲停買不到）
    data: list[str]              # 資料來源與期間（data/… 路徑、外部來源）
    start: str                   # 回測起日
    is_end: str                  # 樣本內最後一天（之後是樣本外；先定好，不能看完結果再挪）
    params: dict                 # 採用的參數
    grid: dict = field(default_factory=dict)   # 參數鄰近測試範圍 {參數: [值…]}（含採用值）
    cost: str = ""               # costs.py 的鍵，例 "stock_swing"
    capital_note: str = ""       # 預計使用資金說明
    live: str = ""               # 上線程式／試行狀態（沒有寫「未上線」）
    script: str = ""             # 研究程式路徑
    parts: list = field(default_factory=list)   # 子期間 [(名稱, 起日, 迄日)]；空＝自動
    oos_clean: bool = True       # 樣本外真的沒看過？（看過全期結果才定規則 → False，報告會註明，實盤試行才算真正樣本外）
    notes: list[str] = field(default_factory=list)
    idea: str = ""               # 交易想法：看到什麼現象、打算怎麼交易（一般人聽得懂的白話）
    economics: str = ""          # 經濟意涵：誰在虧錢給你、為什麼不會馬上被套利掉、什麼情況會失效
    factors: list = field(default_factory=list)  # 進場因子（必填）：[(看什麼＋門檻, 為什麼看, 實測結果或「沒拆測」)]，白話，見 BACKTEST_SOP 0.6


@dataclass
class Result:
    """回測輸出（二選一）：
      複利資金曲線 eq={日期: 淨值}（波段、輪動、資產配置）
      固定本金每日損益 pnl={日期: 金額或點數}＋capital（當沖、期貨；沒交易的日子要放 0）
    trades=[{"in", "out", "ret"(扣成本、佔該筆投入), "hold"(交易日), "code"?, "side"?}]
    expo={日期: 資金使用率 0～1}（可省）"""
    eq: dict | None = None
    pnl: dict | None = None
    capital: float | None = None
    trades: list[dict] = field(default_factory=list)
    expo: dict | None = None
    extra: dict = field(default_factory=dict)

    def rets(self) -> dict:
        """每日報酬（佔總資金）"""
        if self.eq:
            ds = sorted(self.eq)
            return {ds[i]: self.eq[ds[i]] / self.eq[ds[i - 1]] - 1 for i in range(1, len(ds)) if self.eq[ds[i - 1]] > 0}
        return {d: v / self.capital for d, v in sorted((self.pnl or {}).items())}


# 回測函式的固定介面：run(params, cost_mult=1.0, seed=None) -> Result
#   cost_mult：成本倍數（成本加倍測試用）；seed：不是 None 時，選股／進場改成隨機（隨機對照組），做不到就 raise NotImplementedError
RunFn = Callable[..., Result]

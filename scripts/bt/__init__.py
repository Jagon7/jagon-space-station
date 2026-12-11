"""
制式回測框架（所有新研究都用這套；流程見 docs/BACKTEST_SOP.md）

  spec.py      策略規格（先寫假設、規則、樣本內外切點，再看結果）
  costs.py     標準成本表（股票當沖／波段、ETF、債券 ETF、台指期）
  fills.py     成交規則（漲跌停買不到、跳空穿過停損、tick）
  checks.py    資料檢核（缺日、跳價、重複、還原價錯誤、存活者偏差）
  validate.py  驗證（樣本內外、子期間、成本加倍、參數鄰近、隨機對照、滾動前進）＋上線門檻
  report.py    制式報告（AGENTS.md 格式）→ docs/research/<id>.md、data/research/reports/<id>.json、registry
用法：
  from bt import Spec, Result, run_pipeline
  見 scripts/research_template.py
"""
from .spec import Spec, Result  # noqa: F401
from .validate import run_pipeline  # noqa: F401

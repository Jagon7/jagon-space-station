"""暫時：把 px_cache 壓成 float32 分檔，讓研究分支可以在本機反覆計算（合併前刪除）"""
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_px as P
P.load()
z = np.load(P.CACHE)
o = P.DATA / "research" / "holders_peak"
o.mkdir(parents=True, exist_ok=True)
d = np.array([str(x) for x in z["days"]]); k = d >= "2012-06-01"
for f in "OHLCAV":
    np.savez_compressed(o / f"tmp_{f}.npz", x=z[f][k].astype(np.float32))
(o / "tmp_idx.json").write_text(json.dumps({"days": d[k].tolist(), "codes": [str(x) for x in z["codes"]]}))

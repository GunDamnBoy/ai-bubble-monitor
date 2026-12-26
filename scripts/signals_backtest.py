#!/usr/bin/env python3
"""三種市場標記的歷史成績單 → backtest/temp_signals.json（手動重跑，不進每日流程）。

用法：python scripts/signals_backtest.py     # 要連得到 Yahoo
定義與計算全部來自 mkt_signals.py；這裡只做「亮了之後怎麼走」的統計。

口徑：
  - 事件＝標記亮起的第一天；之後 60 個交易日內不重複計次。
  - 平常＝同一段期間每一個交易日往後算的平均。
  - p＝從平常日隨機抽同樣次數，平均比事件更極端的機率，雙尾。沒有校正「試過多條規則」。
  - 加權用前一個美股收盤的 VIX、溫度與利差：加權收盤時當天的美股還沒開盤。
  - credit 用 HYG 對一半 IEF 的超額報酬估三個月利差變化（存續期 3.8、季 carry 1%）；
    FRED 的 OAS 只留三年，不夠長。2026-08～12 與真實值的相關是 0.99。
"""
import datetime as dt, json, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mkt_signals as K
import update_data as U
import math

GAP, HS = 60, (20, 60)

def events(flags, lo):
    ev, last = [], -10**9
    for i, f in enumerate(flags):
        if f and i >= lo and i - last >= GAP: ev.append(i); last = i
    return ev

def table(rows, flags, lo):
    c = [v for _, v in rows]; ev = events(flags, lo); rng = random.Random(7)
    out = {"n": len(ev), "events": [str(rows[i][0]) for i in ev], "from": str(rows[lo][0])}
    for h in HS:
        base = [(c[i + h] / c[i] - 1) * 100 for i in range(lo, len(c) - h)]
        r = [(c[i + h] / c[i] - 1) * 100 for i in ev if i + h < len(c)]
        m = sum(r) / len(r)
        sims = [sum(rng.sample(base, len(r))) / len(r) for _ in range(4000)]
        hi = sum(x >= m for x in sims) / len(sims); p = min(1.0, 2 * min(hi, sum(x <= m for x in sims) / len(sims)))
        out[f"d{h}"] = {"n": len(r), "avg": round(m, 1), "base": round(sum(base) / len(base), 1),
                        "win": round(sum(x > 0 for x in r) / len(r) * 100),
                        "base_win": round(sum(x > 0 for x in base) / len(base) * 100), "p": round(p, 3)}
    return out

def spearman(x, y):
    def rk(v):
        o = sorted(range(len(v)), key=v.__getitem__); r = [0.0] * len(v); i = 0
        while i < len(o):
            j = i
            while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]: j += 1
            for k in range(i, j + 1): r[o[k]] = (i + j) / 2
            i = j + 1
        return r
    a, b = rk(x), rk(y); n = len(a); ma, mb = sum(a) / n, sum(b) / n
    return sum((p - ma) * (q - mb) for p, q in zip(a, b)) / math.sqrt(
        sum((p - ma) ** 2 for p in a) * sum((q - mb) ** 2 for q in b))

def main():
    anc = {i["id"]: i.get("anchors") for i in json.loads(U.DATA.read_text())["indicators"]}
    px = {k: K.px_long(s, "2001-07-01", U.http_get) for k, s in K.SYMS.items()}
    ep = dt.date.fromisoformat(K.EPOCH)
    m4 = [x for x in K.market_temp(px["soxx"], px["spy"], anc) if x[0] >= ep]
    res = {"hot": {}, "panic": {}, "credit": {}, "ic": {}}
    for k in ("sox", "twii"):
        rows = [x for x in px[k] if x[0] > m4[0][0] or (k != "twii" and x[0] == m4[0][0])]; ds = [d for d, _ in rows]
        us = k == "twii"; t = K.ffill(m4, ds, strict=us)
        res["hot"][k] = table(rows, K.hot_flags(t)[1], K.PANIC_MIN)
        res["panic"][k] = table(rows, K.panic_flags(K.ffill(px["vix"], ds, strict=us))[1], K.PANIC_MIN)
        c = [v for _, v in rows]; n = len(c); h = 63
        res["ic"][k] = {"past63": round(spearman(t[h:], [c[i] / c[i - h] for i in range(h, n)]), 2),
                        "next63": round(spearman(t[:n - h], [c[i + h] / c[i] for i in range(n - h)]), 2)}
    hyg = K.px_long("HYG", "2007-04-11", U.http_get, adj=True); ds = [d for d, _ in hyg]
    ief = K.ffill(K.px_long("IEF", "2007-04-11", U.http_get, adj=True), ds); h = [v for _, v in hyg]
    sc = []
    for i in range(63, len(h)):
        ex = math.log(h[i] / h[i - 63]) - .5 * math.log(ief[i] / ief[i - 63])
        sc.append((ds[i], K.pw(-(ex - .01) / 3.8 * 1e4, anc["hyoas"])))
    for k in ("spx", "twii"):
        nh = K.near_high([v for _, v in px[k]]); s = K.ffill(sc, [d for d, _ in px[k]], strict=(k == "twii"))
        lo = next(i for i, v in enumerate(s) if v is not None)
        res["credit"][k] = table(px[k], [a and b is not None and b >= K.CREDIT_MIN for a, b in zip(nh, s)], lo)
    res["meta"] = {"built": str(U.TODAY), "through": str(px["sox"][-1][0]), "gap": GAP,
                   "note": "事件＝標記亮起第一天，60 個交易日內不重複計次；平常＝同期所有交易日"}
    p = U.ROOT / "backtest" / "temp_signals.json"
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1))
    for a in ("hot", "panic", "credit"):
        for k, v in res[a].items(): print(a, k, v["n"], v["d20"], v["d60"])
    print(res["ic"])

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""溫度軌跡圖的股價對照與三種市場標記（v2.6.0，MAINTENANCE §6.34）。

**不計分**：不進 composite、不進三層、不是觸發器。只供「綜合溫度歷史軌跡」那張圖使用。

這一支只放**純函式＋抓價**，由兩個地方共用同一份實作：
  - `scripts/update_data.py`      每日更新，寫 `data.json` 的 `mkt`
  - `scripts/signals_backtest.py` 手動重跑，寫 `backtest/temp_signals.json`
兩邊各寫一份，頁面上的「歷史次數」就會跟「今天有沒有亮」用不同的定義。

三種標記（定義寫在 AGENT_BRIEF §4.7，常數以這裡為準）：
  hot     重建的市場面溫度（SOXX／SPY 算得出來的四項 L1）位於近 252 日最高 5%
  panic   VIX 收盤 ≥ 自 2004-07-22 起、只用前一日以前資料算的第 95 百分位
  credit  指數距 252 日高點 3% 以內，且信用分數（hyoas 同一組錨點）≥ 50
"""
import bisect, datetime as dt, json, math
from zoneinfo import ZoneInfo

EPOCH = "2004-07-22"          # SOXX 滿 757 日、四項都算得出來的第一天；VIX 百分位也從這天起累積
WIN = 252                     # 一年
HOT_PCT = 0.95
PANIC_Q = 0.95
PANIC_MIN = 504               # 百分位至少要有兩年樣本
NEAR_HIGH = 0.97
CREDIT_MIN = 50
SYMS = {"sox": "^SOX", "spx": "^GSPC", "twii": "^TWII", "vix": "^VIX", "soxx": "SOXX", "spy": "SPY"}
# (時區, 收盤後多久才算數)。盤中跑到時最後一根是未完成的 K 棒，要丟掉
CLOSE = {"^TWII": ("Asia/Taipei", dt.time(14, 0))}
CLOSE_US = ("America/New_York", dt.time(16, 30))


# ---------------------------------------------------------------- 抓價
def drop_unfinished(rows, sym, now=None):
    """丟掉還沒收盤的那一根。push 觸發的 Actions 可能在盤中跑。"""
    tz, t = CLOSE.get(sym, CLOSE_US)
    n = (now or dt.datetime.now(dt.timezone.utc)).astimezone(ZoneInfo(tz))
    return [(d, c) for d, c in rows if d < n.date() or (d == n.date() and n.time() >= t)]


def check_daily(rows, sym):
    """Yahoo 有時會把長區間降成週／月頻卻不報錯，密度不夠就當失敗。"""
    if len(rows) < 300: raise RuntimeError(f"{sym}: {len(rows)} rows")
    yrs = (rows[-1][0] - rows[0][0]).days / 365.25
    if len(rows) / yrs < 200: raise RuntimeError(f"{sym}: 不是日頻（每年 {len(rows)/yrs:.0f} 筆）")
    return rows


def px_long(sym, start, get, adj=False):
    """自 start 起的日收盤 [(date, close)]。get＝引擎的 http_get。先 yfinance、再 Yahoo 原始端點。"""
    errs = []
    if not adj:
        try:
            import yfinance as yf
            df = yf.Ticker(sym).history(start=start, interval="1d", auto_adjust=False)
            rows = [(i.date(), float(c)) for i, c in df["Close"].items() if c and c > 0]
            return drop_unfinished(check_daily(rows, sym), sym)
        except Exception as e: errs.append(str(e)[:70])
    try:
        from urllib.parse import quote
        t0 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp())
        t1 = int(dt.datetime.now(dt.timezone.utc).timestamp()) + 86400
        r = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}"
                f"?period1={t0}&period2={t1}&interval=1d&events=div", ua="Mozilla/5.0").json()["chart"]["result"][0]
        tz = ZoneInfo(r["meta"]["exchangeTimezoneName"])
        cs = r["indicators"]["adjclose"][0]["adjclose"] if adj else r["indicators"]["quote"][0]["close"]
        m = {dt.datetime.fromtimestamp(t, tz).date(): float(c) for t, c in zip(r["timestamp"], cs) if c}
        return drop_unfinished(check_daily(sorted(m.items()), sym), sym)
    except Exception as e: errs.append(str(e)[:70])
    raise RuntimeError(f"{sym}: " + " / ".join(errs))


# ---------------------------------------------------------------- 純函式
def pw(v, anchors):
    """與 update_data.pw 同一個分段線性；selftest 會比對兩邊輸出。"""
    a = sorted(tuple(x) for x in anchors)
    if v <= a[0][0]: return float(a[0][1])
    for (v0, s0), (v1, s1) in zip(a, a[1:]):
        if v <= v1: return s0 + (s1 - s0) * (v - v0) / (v1 - v0)
    return float(a[-1][1])


def ffill(rows, days, strict=False):
    """把 rows 對到 days：每天取 ≤ 當天的最後一筆，更早就 None。
    strict＝只取早於當天的：加權收盤時美股還沒開盤，用同一天的美股資料就是偷看半天。"""
    find = bisect.bisect_left if strict else bisect.bisect_right
    ks = [d for d, _ in rows]; out = []
    for d in days:
        k = find(ks, d) - 1
        out.append(rows[k][1] if k >= 0 else None)
    return out


def market_temp(soxx, spy, anchors):
    """L1 裡只靠股價就能重建的四項平均：gsy_runup、gsy_accel、volchg、soxmom。
    算法與 update_data 的 gsy_stats／f_mom 相同（selftest 對帳）。回傳 [(date, 溫度)]。"""
    days = [d for d, _ in soxx]; c = [x for _, x in soxx]; p = ffill(spy, days)
    r = [0.0] + [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    s1 = [0.0]; s2 = [0.0]
    for x in r: s1.append(s1[-1] + x); s2.append(s2[-1] + x * x)
    def vol(i):                       # 到第 i 天為止的 252 個日報酬
        a, b = i - WIN + 1, i + 1
        m = (s1[b] - s1[a]) / WIN
        return math.sqrt(max((s2[b] - s2[a]) - WIN * m * m, 0) / (WIN - 1)) * math.sqrt(252) * 100
    out = []
    for i in range(757, len(c)):
        if p[i - 63] is None: continue
        ret24 = (c[i] / c[i - 504] - 1) * 100
        prior = (c[i - 252] / c[i - 757] - 1) * 100
        mom = ((c[i] / c[i - 63]) - (p[i] / p[i - 63])) * 100
        s = [pw(ret24, anchors["gsy_runup"]), pw(ret24 - prior, anchors["gsy_accel"]),
             pw(vol(i) - vol(i - 252), anchors["volchg"]), pw(mom, anchors["soxmom"])]
        out.append((days[i], sum(s) / 4))
    return out


def hot_flags(vals):
    """每天的一年百分位（平手取平均名次）與是否 ≥ HOT_PCT；不足一年為 None。"""
    pct = [None] * len(vals)
    for i in range(WIN - 1, len(vals)):
        w = vals[i - WIN + 1:i + 1]; v = vals[i]
        pct[i] = (sum(1 for x in w if x < v) + (sum(1 for x in w if x == v) + 1) / 2) / WIN
    return pct, [p is not None and p >= HOT_PCT for p in pct]


def panic_flags(vals):
    """每天的門檻（只用前一天以前的資料，線性內插）與是否達標。"""
    srt, thr = [], []
    for v in vals:
        if len(srt) >= PANIC_MIN:
            k = (len(srt) - 1) * PANIC_Q; f = int(k)
            thr.append(srt[f] + (srt[min(f + 1, len(srt) - 1)] - srt[f]) * (k - f))
        else: thr.append(None)
        bisect.insort(srt, v)
    return thr, [t is not None and v >= t for v, t in zip(vals, thr)]


def near_high(vals):
    return [i >= WIN - 1 and v >= NEAR_HIGH * max(vals[i - WIN + 1:i + 1]) for i, v in enumerate(vals)]


def oas_scores(obs, days, anchors, strict=False):
    """每天的 HY 利差三個月變化分數（hyoas 錨點、91 天基期，與 f_hy 同口徑）；拿不到基期為 None。strict 同 ffill。"""
    find = bisect.bisect_left if strict else bisect.bisect_right
    ks = [d for d, _ in obs]; out = []
    for d in days:
        k = find(ks, d) - 1
        if k < 0 or (d - ks[k]).days > 7: out.append(None); continue
        b = bisect.bisect_right(ks, ks[k] - dt.timedelta(days=91)) - 1
        out.append(None if b < 0 else pw((obs[k][1] - obs[b][1]) * 100, anchors))
    return out


# ---------------------------------------------------------------- data.json 的 mkt
STALE_DAYS = {"twii": 14}     # 台股春節會休市十天以上；其餘一律 6 天
NAMES = {"sox": "費半", "spx": "標普", "twii": "加權", "vix": "VIX", "soxx": "SOXX", "spy": "SPY"}

def stale(px, today):
    """每一條各自檢查停更。rows 的日期是三個指數的聯集，單一指數停住時從最後一列看不出來。"""
    return [f"{NAMES[k]}停在 {px[k][-1][0]}" for k in SYMS if (today - px[k][-1][0]).days > STALE_DAYS.get(k, 6)]

START = "2026-06-01"          # 圖的起點：要看得到費半 2026-06-22 的高點
MAXROWS = 420                 # history 上限 400 筆，多留一點

def build(px, anchors, obs, stats, prev=None):
    """px＝SYMS 各鍵的 [(date, close)]；obs＝HY OAS 或 None（抓不到時沿用 prev 的信用標記）。"""
    prev = prev or {}
    start = dt.date.fromisoformat(START)
    P = {k: dict(px[k]) for k in ("sox", "spx", "twii")}
    r2 = lambda v: None if v is None else round(v, 2)
    m4 = market_temp(px["soxx"], px["spy"], anchors)
    m4 = [x for x in m4 if x[0] >= dt.date.fromisoformat(EPOCH)]
    hd = [d for d, _ in m4]; pct, hot = hot_flags([v for _, v in m4])
    vd = [d for d, _ in px["sox"] if d >= dt.date.fromisoformat(EPOCH)]
    vv = ffill(px["vix"], vd); thr, pan = panic_flags(vv)
    days = sorted(d for d in set().union(*P.values()) if d >= start)[-MAXROWS:]
    M, VX = dict(m4), dict(px["vix"])      # 表格只放當天真的有的 VIX，不放往前補的值
    rows = [[str(d), r2(P["sox"].get(d)), r2(P["spx"].get(d)), r2(P["twii"].get(d)),
             r2(VX.get(d)), None if d not in M else round(M[d], 1)] for d in days]
    out = {"cols": ["d", "sox", "spx", "twii", "vix", "m4"], "rows": rows,
           "asof": {k: str(px[k][-1][0]) for k in ("sox", "spx", "twii", "vix")},
           "hot": {"now": round(m4[-1][1], 1), "pct": round(pct[-1] * 100, 1), "on": hot[-1], "asof": str(hd[-1]),
                   "days": [str(d) for d, f in zip(hd, hot) if f and d >= days[0]]},
           "panic": {"now": round(vv[-1], 1), "thr": round(thr[-1], 1), "on": pan[-1], "asof": str(min(vd[-1], px["vix"][-1][0])),
                     "days": [str(d) for d, f in zip(vd, pan) if f and d >= days[0]]},
           "stats": stats}
    if obs:
        cr = {"asof": str(obs[-1][0])}
        for k in ("spx", "twii"):
            ds = [d for d, _ in px[k]]; nh = near_high([v for _, v in px[k]])
            sc = oas_scores(obs, ds, anchors["hyoas"], strict=(k == "twii"))
            f = [n and s is not None and s >= CREDIT_MIN for n, s in zip(nh, sc)]
            cr[k] = [str(d) for d, x in zip(ds, f) if x and d >= days[0]]
            cr[k + "_on"] = f[-1]
        out["credit"] = cr
    elif prev.get("credit"):
        out["credit"] = prev["credit"]      # asof 還是舊的，頁面與 healthcheck 看得出來
    return out

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 泡沫監控儀表板 v2：每日自動更新 data.json（GitHub Actions）。
v2 架構：三層頻率（L1 市場與情緒 35% / L2 資金與信用 35% / L3 基本面兌現 30%）
＋引爆觸發器面板＋象限定位＋台灣供應鏈 v2（月營收/官方PE/融資/集中度/出口）。
原則：任一來源失敗只記錄並沿用舊值，絕不編造、絕不讓整次更新失敗。"""
import json
import time, re, sys, math, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data.json"
OFFLINE = "--offline" in sys.argv
TODAY = (dt.datetime.utcnow() + dt.timedelta(hours=8)).date()   # 台北日期
UA_DEFAULT = "ai-bubble-monitor/2.0 (github actions; haonung.chiang@gmail.com)"
UA_BROWSER = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
UA_SEC = "Kenny Chiang haonung.chiang@gmail.com"
LOG = []

def log(m):
    LOG.append(str(m)); print(str(m), flush=True)

def http_get(url, ua=None, referer=None):
    if OFFLINE:
        raise RuntimeError("offline mode")
    import requests, time
    h = {"User-Agent": ua or UA_DEFAULT}
    if referer: h["Referer"] = referer
    # 瞬時故障（timeout／連線失敗／5xx）重試 2 次；4xx 不重試——那是我們的問題不是對方的。
    # 約 35 個來源每天各一發，沒有 retry 時一次瞬時 5xx 就讓該指標白白停一天。
    last = None
    for i in range(3):
        try:
            r = requests.get(url, headers=h, timeout=45)
            if r.status_code >= 500 and i < 2:
                last = RuntimeError(f"http {r.status_code}"); time.sleep(2); continue
            r.raise_for_status()
            return r
        except (requests.Timeout, requests.ConnectionError) as ex:
            last = ex
            if i == 2: raise
            time.sleep(2)
    raise last

# ---------------- scoring ----------------
def pw(v, anchors):
    pts = sorted([tuple(a) for a in anchors])
    if v <= pts[0][0]: return float(pts[0][1])
    if v >= pts[-1][0]: return float(pts[-1][1])
    for (v0, s0), (v1, s1) in zip(pts, pts[1:]):
        if v0 <= v <= v1:
            return s0 + (s1 - s0) * (v - v0) / (v1 - v0)

def vix_score(v):
    if v >= 35: return 95.0
    if v >= 28: return 67 + (v - 28) / 7 * 28
    if v >= 18: return 33.0
    if v >= 13: return 50.0
    return 70.0

def zone(s):
    if s is None: return "pending"
    return "green" if s < 33 else ("yellow" if s < 67 else ("orange" if s < 84 else "red"))

# ---------------- 資料新鮮度（fresh） ----------------
# 門檻依各指標的自然更新頻率分組。過去引擎一律寫 "ok"、從不寫 "stale"，
# 而前端有兩處據此畫「⚠ 資料延遲」、TAB2／TAB5 還對使用者承諾了這個標示——
# 等於承諾了一個永遠不會發生的東西（INTERNALS §6、MAINTENANCE §6.13）。
# 日頻的 10 天是刻意寬的：連假加上來源當天沒更新，5–6 天是常態，10 天才代表真的卡住。
IND_MAXAGE = {
    # 日頻自動
    "cape": 10, "mag7": 10, "nvdape": 10, "gsy_runup": 10, "gsy_accel": 10,
    "volchg": 10, "soxmom": 10, "senti": 10, "hyoas": 10, "ccc": 10,
    "orclbond": 10,
    # 季頻 EDGAR（一季結束到 10-Q 進 EDGAR 常態要 6–10 週）
    # `rpo` 自 v2.2.10 起也在這一組：它一直都是季頻，先前歸在日頻 10 天是筆誤，
    # 但因為 asof 落成執行日、永遠不會過期，這個筆誤十個月沒有浮出來。
    "debt": 130, "capexocf": 130, "fcf": 130, "dnagap": 130, "rpo": 130,
    # Census BTOS 雙週調查：參考期結束後約 2 週發布，正常年齡 14–30 天；停擺時整段缺期
    "adopt_pace": 45,
    # 質化，與 healthcheck 的 QUAL_MAXAGE 同一組數字
    "narrative": 21, "circular": 21, "weakcredit": 21,
    "tokens": 75, "vc": 130, "cloudrev": 130,
}
IND_MAXAGE_DEFAULT = 45      # 未列在上表的一律套這個（比照 QUAL_MAXAGE 的慣例）


def asof_date(a):
    """把 asof 解成一個日期。看不懂就回 None——看不懂時寧可不判，不要亂標。

    三種格式都要吃：`YYYY-MM-DD`（多數）、`YYYY-MM`（台灣月營收）、
    `YYYYQn`（EDGAR 季頻，取季末）。後面接括號說明的也解得出來。
    """
    if not isinstance(a, str): return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", a)
    if m: 
        try: return dt.date(*map(int, m.groups()))
        except ValueError: return None
    m = re.match(r"(\d{4})Q([1-4])", a)
    if m:
        y, q = int(m.group(1)), int(m.group(2))
        return dt.date(y, q * 3, 1) + dt.timedelta(days=31)   # 季末之後幾天，夠用
    m = re.match(r"(\d{4})-(\d{2})$|(\d{4})-(\d{2})\D", a)
    if m:
        y, mo = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        try:
            return dt.date(int(y), int(mo), 1) + dt.timedelta(days=31)
        except ValueError:      # 「2026-13」這種打錯的月份
            return None
    return None


def set_fresh(inds):
    """依 asof 與門檻標 fresh。解不出日期就維持 "ok"——標錯比不標更糟。

    這支在原子寫檔的前一行執行，**絕對不可以拋例外**：一旦拋了，當天所有成功
    抓到的資料全部寫不進去，而且壞掉的 asof 還留在 data.json 裡，之後每一次
    執行都會死在同一個地方。所以解析包在 try 裡，出事就當作解不出來。
    """
    for i in inds:
        try:
            d = asof_date(i.get("asof"))
        except Exception:
            d = None
        lim = IND_MAXAGE.get(i["id"], IND_MAXAGE_DEFAULT)
        i["fresh"] = "stale" if (d and (TODAY - d).days > lim) else "ok"


# ---------------- generic fetchers（v1 驗證過） ----------------
def fred_api(series, start):
    """FRED 官方 API（api.stlouisfed.org），要環境變數 FRED_API_KEY（repo secret，免費申請）。

    **金鑰絕不能出現在任何 log 或例外訊息裡**：requests 的 HTTPError 會把整個 URL（含 api_key=）
    印進訊息，而 attempt() 會把例外原樣寫進 Actions 日誌。所以這裡自己發請求、只回報狀態碼。
    """
    import os, requests
    key = os.environ.get("FRED_API_KEY", "").strip()
    if not key: raise RuntimeError("沒有 FRED_API_KEY")
    if OFFLINE: raise RuntimeError("offline mode")
    try:
        r = requests.get("https://api.stlouisfed.org/fred/series/observations",
                         params={"series_id": series, "api_key": key, "file_type": "json",
                                 "observation_start": start},
                         headers={"User-Agent": UA_DEFAULT}, timeout=45)
    except Exception as e:
        raise RuntimeError(f"FRED API {series}：連線失敗（{type(e).__name__}）") from None
    if r.status_code != 200:
        raise RuntimeError(f"FRED API {series}：http {r.status_code}")
    out = []
    for o in r.json().get("observations", []):
        try: out.append((dt.date.fromisoformat(o["date"]), float(o["value"])))
        except (KeyError, ValueError): pass      # FRED 用 "." 表示缺值
    if not out: raise RuntimeError(f"FRED API {series}: empty")
    return out

def fred_direct(series, days=620):
    """直接向 FRED 要資料：有 FRED_API_KEY 走官方 API，沒有或失敗再試 fredgraph.csv。

    fredgraph.csv 自 2026-12-19 起對 Actions、雲端容器、連 Mac 本機都回 403（Akamai），
    所以官方 API 是現在真正會成功的那一條（v2.5.3，MAINTENANCE §6.32）。csv 留著以防哪天解封。
    """
    start = (TODAY - dt.timedelta(days=days)).isoformat()
    try:
        return fred_api(series, start)
    except Exception as e_api:
        api_err = str(e_api)
    try:
        return fred_csv(series, start)
    except Exception as e_csv:
        raise RuntimeError(f"{api_err}；fredgraph.csv：{str(e_csv)[:80]}") from None

def fred_csv(series, start):
    txt = http_get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd={start}").text
    out = []
    for line in txt.strip().splitlines()[1:]:
        p = line.split(",")
        if len(p) >= 2 and re.match(r"\d{4}-\d{2}-\d{2}", p[0]):
            try: out.append((dt.date.fromisoformat(p[0]), float(p[1])))
            except ValueError: pass
    if not out: raise RuntimeError(f"FRED {series}: empty")
    return out


# FRED 擋 GitHub Actions 的 IP（2026-12-19、12-21 連兩次九條全失敗，雲端容器同樣回 403）。
# 比照關務署（§6.29）：Mac 端 scripts/fetch_feeds.py 用上面那支 fred_direct() 抓，
# 寫進 feeds/fred.json 推上來；引擎先直連、失敗才讀檔——同一把尺，只是換一條路拿。
# **feed 裡的每一筆觀測都帶 FRED 自己的日期**，所以 asof 照樣誠實；
# 這裡只多擋一件事：feed 本身太久沒更新就不用（Mac 端停了），讓呼叫端照常失敗、沿用舊值。
FRED_FEED = ROOT / "feeds" / "fred.json"
FRED_FEED_MAXAGE_H = 96          # 抓取時間起算。涵蓋週末＋一天容錯；再舊就是 Mac 端停了
FRED_FEED_DAYS = 1200            # Mac 端每條抓的窗；必須 ≥ 引擎任何一處 fred(..., days) 的最大值
# 引擎經 fred() 用到的全部序列（VIXCLS 不在內：f_vixv 直連失敗改走 yfinance，不吃 feed）。新增一處 fred 呼叫而沒把序列加進來，那條在 Actions 上就只能直連——
# selftest 會掃原始碼比對這張表，漏了直接失敗。
FRED_SERIES = ("BAMLH0A0HYM2", "BAMLH0A3HYC", "BAMLC0A0CM", "FEDFUNDS", "USINFO",
               "CPIAUCSL", "DGS10", "SAHMREALTIME", "IMP5830")
FRED_VIA_FEED = set()            # 這一輪實際由 feed 供應的序列，寫進 meta.lastAutoRun.feed

def fred_feed_obs(j, series, days, now=None):
    """從 feed 內容取一條序列（純函式，selftest 用）。過期、缺序列、空窗一律丟例外。

    feed 形狀：{"series": {"DGS10": {"fetched_at": ISO 時間, "obs": [["YYYY-MM-DD", 值], ...]}, ...}}。
    抓取時間逐條記——Mac 端某一條抓失敗時沿用那條的舊資料，整份共用一個時間就會替它謊報新鮮度。
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    ent = (j.get("series") or {}).get(series)
    if not ent or not ent.get("obs"): raise RuntimeError(f"feed 沒有 {series}")
    got = dt.datetime.fromisoformat(str(ent["fetched_at"]))
    if got.tzinfo is None: got = got.replace(tzinfo=dt.timezone.utc)
    age_h = (now - got).total_seconds() / 3600
    if age_h > FRED_FEED_MAXAGE_H:
        raise RuntimeError(f"feed 的 {series} 過期（抓取後 {age_h:.0f} 小時，上限 {FRED_FEED_MAXAGE_H}）")
    start = TODAY - dt.timedelta(days=days)
    out = [(dt.date.fromisoformat(d), float(v)) for d, v in ent["obs"] if dt.date.fromisoformat(d) >= start]
    if not out: raise RuntimeError(f"feed 的 {series} 在窗內沒有資料")
    return out

def fred(series, days=620):
    try:
        return fred_direct(series, days)
    except Exception as e_direct:
        try:
            obs = fred_feed_obs(json.loads(FRED_FEED.read_text(encoding="utf-8")), series, days)
        except Exception as e_feed:
            raise RuntimeError(f"FRED {series}：直連失敗（{str(e_direct)[:60]}）；feed 也不能用（{str(e_feed)[:80]}）")
        FRED_VIA_FEED.add(series)
        log(f"[FRED] {series} 直連失敗（{str(e_direct)[:60]}），改用 Mac 端 feed（末筆 {obs[-1][0]}）")
        return obs

def fred_back(obs, back_days):
    """從已取得的 FRED 觀測序列取 back_days 天前的值；序列不夠長回 None。"""
    d_last = obs[-1][0]
    for d, v in reversed(obs):
        if d <= d_last - dt.timedelta(days=back_days):
            return v
    return None

def fred_latest_and_back(series, back_days, days=620):
    obs = fred(series, days)
    d_last, v_last = obs[-1]
    return d_last, v_last, fred_back(obs, back_days)

def stooq(sym, days=1500):
    d1 = (TODAY - dt.timedelta(days=days)).strftime("%Y%m%d")
    txt = http_get(f"https://stooq.com/q/d/l/?s={sym}&i=d&d1={d1}&d2={TODAY.strftime('%Y%m%d')}").text
    out = []
    for line in txt.strip().splitlines()[1:]:
        p = line.split(",")
        if len(p) >= 5 and re.match(r"\d{4}-\d{2}-\d{2}", p[0]):
            try:
                c = float(p[4])
                if c > 0: out.append((dt.date.fromisoformat(p[0]), c))
            except ValueError: pass
    if len(out) < 30: raise RuntimeError(f"stooq {sym}: {len(out)} rows")
    return out

def yahoo_chart(sym, rng="4y"):
    from urllib.parse import quote
    j = http_get(f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(sym)}?range={rng}&interval=1d",
                 ua=UA_BROWSER).json()
    res = j["chart"]["result"][0]
    out = [(dt.datetime.utcfromtimestamp(t).date(), float(c))
           for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]) if c]
    if len(out) < 30: raise RuntimeError(f"yahoo {sym}: {len(out)} rows")
    return out

def yf_chart(sym, rng="4y"):
    if OFFLINE: raise RuntimeError("offline mode")
    import yfinance as yf
    df = yf.Ticker(sym).history(period=rng, interval="1d", auto_adjust=False)
    rows = [(idx.date(), float(c)) for idx, c in df["Close"].items() if c and c > 0]
    if len(rows) < 30: raise RuntimeError(f"yfinance {sym}: {len(rows)} rows")
    return rows

# 三層備援當次真正命中哪一層。TW_SRC 是靜態表、說不出這件事，卡片因此只能寫
# 「三層備援」；有了這份就能比照 senti 的 sub 誠實顯示當次來源。
PX_HIT = {}


def px_rows(ysym, ssym=None, rng="4y"):
    errs = []
    for label, fn in (("yfinance", lambda: yf_chart(ysym, rng)),
                      ("Yahoo raw", lambda: yahoo_chart(ysym, rng))):
        try:
            r = fn(); PX_HIT[ysym] = label; return r
        except Exception as e: errs.append(str(e)[:70])
    if ssym:
        try:
            r = stooq(ssym); PX_HIT[ysym] = "Stooq"; return r
        except Exception as e: errs.append(str(e)[:70])
    PX_HIT.pop(ysym, None)
    raise RuntimeError(" / ".join(errs))

def series_stats(rows):
    closes = [c for _, c in rows]
    last_d, last_c = rows[-1]
    st = {"date": last_d, "close": last_c}
    if len(closes) >= 200: st["dma200"] = sum(closes[-200:]) / 200
    if len(closes) >= 253: st["chg52w"] = (last_c / closes[-253] - 1) * 100
    if len(closes) >= 64:  st["chg3m"] = (last_c / closes[-64] - 1) * 100
    if len(closes) >= 253:
        w = closes[-253:]
        st["pos52w"] = (last_c - min(w)) / (max(w) - min(w)) * 100 if max(w) > min(w) else 50.0
    return st

def gsy_stats(rows):
    """Greenwood-Shleifer 統計：24個月漲幅、加速度、波動率一年變化（需約3年資料）。"""
    closes = [c for _, c in rows]
    n = len(closes)
    st = {}
    if n >= 505:
        st["ret24"] = (closes[-1] / closes[-505] - 1) * 100
    if n >= 758:
        prior24 = (closes[-253] / closes[-758] - 1) * 100
        st["accel"] = st["ret24"] - prior24
    if n >= 505:
        def vol(seg):
            rets = [math.log(seg[i] / seg[i - 1]) for i in range(1, len(seg)) if seg[i - 1] > 0]
            m = sum(rets) / len(rets)
            return math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(252) * 100
        st["vol1y"] = vol(closes[-253:])
        st["volchg"] = st["vol1y"] - vol(closes[-505:-252])
    return st

CAPE_DENOM_MAXDAYS = 100   # 官方檔最新月份的一號起算，再舊就不能用（分母約每月漂移 0.5%，AGENT_BRIEF §4.1）
CAPE_ROLL_MAXDAYS = 45     # 價格推估最多延續幾天（AGENT_BRIEF §4.1）

def shiller_denoms(blob):
    """席勒官方 ie_data.xls → {(年, 月): 分母}。分母＝當月股價 ÷ 當月 CAPE，
    也就是 10 年平均實質盈餘換算成當月幣值。欄位用表頭認，不寫死欄號。"""
    import xlrd                      # .xls 是舊格式，標準函式庫讀不了
    sh = xlrd.open_workbook(file_contents=blob).sheet_by_name("Data")
    hr = next((r for r in range(min(20, sh.nrows)) if str(sh.cell_value(r, 0)).strip() == "Date"), None)
    if hr is None: raise RuntimeError("shiller: 找不到表頭")
    head = [str(sh.cell_value(hr, c)).strip() for c in range(sh.ncols)]
    cp, cc = head.index("P"), head.index("CAPE")
    out = {}
    for r in range(hr + 1, sh.nrows):
        d, p, k = sh.cell_value(r, 0), sh.cell_value(r, cp), sh.cell_value(r, cc)
        if not all(isinstance(x, float) for x in (d, p, k)) or k <= 0: continue
        y = int(d); m = round((d - y) * 100)          # 2026.1 是 10 月、2026.01 是 1 月
        if 1 <= m <= 12: out[(y, m)] = p / k
    if len(out) < 1500: raise RuntimeError(f"shiller: 只解出 {len(out)} 個月")
    return out

def shiller_latest():
    """官方檔最新一個月的 ("YYYY-MM", 分母)。檔案網址帶版本碼、會變，要從首頁認。"""
    html = http_get("https://shillerdata.com/", ua=UA_BROWSER).text
    m = re.search(r'(?:https?:)?//[^"\'\s]+/ie_data\.xls[^"\'\s]*', html)
    if not m: raise RuntimeError("shiller: 首頁找不到 ie_data.xls")
    url = m.group(0).replace("&amp;", "&")
    den = shiller_denoms(http_get("https:" + url[url.index("//"):], ua=UA_BROWSER).content)
    k = max(den)
    if not (100 < den[k] < 500): raise RuntimeError(f"shiller: 分母不合理 {den[k]:.1f}")
    return f"{k[0]}-{k[1]:02d}", den[k]

def cape_rollforward(base_val, base_date, spy_rows):
    """以 SPY 價格把 CAPE 基準值滾動到最新收盤。回傳 (推估值, 距基準天數, 最新收盤日)。

    base_date 是台北執行日。引擎在台北早上跑，那天的實測值反映**前一個**美股收盤，
    所以基準價取「嚴格早於基準日」的最後一筆。v2.6.0 以前取「≤ 基準日」：隔天再跑時
    基準日當天的收盤也進來了，等於漏掉一天漲跌（2026-11-23 那次少算 4.7%，§6.35）。
    找不到基準價時回傳 (None, 天數, 最新日)。
    """
    last_d, last_c = spy_rows[-1]
    prior = [c for d, c in spy_rows if d < base_date]
    days = (last_d - base_date).days
    if not prior or prior[-1] <= 0:
        return None, days, last_d
    return base_val * last_c / prior[-1], days, last_d

def slickcharts_mag7():
    html = http_get("https://www.slickcharts.com/sp500").text
    w = {}
    for t in ["NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "GOOG", "META", "TSLA"]:
        m = re.search(r">" + t + r"</a></td>\s*<td[^>]*>([0-9.]+)%?</td>", html) or \
            re.search(r"/symbol/" + t + r'"[^>]*>[^<]*</a>.*?([0-9]{1,2}\.[0-9]{2})%', html, re.S)
        if m: w[t] = float(m.group(1))
    if len(w) < 8: raise RuntimeError(f"slickcharts: {len(w)}/8")
    return sum(w.values())

# ---------------- v2 新增：情緒與信用 ----------------
def cboe_putcall():
    html = http_get("https://www.cboe.com/us/options/market_statistics/daily/", ua=UA_BROWSER,
                    referer="https://www.cboe.com/").text
    def grab(label):
        m = re.search(label + r"[^0-9]{0,120}?([0-9]\.[0-9]{1,3})", html, re.S | re.I)
        return float(m.group(1)) if m else None
    eq = grab(r"EQUITY PUT/CALL RATIO")
    if eq is None: raise RuntimeError("cboe: equity ratio not found")
    return {"equity": eq, "total": grab(r"TOTAL PUT/CALL RATIO"), "index": grab(r"INDEX PUT/CALL RATIO")}

def cnn_fear_greed():
    """CNN Fear & Greed 綜合情緒指數（0–100 貪婪度，日更）。
    2026-08-10 接入：當時 CBOE 時好時壞，senti 需要一個穩定的輸入。
    端點已以 WebFetch 驗證活著；Actions runner 通不通由 meta.lastAutoRun.streak 見真章，
    失敗就退出當次平均、不報錯（已列入 healthcheck 的 KNOWN_FAIL 與 brief §9）。"""
    j = http_get("https://production.dataviz.cnn.io/index/fearandgreed/graphdata",
                 ua=UA_BROWSER, referer="https://www.cnn.com/markets/fear-and-greed").json()
    fg = j["fear_and_greed"]
    v = float(fg["score"])
    if not (0 <= v <= 100): raise RuntimeError(f"fg implausible {v}")
    d = str(fg.get("timestamp", ""))[:10]
    return (d if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else str(TODAY)), v

def orcl_bond_yield():
    html = http_get("https://public.com/bonds/corporate/oracle-corp/orcl-4.375-05-15-2055-68389xbg9",
                    ua=UA_BROWSER).text
    m = re.search(r"([0-9]{1,2}\.[0-9]{1,2})%\s*(?:YTM|[Yy]ield)", html) or \
        re.search(r"[Yy]ield[^0-9]{0,30}([0-9]{1,2}\.[0-9]{1,2})", html)
    if not m: raise RuntimeError("public.com: yield not found")
    v = float(m.group(1))
    if not (2 < v < 20): raise RuntimeError(f"orcl bond implausible {v}")
    return v

# ---------------- v2 新增：RPO 合約儲備 ----------------
RPO_CIKS = {"MSFT": "0000789019", "GOOGL": "0001652044", "ORCL": "0001341439"}

def rpo_backlog():
    """回傳 (yoy%, 合計 $B, 明細字串, 申報期別)。

    第四個回傳值是給 `asof` 用的。v2.2.10 之前 `f_rpo` 呼叫 `upd()` 不帶 `asof`，
    於是它落成執行日——而這一項的底層是季報，實際落後 6–10 週。後果有兩層：
    卡片對使用者謊報新鮮度（§8.4「asof 一律填資料本身的日期」），而且因為
    asof 永遠是今天，`IND_MAXAGE` 那 10 天的門檻**永遠不會觸發**，等於沒有守衛。
    取三家裡**最舊**的那個期別是刻意的：合成值的新鮮度由最落後的成分決定，
    取最新的會樂觀報。
    """
    tot_now = tot_prior = 0.0
    det, latests = [], []
    for co, cik in RPO_CIKS.items():
        j = http_get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/RevenueRemainingPerformanceObligation.json",
                     ua=UA_SEC).json()
        pts = {}
        for u in j.get("units", {}).get("USD", []):
            if u.get("end") and u.get("val") is not None:
                pts[u["end"]] = max(pts.get(u["end"], 0), float(u["val"]))
        if not pts: continue
        ends = sorted(pts)
        latest = ends[-1]
        target = dt.date.fromisoformat(latest) - dt.timedelta(days=365)
        prior = min(ends, key=lambda e: abs((dt.date.fromisoformat(e) - target).days))
        if abs((dt.date.fromisoformat(prior) - target).days) > 75: continue
        tot_now += pts[latest]; tot_prior += pts[prior]
        latests.append(latest)
        det.append(f"{co} ${pts[latest] / 1e9:.0f}B({latest[:7]})")
    if tot_prior <= 0: raise RuntimeError("rpo: insufficient history")
    return ((tot_now / tot_prior - 1) * 100, tot_now / 1e9, "＋".join(det),
            min(latests)[:7] if latests else None)


# ---------------- v2.4 新增：Census BTOS 企業 AI 採用率 ----------------
BTOS_URL = "https://www.census.gov/hfp/btos/downloads/National.xlsx"
BTOS_BACK = 13      # 每兩週一期，13 期 ≈ 26 週 ≈ 半年

def _xlsx_sheets(blob):
    """只用標準庫讀 xlsx，回傳 {工作表名: [[儲存格字串或數字...], ...]}。

    刻意不引入 openpyxl：workflow 的依賴是釘死版本的（見 update.yml 的註解），
    為了一個檔案多釘一個套件不划算。BTOS 檔的結構很單純（共享字串＋數字），
    這裡只處理 s／inlineStr／str／數字四種儲存格，其他型態一律當字串。
    """
    import zipfile, io, xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
          "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}
    z = zipfile.ZipFile(io.BytesIO(blob))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
    rels = {r.get("Id"): r.get("Target") for r in
            ET.fromstring(z.read("xl/_rels/workbook.xml.rels")).findall("pr:Relationship", ns)}
    out = {}
    for sh in ET.fromstring(z.read("xl/workbook.xml")).find("m:sheets", ns):
        target = rels[sh.get(f"{{{ns['r']}}}id")].lstrip("/")
        path = target if target.startswith("xl/") else "xl/" + target
        rows = []
        for row in ET.fromstring(z.read(path)).iter(f"{{{ns['m']}}}row"):
            cells = {}
            for c in row.findall("m:c", ns):
                ref = re.match(r"([A-Z]+)", c.get("r")).group(1)
                col = 0
                for ch in ref: col = col * 26 + ord(ch) - 64
                t, v = c.get("t"), c.find("m:v", ns)
                if t == "s" and v is not None: val = shared[int(v.text)]
                elif t == "inlineStr": val = "".join(x.text or "" for x in c.iter(f"{{{ns['m']}}}t"))
                elif v is None: val = None
                elif t in ("str", "e", "b"): val = v.text
                else:
                    try: val = float(v.text)
                    except ValueError: val = v.text
                cells[col - 1] = val
            rows.append([cells.get(i) for i in range(max(cells) + 1)] if cells else [])
        out[sh.get("name")] = rows
    return out

def _btos_back(cyc, n):
    """BTOS 期別 YYYYCC 往前 n 期（每年 26 期；53 週年份的第 26 期是 3 週，期數不變）。"""
    y, c = int(cyc[:4]), int(cyc[4:]) - n
    while c <= 0:
        y, c = y - 1, c + 26
    return f"{y}{c:02d}"

def btos_ai_pace():
    """回傳 (半年變化 pp, 最新採用率 %, 13 期前採用率 %, 最新期別, 參考期結束日 YYYY-MM-DD)。

    題目用文字辨識、不用 Question ID：Census 2025-12 換過題目、之後又把 AI 改稱 SI，
    題號不保證穩定，但「過去兩週＋任何業務功能＋不是問員工」這三個特徵是這一題獨有的。
    13 期前那格是停擺缺期（'.'）或不存在時直接丟例外——沿用舊值，不往前找替代期，
    否則「半年變化」會悄悄變成七個月或八個月的變化。
    """
    sheets = _xlsx_sheets(http_get(BTOS_URL, ua=UA_BROWSER).content)
    est = sheets.get("Response Estimates")
    if not est: raise RuntimeError("btos: 找不到 Response Estimates 工作表")
    hdr = [str(h) if h is not None else "" for h in est[0]]
    row = None
    for r in est[1:]:
        q = str(r[1] or "").lower() if len(r) > 3 else ""
        if (q.startswith("in the last two weeks, did this business use")
                and "business functions" in q and "employees" not in q and str(r[3]).strip() == "Yes"):
            row = r; break
    if row is None: raise RuntimeError("btos: 找不到 AI 使用題的 Yes 列（題目改了？）")
    def val(c):
        if c not in hdr: return None
        x = row[hdr.index(c)] if hdr.index(c) < len(row) else None
        try: return float(str(x).strip().rstrip("%"))
        except (TypeError, ValueError): return None
    cycles = sorted((h for h in hdr if re.fullmatch(r"\d{6}", h)), reverse=True)
    latest = next((c for c in cycles if val(c) is not None), None)
    if latest is None: raise RuntimeError("btos: 沒有任何一期有值")
    back = _btos_back(latest, BTOS_BACK)
    if val(back) is None: raise RuntimeError(f"btos: 13 期前（{back}）沒有值")
    ref_end = None
    for r in sheets.get("Collection and Reference Dates", [])[1:]:
        if len(r) > 7 and r[3] is not None and str(r[3]).split(".")[0] == latest and isinstance(r[7], float):
            ref_end = (dt.date(1899, 12, 30) + dt.timedelta(days=int(r[7]))).isoformat()
    if ref_end is None: raise RuntimeError(f"btos: 找不到 {latest} 的參考期結束日")
    return val(latest) - val(back), val(latest), val(back), latest, ref_end

# ---------------- v2 新增：台灣公開數據 ----------------
TW_BASKET = [("2330", "台積電", "晶圓代工"), ("2317", "鴻海", "AI伺服器組裝"), ("2382", "廣達", "AI伺服器ODM"),
             ("3231", "緯創", "ODM/GPU板"), ("6669", "緯穎", "CSP直供伺服器"), ("3017", "奇鋐", "散熱"),
             ("2308", "台達電", "電源/液冷"), ("3661", "世芯-KY", "ASIC"), ("3443", "創意", "ASIC"),
             ("2345", "智邦", "交換器")]

def tw_monthly_rev():
    arr = http_get("https://openapi.twse.com.tw/v1/opendata/t187ap05_L", ua=UA_BROWSER).json()
    idx = {r.get("公司代號"): r for r in arr}
    table, wsum, wtot = [], 0.0, 0.0
    month = None
    for code, name, role in TW_BASKET:
        r = idx.get(code)
        if not r: continue
        try:
            yoy = float(r["營業收入-去年同月增減(%)"])
            mom = float(r["營業收入-上月比較增減(%)"])
            rev = float(r["營業收入-當月營收"])
        except (KeyError, ValueError, TypeError):
            continue
        month = r.get("資料年月", month)
        table.append({"code": code, "name": name, "role": role,
                      "yoy": round(yoy, 1), "mom": round(mom, 1), "rev": round(rev / 1e6, 1)})
        wsum += yoy * rev; wtot += rev
    if not table or wtot <= 0: raise RuntimeError("tw rev: no basket rows")
    comp = wsum / wtot
    if month and len(month) == 5:
        month = f"{int(month[:3]) + 1911}-{month[3:]}"
    return round(comp, 1), table, month

def tw_bwibbu():
    arr = http_get("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL", ua=UA_BROWSER).json()
    idx = {r.get("Code"): r for r in arr}
    out = {}
    for code, name, _ in TW_BASKET:
        r = idx.get(code)
        if r:
            try:
                out[code] = {"pe": float(r["PEratio"]) if r["PEratio"] else None,
                             "pb": float(r["PBratio"]) if r["PBratio"] else None}
            except (ValueError, TypeError):
                pass
    if "2330" not in out or not out["2330"]["pe"]: raise RuntimeError("bwibbu: no 2330")
    d = arr[0].get("Date", "")
    if len(d) == 7: d = f"{int(d[:3]) + 1911}-{d[3:5]}-{d[5:]}"
    return out, d

def _margin_on(dstr):
    """抓某一天的融資餘額。非交易日回 None，抓失敗也回 None（讓呼叫端自己決定要不要往前找）。"""
    try:
        j = http_get(f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?response=json&date={dstr}&selectType=MS",
                     ua=UA_BROWSER).json()
    except Exception:
        return None
    # 解析也要包在 try 裡：表格出現「--」、空格或欄位挪動時會 ValueError，而這支
    # 被回補迴圈呼叫 45 次，任何一天壞掉都會讓整個 attempt("TW 融資餘額") 失敗、
    # 連當日值都寫不進去。回 None 讓呼叫端跳過那一天就好。
    try:
        if j.get("stat") != "OK":
            return None
        for t in (j.get("tables") or [j]):
            for row in t.get("data", []):
                if row and "融資金額" in str(row[0]):
                    return round(float(str(row[-1]).replace(",", "")) / 1e6, 1)   # 仟元→十億元
    except Exception:
        return None
    return None


def tw_margin_balance():
    for back in range(0, 10):
        d = (TODAY - dt.timedelta(days=back)).strftime("%Y%m%d")
        bal = _margin_on(d)
        if bal is not None:
            return d, bal
    raise RuntimeError("margin: no trading day found in 10 days")


MARGN_TREND = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN_TREND"
MARGN_HISTORY = "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN_HISTORY"
BFIJ3U = "https://www.twse.com.tw/rwd/zh/marginTrading/BFIJ3U"


def tw_margin_trend(days=60):
    """一次取回近 N 個交易日的融資餘額／張數、融券張數與市值。

    來源是 TWSE 臺股儀表板（`/dashboard/zh/credit/margin.html`）背後的端點，2026-09-24 接入。
    **`days` 實測被伺服器夾在 60**：要 90 或 400 都只回 60 筆，所以這裡不假設拿得到更多，
    也不要把 need 調到 60 以上。

    單位：`marginAmt` 仟元 → `bal` 十億元（與 `_margin_on()` 同一把尺）；
    `marketValue` 億元。回傳依日期遞增。
    """
    # v2.3.2（2026-11-11）：往回找最近一個有資料的日期，比照 tw_credit_risk()。
    # 原本只送 TODAY——那是**台北的執行日**，排程落在週二～週六 06:30，週六送的是非交易日。
    # 2026-11-07（週六）這一支第一次失敗，連帶擋住 11-09 的每週覆核（MAINTENANCE §6.26）。
    # 只對「stat 不是 OK／解析後是空的」往回退；連線例外直接往上丟——http_get 已重試三次，
    # 換日期救不了連不上的端點，只會把一次逾時放大成五次。
    why = None
    for back in range(0, 10):
        dstr = (TODAY - dt.timedelta(days=back)).strftime("%Y%m%d")
        j = http_get(f"{MARGN_TREND}?response=json&date={dstr}&days={days}",
                     ua=UA_BROWSER).json()
        if j.get("stat") != "OK":
            why = f"MI_MARGN_TREND stat={j.get('stat')}（date={dstr}）"
            continue
        out = []
        for r in j.get("data", []):
            try:
                d = str(r["date"])
                out.append({"d": f"{d[:4]}-{d[4:6]}-{d[6:]}",
                            "bal": round(float(r["marginAmt"]) / 1e6, 1),
                            "mshr": float(r["marginShr"]),
                            "sshr": float(r["shortShr"]),
                            "mktval": float(r["marketValue"])})
            except (KeyError, TypeError, ValueError):
                continue          # 單日壞掉就跳過那一天，不要讓整批失敗
        out.sort(key=lambda x: x["d"])
        if out:
            return out
        why = f"MI_MARGN_TREND: 解析後是空的（date={dstr}）"
    raise RuntimeError(f"{why}；往回 10 天都沒有可用資料")


def tw_credit_risk():
    """整體融資維持率與追繳／處分戶數（TWSE BFIJ3U）。

    **這支只保留約一個月**——2026-09-24 實測 09-08 之後可得、07-01 已無資料，
    而且沒有可往回撈的參數。所以它跟 `margin_hist` 當初的處境不同：那條可以回補，
    這條只能每天存一筆自己長。錨點因此**不是統計分位數而是制度常數**
    （130% 追繳線、166% 市場慣用警戒線），見 brief §4.6。
    """
    for back in range(0, 10):
        d = (TODAY - dt.timedelta(days=back)).strftime("%Y%m%d")
        try:
            j = http_get(f"{BFIJ3U}?response=json&date={d}", ua=UA_BROWSER).json()
        except Exception:
            continue
        if j.get("stat") != "OK":
            continue
        try:
            return (f"{d[:4]}-{d[4:6]}-{d[6:]}",
                    float(j["keepRate"]),
                    int(j.get("callAccNum") or 0),
                    int(j.get("exeAccNum") or 0),
                    int(j.get("belowAccNum") or 0))
        except (KeyError, TypeError, ValueError):
            continue
    raise RuntimeError("BFIJ3U: 10 天內沒有可用資料")


def tw_credit_turnover():
    """信用交易占成交總值比重（%）——**直接取證交所公布的月頻官方值，不自己推導**。

    2026-09-24 實測：用 BFIJ3U 的 `crdAmt` 除以 FMTQIK 的當日成交金額，得到的是 13.3%，
    而證交所自己公布的 2026/08 是 6.09%——兩者差一倍，官方口徑應含雙邊計算。
    自己算會在頁面上印出一個跟來源打架的數字，所以這一項刻意放棄日頻、改讀官方月值。
    同一支端點也提供 2000 年以來的年度序列，是 §4.6 這兩根錨點的唯一校準來源。
    """
    j = http_get(f"{MARGN_HISTORY}?response=json", ua=UA_BROWSER).json()
    if j.get("stat") != "OK":
        raise RuntimeError(f"MI_MARGN_HISTORY stat={j.get('stat')}")
    rows = [r for r in j.get("data", []) if r.get("creditRatio") is not None]
    if not rows:
        raise RuntimeError("MI_MARGN_HISTORY: 沒有 creditRatio")
    last = rows[-1]
    pe = str(last.get("periodEnd") or "")
    asof = f"{pe[:4]}-{pe[4:6]}" if len(pe) >= 6 else str(last.get("year") or TODAY.year)
    return asof, float(last["creditRatio"]), float(last.get("marginRatio") or 0), rows


def backfill_margin_hist(hist, need=21, max_back=45):
    """把 margin_hist 往回補到至少 need 筆。

    這條序列原本只靠引擎每天追加一筆長出來，所以「20 日變動」要等 21 個交易日才算得出來，
    期間 tw_margin 是 null、而籌碼是單點子群 → 整組 20% 被剔除、tw.heat 以 0.8 分母歸一
    （MAINTENANCE §4 那條坑）。但 MI_MARGN 本來就吃 date= 參數，往回抓就補得起來——
    等了兩次才發現不必等，這是「以為做不到、其實沒試過」的典型。

    只在筆數不足時做（補滿之後每次執行都會直接跳過），且**不覆蓋既有筆**——
    history 只附加、既有值原樣保留，是這套系統的硬規矩。
    """
    if len(hist) >= need:
        return 0
    have = {h["d"] for h in hist}

    # v2.3.0（2026-09-24）：先試 MI_MARGN_TREND——一次呼叫拿 60 個交易日，
    # 取代原本最多 45 次的逐日迴圈。逐日那條留著當備援：TREND 是儀表板端點，
    # 比 MI_MARGN 新，壞掉的機率不見得比較低，而舊路徑已經驗證過兩年。
    try:
        rows = tw_margin_trend()
        added = [{"d": r["d"], "bal": r["bal"]} for r in rows if r["d"] not in have]
        if added:
            hist.extend(added)
            hist.sort(key=lambda h: h["d"])
            log(f"[margin] TREND 一次回補 {len(added)} 筆")
            return len(added)
    except Exception as e:
        log(f"[margin] TREND 回補失敗（改走逐日備援）：{e}")

    added = []
    for back in range(1, max_back + 1):
        if len(hist) + len(added) >= need + 4:      # 多補幾筆當緩衝，不無限往回抓
            break
        day = TODAY - dt.timedelta(days=back)
        if day.weekday() >= 5:                      # 六日直接跳過，省一半請求
            continue
        dd = day.isoformat()
        if dd in have:
            continue
        bal = _margin_on(day.strftime("%Y%m%d"))
        if bal is not None:
            added.append({"d": dd, "bal": bal})
        time.sleep(0.3)                             # 對 TWSE 客氣一點
    if added:
        hist.extend(added)
        hist.sort(key=lambda h: h["d"])
    return len(added)


def tw_day_trade_ratio():
    """當日沖銷交易總買進成交金額占市場比重 %（TWSE TWTB4U）。

    回應第一張表就是市場統計（title 含「當日沖銷交易統計資訊」），第二張是逐檔明細。
    欄位位置**不寫死**——照 fields 找「買進成交金額占市場比重」那一欄的索引再取值，
    來源改欄序時才不會安靜地拿錯數字（2026-08-17 實測 fields 六欄、買進占比在第 4 欄）。
    """
    for back in range(0, 10):
        d = (TODAY - dt.timedelta(days=back)).strftime("%Y%m%d")
        try:
            j = http_get(f"https://www.twse.com.tw/rwd/zh/dayTrading/TWTB4U?response=json&date={d}",
                         ua=UA_BROWSER).json()
        except Exception:
            continue
        if j.get("stat") != "OK":
            continue
        for t in (j.get("tables") or [j]):
            if "統計資訊" not in str(t.get("title", "")):
                continue
            fields = t.get("fields") or []
            idx = next((n for n, f in enumerate(fields)
                        if "買進成交金額" in f and "占市場比重" in f), None)
            rows = t.get("data") or []
            if idx is None or not rows:
                continue
            return d, round(float(str(rows[0][idx]).replace(",", "").replace("%", "")), 2)
    raise RuntimeError("day trade: no trading day found in 10 days")


RWD_MI_INDEX = ("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
                "?date={d}&type=IND&response=json")
IDX_NAMES = {"taiex": "發行量加權股價指數", "elec": "電子工業類指數"}


def _num(x):
    """TWSE 的數字帶千分位；漲跌欄還包著 HTML。這裡只吃收盤指數欄。"""
    return float(re.sub(r"[^0-9.\-]", "", str(x)))


def tw_index_on(day):
    """抓某一天的 TAIEX 與電子工業類指數。`day` 是 date 或 YYYYMMDD 字串。

    **走 RWD 的 `?date=` 而不是 openapi 的當日快照**，理由有兩個：
    openapi 沒有歷史（`idx_hist` 因此只能一天長一筆、中斷就重等 21 天），
    而且 openapi 那份把價格指數、報酬指數、臺灣指數公司的指數混在同一個 273 列的陣列裡。

    **一律用精確名，沒有子字串退路。** 舊版的退路是
    `"電子" in nm and "報酬" not in nm` 取第一個命中——那條規則會咬到
    「其他電子類指數」（271.81）或別的鄰居，而正解是「電子工業類指數」（2,872.09）。
    2026-08-22 實測：`idx_hist` 存的是 24,519.06，跟這兩個都對不起來，
    也就是 `elec_rel` 一直在拿另一條序列跟大盤比——而頁面上完全看不出來。
    **寬鬆的退路在這裡不是保險，是安靜換掉量測對象的機制。** 改名的正確處理是報錯。

    `type=IND` 回 23KB；`type=ALL` 回 4.1MB（含 32,000 列個股行情），不要用。
    """
    d = day if isinstance(day, str) else day.strftime("%Y%m%d")
    j = http_get(RWD_MI_INDEX.format(d=d), ua=UA_BROWSER).json()
    if str(j.get("stat", "")).upper() != "OK":
        raise RuntimeError(f"mi_index {d}: stat={j.get('stat')!r}")
    out = {}
    for t in (j.get("tables") or []):
        fields = t.get("fields") or []
        if not fields or fields[0] not in ("指數", "報酬指數"):
            continue
        if fields[0] == "報酬指數":        # 報酬指數表整張跳過
            continue
        for row in (t.get("data") or []):
            nm = str(row[0]).strip()
            for key, want in IDX_NAMES.items():
                if nm == want and key not in out:
                    try: out[key] = _num(row[1])
                    except (ValueError, IndexError): pass
    missing = [IDX_NAMES[k] for k in IDX_NAMES if k not in out]
    if missing:
        raise RuntimeError(f"mi_index {d}: 找不到 {missing}（TWSE 改名了就要改 IDX_NAMES，"
                           f"不要加模糊比對）")
    ds = j.get("date") or d
    iso = f"{ds[:4]}-{ds[4:6]}-{ds[6:]}" if len(str(ds)) == 8 else str(ds)
    return iso, out["taiex"], out["elec"]


def tw_index_today():
    """今天（或最近一個有資料的交易日）。RWD 對非交易日回 stat != OK，往回試幾天。"""
    last = None
    for back in range(0, 8):
        day = TODAY - dt.timedelta(days=back)
        if day.weekday() >= 5: continue
        try:
            return tw_index_on(day)
        except Exception as e:
            last = e
    raise RuntimeError(f"mi_index: 近 8 天都沒抓到（{last}）")


def backfill_idx_hist(hist, need=21, max_back=45):
    """把 idx_hist 往回補到至少 need 筆。作法照抄 `backfill_margin_hist()`。

    **但多一件事：舊筆的 elec 是別條序列，必須整批丟掉。**
    `elec_rel` 是「電子相對大盤」的 20 期變化，把 24,519 尺度與 2,872 尺度的值
    混在同一個視窗裡，算出來的不是訊號是垃圾——而它會長得像一個正常的數字。
    所以第一次跑到這裡時，凡是 elec 明顯不在電子工業類指數量級的筆，整筆刪掉重抓。
    """
    LO, HI = 500.0, 12000.0            # 電子工業類指數的合理量級（2026 約 2,900）
    bad = [h for h in hist if not (LO <= float(h.get("elec", 0)) <= HI)]
    if bad:
        log(f"[idx_hist] 丟棄 {len(bad)} 筆舊尺度的 elec（例：{bad[-1]}）——"
            f"換來源後量級不同，混在同一個 20 期視窗裡算出來的是垃圾")
        hist[:] = [h for h in hist if LO <= float(h.get("elec", 0)) <= HI]
    if len(hist) >= need:
        return 0
    have = {h["d"] for h in hist}
    added = []
    for back in range(0, max_back + 1):
        if len(hist) + len(added) >= need + 4:
            break
        day = TODAY - dt.timedelta(days=back)
        if day.weekday() >= 5:
            continue
        if day.isoformat() in have:
            continue
        try:
            iso, taiex, elec = tw_index_on(day)
        except Exception:
            time.sleep(0.3); continue
        if iso not in have:
            added.append({"d": iso, "taiex": taiex, "elec": elec}); have.add(iso)
        time.sleep(0.3)
    if added:
        hist.extend(added)
        hist.sort(key=lambda h: h["d"])
    return len(added)


def tsmc_weight_calc(issued, prices):
    """台積電占上市普通股總市值 %（純函式，selftest 用）。回傳 (權重, 檔數)。
    issued＝t187ap03_L 的列；prices＝STOCK_DAY_ALL 的列。TDR（產業別 91）不在加權指數裡，排除。"""
    def num(x):                      # 當天沒成交的收盤價是空字串，_num 會丟例外
        try: return _num(x)
        except ValueError: return None
    px = {}
    for r in prices:
        v = num(r.get("ClosingPrice"))
        if v: px[r.get("Code")] = v
    cap = {}
    for r in issued:
        c, n = r.get("公司代號"), num(r.get("已發行普通股數或TDR原股發行股數"))
        if r.get("產業別") != "91" and c in px and n: cap[c] = n * px[c]
    if "2330" not in cap: raise RuntimeError("台積電市值算不出來")
    return cap["2330"] / sum(cap.values()) * 100, len(cap)

def tw_tsmc_weight():
    """證交所已發行股數 × 收盤價自算（v2.6.2，MAINTENANCE §6.36）。期交所官方頁有機器人驗證，不抓。"""
    base = "https://openapi.twse.com.tw/v1/"
    issued = http_get(base + "opendata/t187ap03_L", ua=UA_BROWSER).json()
    prices = http_get(base + "exchangeReport/STOCK_DAY_ALL", ua=UA_BROWSER).json()
    v, n = tsmc_weight_calc(issued, prices)
    if n < 900 or not (15 < v < 70): raise RuntimeError(f"台積電權重不合理：{v:.2f}%（{n} 檔）")
    d = next(r["Date"] for r in prices if r.get("Code") == "2330")      # 民國 yyyMMdd
    return v, n, dt.date(int(d[:-4]) + 1911, int(d[-4:-2]), int(d[-2:]))

def tw_customs_export_yoy():
    txt = http_get("https://opendata.customs.gov.tw/data/6053/csv.csv", ua=UA_BROWSER).text
    rows = []
    for line in txt.splitlines()[1:]:
        p = [x.strip().strip('"') for x in line.split(",")]
        if len(p) >= 3 and p[0].isdigit() and p[1].isdigit():
            try: rows.append((int(p[0]), int(p[1]), float(p[2])))
            except ValueError: pass
    if len(rows) < 14: raise RuntimeError("customs: too few rows")
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)   # 不信任 CSV 列序，自己排最新在前
    y, mth, v = rows[0]
    prior = [r for r in rows if r[0] == y - 1 and r[1] == mth]
    if not prior or prior[0][2] <= 0: raise RuntimeError("customs: no prior year row")
    return f"{y + 1911}-{mth:02d}", (v / prior[0][2] - 1) * 100


# 關務署擋 GitHub Actions 的 IP（2026-12-02 確認：同一支函式在 Mac 上成功、在 Actions 上失敗），
# 所以改由 Mac 端 scripts/fetch_feeds.py（v2.5.2 前叫 fetch_tw_export.py） 用上面這支同一個函式抓，寫進這個檔再推上來。
# 引擎讀它，不重抓——同一把尺。MAINTENANCE §6.29。
TW_EXPORT_FEED = ROOT / "feeds" / "tw_export.json"
TW_EXPORT_FEED_MAXAGE = 105  # 從資料月份的月底起算。開放資料集 6053 落後約兩個月（12-02 最新仍是 9 月），所以不能設 75

def tw_export_from_feed():
    """讀 Mac 端寫的 feeds/tw_export.json，回傳 (資料月份 YYYY-MM, 年增 %, 抓取時間字串)。

    過期或格式不對一律丟例外，讓呼叫端往下一層走——不讀一個舊值假裝它是新的。
    """
    j = json.loads(TW_EXPORT_FEED.read_text(encoding="utf-8"))
    month, yoy = str(j["month"]), float(j["yoy"])
    y, m = map(int, month.split("-"))
    month_end = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
    age = (TODAY - month_end).days
    if age > TW_EXPORT_FEED_MAXAGE:
        raise RuntimeError(f"feed 過期：{month}（月底起 {age} 天，上限 {TW_EXPORT_FEED_MAXAGE}）")
    return month, yoy, str(j.get("fetched_at") or "")

def us_imports_taiwan_yoy():
    """FRED IMP5830（美國自台灣進口，Census 海關基礎）最新月的年增率。

    **口徑與台灣總出口不同**（只看對美、且是美方記帳），只在 Mac 端資料過期而且直連也失敗時當備援。
    兩者在 AI 硬體循環裡同向，但幅度不同：2026-09 關務署 +68.2%、IMP5830 +89.2%。
    """
    obs = fred("IMP5830", days=500)
    d_last, v_last = obs[-1]
    prior = [v for d, v in obs if d.year == d_last.year - 1 and d.month == d_last.month]
    if not prior or prior[0] <= 0: raise RuntimeError("IMP5830：找不到去年同月")
    return d_last.strftime("%Y-%m"), (v_last / prior[0] - 1) * 100

# ---------------- 新聞（v1 驗證過） ----------------
NEWS_QUERIES = [
    '"AI bubble" when:4d',
    '(hyperscaler OR "data center") (capex OR debt OR financing OR bonds) when:4d',
    '(Nvidia OR OpenAI OR Anthropic) (deal OR funding OR investment OR IPO) when:4d',
    '(TSMC OR Samsung OR semiconductor) (stocks OR earnings OR selloff OR rally) when:4d',
    '("AI trade" OR "AI stocks") (Wall Street OR market OR investors) when:3d',
]
NEWS_W = {"bloomberg": 5, "reuters": 5, "financial times": 5, "the wall street journal": 5, "wsj": 5,
          "cnbc": 4, "barron's": 4, "the information": 4, "the economist": 4, "axios": 3,
          "fortune": 3, "marketwatch": 3, "nikkei asia": 3, "semafor": 3, "techcrunch": 2,
          "business insider": 2, "yahoo finance": 2, "investor's business daily": 2}
NEWS_BAN = {"globenewswire", "pr newswire", "business wire", "the motley fool", "simply wall st",
            "zacks investment research", "benzinga", "stocktwits", "openpr", "seeking alpha"}

def _parse_news_items(xmltxt):
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    out = []
    for it in ET.fromstring(xmltxt).iter("item"):
        try:
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            if link and not link.startswith("http"): continue   # 擋 javascript: 這類 scheme
            pd = parsedate_to_datetime(it.findtext("pubDate"))
            s = it.find("source")
            src = (s.text or "").strip() if s is not None else ""
            if not title or not link or pd is None: continue
            if title.endswith(" - " + src): title = title[: -(len(src) + 3)].strip()
            out.append({"title": title, "url": link, "src": src, "pd": pd})
        except Exception:
            continue
    return out

def fetch_news(max_items=12):
    from urllib.parse import quote
    items, seen = [], set()
    now = dt.datetime.now(dt.timezone.utc)
    for q in NEWS_QUERIES:
        try:
            raw = _parse_news_items(http_get("https://news.google.com/rss/search?q=" + quote(q) +
                                             "&hl=en-US&gl=US&ceid=US:en", ua=UA_BROWSER).text)
        except Exception as ex:
            log(f"  news query fail: {ex}"); continue
        for x in raw:
            if x["src"].lower() in NEWS_BAN: continue
            key = re.sub(r"\W+", "", x["title"].lower())[:70]
            if key in seen: continue
            age = max(0.0, (now - x["pd"]).total_seconds() / 86400)
            if age > 5: continue
            seen.add(key)
            x["score"] = NEWS_W.get(x["src"].lower(), 1) * 2 + max(0.0, 4 - age * 1.5)
            items.append(x)
    if len(items) < 5: raise RuntimeError(f"news: {len(items)} items")
    items.sort(key=lambda x: x["score"], reverse=True)
    per, picked = {}, []
    for x in items:
        if per.get(x["src"], 0) >= 3: continue
        per[x["src"]] = per.get(x["src"], 0) + 1
        picked.append(x)
        if len(picked) >= max_items: break
    picked.sort(key=lambda x: x["pd"], reverse=True)
    tz8 = dt.timezone(dt.timedelta(hours=8))
    return [{"d": x["pd"].astimezone(tz8).strftime("%m-%d"),
             "t": x["title"] + ("｜" + x["src"] if x["src"] else ""), "url": x["url"]} for x in picked]

# ---------------- EDGAR 季度引擎（v1）＋初步季度 nowcast（v2） ----------------
CIK = {"MSFT": "0000789019", "AMZN": "0001018724", "GOOGL": "0001652044",
       "META": "0001326801", "ORCL": "0001341439"}
FY_START = {"MSFT": (7, 1), "AMZN": (1, 1), "GOOGL": (1, 1), "META": (1, 1), "ORCL": (6, 1)}
CONCEPTS = {
    "capex": {"*": ["PaymentsToAcquirePropertyPlantAndEquipment"],
              "AMZN": ["PaymentsToAcquireProductiveAssets", "PaymentsToAcquirePropertyPlantAndEquipment"]},
    "ocf":   {"*": ["NetCashProvidedByUsedInOperatingActivities",
                    "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"]},
    "dep":   {"*": ["Depreciation", "DepreciationDepletionAndAmortization", "DepreciationAmortizationAndAccretionNet"],
              "AMZN": ["DepreciationDepletionAndAmortization", "Depreciation"]},
    "rev":   {"*": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"]},
    "debt":  {"*": ["LongTermDebtNoncurrent", "LongTermDebt"],
              "ORCL": ["LongTermNotesPayable", "LongTermDebtNoncurrent"]},
}

def edgar_rows(co, names, min_end="2023-06-01"):
    import time
    for name in names:
        try:
            time.sleep(0.2)
            j = http_get(f"https://data.sec.gov/api/xbrl/companyconcept/CIK{CIK[co]}/us-gaap/{name}.json",
                         ua=UA_SEC).json()
        except Exception as ex:
            log(f"    edgar {co}/{name}: {ex}"); continue
        rows, seen = [], set()
        for u in j.get("units", {}).get("USD", []):
            end = u.get("end")
            if not end or end < min_end or u.get("val") is None: continue
            k = (u.get("start"), end)
            if k in seen: continue
            seen.add(k)
            rows.append((u.get("start"), end, float(u["val"])))
        if rows: return name, rows
    return None, []

def to_quarters(rows, fy_start):
    D = dt.date.fromisoformat
    out = {}
    parsed = [(D(s) if s else None, D(e), v) for s, e, v in rows]
    for s, e, v in parsed:
        if s and 80 <= (e - s).days <= 100: out[e] = v
    chains = {}
    for s, e, v in parsed:
        if s and (s.month, s.day) == fy_start: chains.setdefault(s, []).append((e, v))
    for s, ch in chains.items():
        ch = sorted(set(ch))
        fe, fv = ch[0]
        if 80 <= (fe - s).days <= 100 and fe not in out: out[fe] = fv
        prev = None
        for e, v in ch:
            if prev and 80 <= (e - prev[0]).days <= 100 and e not in out: out[e] = v - prev[1]
            prev = (e, v)
    return dict(sorted(out.items()))

def bucket(d):
    q = {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 6: 2, 7: 3, 8: 3, 9: 3, 10: 4, 11: 4, 12: 4}[d.month]
    return f"{d.year}Q{q}"

def refresh_edgar(data):
    cos = list(CIK)
    Q = {}
    for co in cos:
        for m in ("capex", "ocf"):
            tag, rows = edgar_rows(co, CONCEPTS[m].get(co, CONCEPTS[m]["*"]))
            if not rows: raise RuntimeError(f"EDGAR {co} {m}: no data")
            Q.setdefault(co, {})[m] = to_quarters(rows, FY_START[co])
    BQ = {}
    for co in cos:
        for m in ("capex", "ocf"):
            for e, v in Q[co][m].items():
                BQ.setdefault(bucket(e), {}).setdefault(m, {})[co] = v
    labels = sorted(BQ)
    agg = []
    for lb in labels:
        row = BQ[lb]
        have = [c for c in cos if c in row.get("capex", {}) and c in row.get("ocf", {})]
        if len(have) == 5:
            cx = sum(row["capex"][c] for c in cos) / 1e9
            oc = sum(row["ocf"][c] for c in cos) / 1e9
            agg.append({"q": lb, "capex": round(cx, 1), "ocf": round(oc, 1),
                        "fcf": round(oc - cx, 1), "ratio": round(100 * cx / oc, 1)})
    agg = [a for a in agg if a["q"] >= "2023Q3"]
    if len(agg) < 8: raise RuntimeError(f"EDGAR agg: {len(agg)} quarters")
    # ---- 初步季度（≥3/5 到齊，缺者沿用其最近一季值）----
    prov = None
    nxt = [lb for lb in labels if lb > agg[-1]["q"]]
    if nxt:
        lb = nxt[0]; row = BQ[lb]
        have = [c for c in cos if c in row.get("capex", {}) and c in row.get("ocf", {})]
        if len(have) >= 3:
            cx = oc = 0.0
            missing = [c for c in cos if c not in have]
            for c in cos:
                if c in have:
                    cx += row["capex"][c]; oc += row["ocf"][c]
                else:
                    cx += Q[c]["capex"][sorted(Q[c]["capex"])[-1]]
                    oc += Q[c]["ocf"][sorted(Q[c]["ocf"])[-1]]
            prov = {"q": lb, "capex": round(cx / 1e9, 1), "ocf": round(oc / 1e9, 1),
                    "fcf": round((oc - cx) / 1e9, 1), "ratio": round(100 * cx / oc, 1),
                    "prov": True, "have": len(have), "missing": missing}
    ttm = []
    for i in range(3, len(agg)):
        w = agg[i - 3:i + 1]
        cx = sum(x["capex"] for x in w); oc = sum(x["ocf"] for x in w)
        ttm.append({"q": w[-1]["q"], "capex": round(cx, 1), "ocf": round(oc, 1),
                    "fcf": round(oc - cx, 1), "ratio": round(100 * cx / oc, 1)})
    ttm_prov = None
    if prov:
        w = agg[-3:] + [prov]
        cx = sum(x["capex"] for x in w); oc = sum(x["ocf"] for x in w)
        ttm_prov = {"q": prov["q"], "capex": round(cx, 1), "ocf": round(oc, 1),
                    "fcf": round(oc - cx, 1), "ratio": round(100 * cx / oc, 1), "prov": True}
    dna_g, rev_g = [], []
    for co in cos:
        try:
            _, dro = edgar_rows(co, CONCEPTS["dep"].get(co, CONCEPTS["dep"]["*"]))
            _, rro = edgar_rows(co, CONCEPTS["rev"].get(co, CONCEPTS["rev"]["*"]))
            if co == "GOOGL":
                _, extra = edgar_rows(co, ["Revenues"])
                seen = {(s, e) for s, e, _ in rro}
                rro += [r for r in extra if (r[0], r[1]) not in seen]
            dq, rq = to_quarters(dro, FY_START[co]), to_quarters(rro, FY_START[co])
            def yoy(qd):
                ends = sorted(qd); le = ends[-1]
                pri = [e for e in ends if abs((le - dt.timedelta(days=365) - e).days) <= 20]
                return (qd[le] / qd[pri[-1]] - 1) * 100 if pri and qd[pri[-1]] else None
            g1, g2 = yoy(dq), yoy(rq)
            if g1 is not None and g2 is not None:
                dna_g.append(g1); rev_g.append(g2)
        except Exception as ex:
            log(f"  dnagap {co}: skip ({ex})")
    debt_now = debt_prior = 0.0
    debt_co = []
    debt_series = {}
    for co in cos:
        _, dr = edgar_rows(co, CONCEPTS["debt"].get(co, CONCEPTS["debt"]["*"]), min_end="2023-09-01")
        pts = sorted({(dt.date.fromisoformat(e), v) for _, e, v in dr})
        if not pts: raise RuntimeError(f"EDGAR {co} debt: no data")
        le, lv = pts[-1]
        pri = [v for e, v in pts if (le - e).days >= 330]
        debt_series[co] = pts
        if not pri:
            # 找不到 ≥330 天前的基期時，原本拿「最新值」當基期，等於替這家公司
            # 編了一個 0% 年增再算進合計——同樣違反 §5.1。改成整家剔除：分子分母
            # 一起不算，合計年增變成「有基期的那幾家」的年增，寧可少一家也不要假數。
            log(f"[debt] {co} 找不到 ≥330 天前的基期，本次剔除（不用最新值假裝零成長）")
            continue
        debt_co.append(co)
        debt_now += lv
        debt_prior += pri[-1]
    grid = sorted({q["q"] for q in agg if q["q"] >= "2023Q4"} | ({prov["q"]} if prov else set()))
    qend = {}
    for lb in grid:
        y, qn = int(lb[:4]), int(lb[-1])
        qend[lb] = dt.date(y, [3, 6, 9, 12][qn - 1], [31, 30, 30, 31][qn - 1])
    debt_chart = []
    for lb in grid:
        tot, full = 0.0, True
        for co in cos:
            vals = [v for e, v in debt_series[co] if e <= qend[lb] + dt.timedelta(days=15)]
            if vals: tot += vals[-1]
            else: full = False
        if full: debt_chart.append((lb, round(tot / 1e9, 1)))
    return {"agg": agg, "prov": prov, "ttm": ttm, "ttm_prov": ttm_prov,
            "dna_gap": (sum(dna_g) / len(dna_g) - sum(rev_g) / len(rev_g)) if len(dna_g) >= 4 else None,
            "debt_now": debt_now / 1e9, "debt_prior": debt_prior / 1e9, "debt_chart": debt_chart,
            "debt_co": debt_co}

# ---------------- main ----------------
def main():
    data = json.loads(DATA.read_text())
    IND = {i["id"]: i for i in data["indicators"]}
    # v2.4.0 遷移（MAINTENANCE §6.28）：舊 data.json 沒有 adopt_pace，第一次執行時補空殼，之後由 f_adopt 填值。
    # 只在缺的時候插入（冪等），插在 rpo 後面，讓 L3 卡片順序與 brief §4.3 一致。
    # 放在引擎而不是直接改 data.json：data.json 每天被 Actions 改寫，帶著它的 patch 一定衝突。
    # 錨點只在這裡寫一次；之後的權威來源是 data.json，healthcheck 會拿它與 brief 對帳。
    if "adopt_pace" not in IND:
        seed = {"id": "adopt_pace", "dim": "L3", "name": "美國企業 AI 採用擴散速度（採用率半年變化）",
                "value": None, "disp": "—", "score": None, "zone": "pending",
                "anchors": [[-8, 0], [-5, 25], [-2.5, 50], [0, 80], [2, 100]],
                "dir": "擴散越快支撐越強（反證維度）", "asof": None, "fresh": "ok",
                "src": "Census BTOS（Business Trends and Outlook Survey）",
                "url": "https://www.census.gov/hfp/btos/data_downloads",
                "note": ("過去兩週有使用 AI 的美國企業比率，最新一期減 13 期前（約半年）。L3 唯一的需求端指標："
                         "capex 擴張而使用不擴散，是 2000 年型態的組合。錨點為專家判斷（新題目自 2025-12 起，未回測）。"),
                "qual": False, "sub": ""}
        lst = data["indicators"]
        pos = next((k + 1 for k, i in enumerate(lst) if i["id"] == "rpo"), len(lst))
        lst.insert(pos, seed); IND["adopt_pace"] = seed
    params = data.setdefault("params", {})
    # 不要再加回 tsmc_eps。台積電本益比走 TWSE 官方 BWIBBU 端點直接拿 PE（見 f_twpe），
    # 不是用股價 ÷ EPS 算的，所以那個參數沒有任何程式碼會讀——留著只會讓每季覆核的人
    # 白花一次力氣更新它，還誤以為自己在影響分數。
    params.setdefault("nvda_eps", 6.31)
    params.setdefault("ngdp_nominal", 4.9); params.setdefault("megaipo_done", False)
    sp = data["charts"].setdefault("spreads", {})
    tw = data["tw"]
    ok, fail = [], []

    def upd(iid, value, disp, score, asof=None, sub=None):
        i = IND[iid]
        i["value"], i["disp"] = value, disp
        i["score"] = round(score, 1) if score is not None else None
        i["zone"] = zone(i["score"])
        i["asof"] = asof or str(TODAY)
        i["fresh"] = "ok"
        if sub is not None: i["sub"] = sub

    def attempt(name, fn):
        try:
            fn(); ok.append(name)
        except Exception as ex:
            fail.append(name); log(f"[FAIL] {name}: {ex}")

    # ============ L1 市場與情緒 ============
    S = {}
    def f_px(key, y, s, rng):
        def go(): S[key] = px_rows(y, s, rng)
        return go
    attempt("px SOXX", f_px("soxx", "SOXX", "soxx.us", "4y"))
    attempt("px SPY", f_px("spy", "SPY", "spy.us", "2y"))
    attempt("px NVDA", f_px("nvda", "NVDA", "nvda.us", "2y"))
    attempt("px 2330", f_px("2330", "2330.TW", "2330.tw", "2y"))

    def f_gsy():
        g = gsy_stats(S["soxx"])
        if "ret24" not in g: raise RuntimeError("insufficient history")
        st = series_stats(S["soxx"])
        upd("gsy_runup", round(g["ret24"], 1), f"{g['ret24']:+.0f}%（24個月）",
            pw(g["ret24"], IND["gsy_runup"]["anchors"]), str(st["date"]),
            sub="文獻 53%／80% 為引用，非本標的校準——說明見卡片下方")
        # note 對自動指標本來只放結構性說明、由 data.json 的種子值帶著；這一項改由引擎寫，
        # 因為它是全站唯一對使用者宣稱機率的卡片，而 2026-08-17 的回測證明那個宣稱要限定條件。
        IND["gsy_runup"]["note"] = (
            "產業 24 個月漲幅的泡沫判準。**文獻的 53%／80% 是引用，不是本標的的校準**："
            "Greenwood-Shleifer-You（JFE 2019）算的是「至少 10 家公司的市值加權產業組合」，"
            "且要求 raw 與淨大盤兩個 24 月報酬同時 ≥門檻、再加 5 年 ≥50%，樣本 1928–2012；"
            "本指標只看 SOXX 這檔 ETF 自己的 raw 24 月漲幅，論文全文未討論套用到單一標的。"
            "我們自己在 SOXX 2003–2026 的回測：raw ≥100% 的 16 次穿越裡，其後 24 個月最大回撤 "
            "≥40% 的佔 37.5%（收攏成 5 個獨立事件則為 60%），相對無條件基準 14% 確實有鑑別力——"
            "但背後只有 2 個獨立的崩盤事件，是方向一致而非統計顯著。照論文三條件計算，"
            "SOXX 25 年來只成立過 2 次、150% 門檻 0 次。"
            "**而且這條序列本身不是一個固定的東西**：SOXX 於 2021-06-21 把標的指數由 "
            "PHLX Semiconductor Sector（^SOX）換成 ICE／NYSE Semiconductor（SEC 497 申報），"
            "^SOX 自己也於 2024-04-22 把權重上限由「前五大各 8%」改為「前三大 12%／10%／8%」。"
            "兩者的 24 月漲幅差距在 2003–2020 中位 0.7pp，2024 起 3pp，2025–26 達 9–10pp。"
            "**跨 2021 或跨 2024 的比較不是同一籃股票**——趨勢可看，但那不是同一把尺。")
        if "accel" in g:
            upd("gsy_accel", round(g["accel"], 1), f"{g['accel']:+.0f}pp",
                pw(g["accel"], IND["gsy_accel"]["anchors"]), str(st["date"]))
        if "volchg" in g:
            upd("volchg", round(g["volchg"], 1), f"{g['volchg']:+.1f}pp（年化 {g['vol1y']:.0f}%）",
                pw(g["volchg"], IND["volchg"]["anchors"]), str(st["date"]))
    if "soxx" in S: attempt("calc GSY", f_gsy)

    def f_mom():
        a, b = series_stats(S["soxx"]), series_stats(S["spy"])
        mom = a["chg3m"] - b["chg3m"]
        upd("soxmom", round(mom, 1), f"{mom:+.0f}pp", pw(mom, IND["soxmom"]["anchors"]), str(a["date"]))
    if "soxx" in S and "spy" in S: attempt("calc soxmom", f_mom)

    def f_nvda():
        st = series_stats(S["nvda"])
        pe = st["close"] / params["nvda_eps"]
        upd("nvdape", round(pe, 2), f"{pe:.1f}×", pw(pe, IND["nvdape"]["anchors"]), str(st["date"]),
            sub=f"距200日線 {((st['close'] / st['dma200']) - 1) * 100:+.1f}%")
    if "nvda" in S: attempt("calc nvdape", f_nvda)

    def f_cape():
        # CAPE＝標普 500 收盤 ÷ 席勒官方檔的分母（v2.6.1，AGENT_BRIEF §4.1、MAINTENANCE §6.35）。
        # 分母每月更新一次；當天抓不到官方檔就沿用上次存下來的，最多 CAPE_DENOM_MAXDAYS 天。
        # 從來沒抓成功過才退回價格推估（以最後一筆 multpl 實測值滾動，最多 CAPE_ROLL_MAXDAYS 天）。
        c, err = IND["cape"], None
        try:
            mon, den = shiller_latest()
            c["shiller"] = {"month": mon, "denom": round(den, 3), "fetched": str(TODAY)}
        except Exception as ex:
            err = str(ex)[:120]; log(f"[cape] 席勒官方檔抓取失敗（{err}）")
        sh = c.get("shiller")
        if sh:
            age = (TODAY - dt.date.fromisoformat(sh["month"] + "-01")).days
            if age > CAPE_DENOM_MAXDAYS: raise RuntimeError(f"席勒分母停在 {sh['month']}（{age} 天，上限 {CAPE_DENOM_MAXDAYS}）")
            from mkt_signals import drop_unfinished
            sd, px = drop_unfinished(px_rows("^GSPC", "^spx", "1y"), "^GSPC")[-1]
            v = px / sh["denom"]
            if not (5 < v < 80): raise RuntimeError(f"cape: implausible {v}")
            if not c.get("since"): c["since"] = str(TODAY)      # 換來源的第一天：軌跡圖的斷點
            c.pop("base", None)
            c["src"], c["url"] = "Robert Shiller 官方資料（shillerdata.com）", "https://shillerdata.com/"
            upd("cape", round(v, 2), f"{v:.1f}×", pw(v, c["anchors"]), str(sd),
                sub=(f"盈餘資料到 {sh['month']}，股價每日更新" if err is None else
                     f"沿用：官方檔這次抓不到，用 {sh['fetched']} 取得的 {sh['month']} 盈餘資料"))
            return
        base = c.get("base")
        if not base or "spy" not in S: raise RuntimeError(err)
        bd = dt.date.fromisoformat(str(base["date"])[:10])
        est, days, sd = cape_rollforward(base["value"], bd, S["spy"])
        if est is None or days > CAPE_ROLL_MAXDAYS:
            raise RuntimeError(f"{err}；推估不可用（基準 {bd}，{days} 天）")
        upd("cape", round(est, 2), f"{est:.1f}×", pw(est, c["anchors"]), str(sd),
            sub=f"推估：官方檔抓不到，以 {bd} 的 {base['value']:.1f}× 依 SPY 價格滾動（{days} 天，上限 {CAPE_ROLL_MAXDAYS}）")
        log(f"[cape] 改用價格推估 {est:.2f}（基準 {bd}，{days} 天）")
    def f_mag7():
        v = slickcharts_mag7(); upd("mag7", round(v, 2), f"{v:.1f}%", pw(v, IND["mag7"]["anchors"]))
    attempt("Shiller CAPE", f_cape); attempt("slickcharts Mag7", f_mag7)

    senti = {}
    def f_pc():
        senti["pc"] = cboe_putcall()
    def f_vixv():
        # VIX 是 senti 唯一一項從來沒被擋過的輸入，而它只有 FRED 一個來源——
        # 那條線斷掉，senti 就只剩 CBOE 與 CNN 兩項在撐。yfinance 的 ^VIX
        # 有 1990 起、36.6 年的完整序列，2026-08 實測落後 1 天，當第二層剛好。
        # **哪一層命中要記錄下來**：兩個來源的日期會差一天，asof 必須跟著實際來源走，
        # 否則就是拿 FRED 的日期標 yfinance 的值（§8.4 的 asof 通則）。
        # 刻意用 fred_direct 而不是 fred()：Mac 端 feed（v2.5.2）05:40 抓，比 06:30 的 yfinance 至少舊一天，
        # VIX 已經有更新鮮的第二層，不該先吃 feed。順序維持「FRED 直連 → yfinance」（MAINTENANCE §6.32）。
        try:
            obs = fred_direct("VIXCLS", 30)
            d, v = obs[-1]
            src = "FRED"
        except Exception as e_fred:
            rows = yf_chart("^VIX", "1y")
            d, v = rows[-1]
            src = "yfinance"
            log(f"[VIX] FRED 失敗（{str(e_fred)[:60]}），改用 yfinance ^VIX {d}")
        senti["vix"] = {"v": v, "date": str(d), "src": src}
        sp["vix"] = {"now": v, "asof": str(d)}
    def f_fg():
        d, v = cnn_fear_greed()
        senti["fg"] = {"v": v, "date": d}
    attempt("CBOE putcall", f_pc); attempt("FRED VIX", f_vixv)
    attempt("CNN FearGreed", f_fg)
    def f_senti():
        parts, notes = [], []
        if "pc" in senti and senti["pc"].get("equity"):
            parts.append(pw(-senti["pc"]["equity"], [[-1.0, 10], [-0.8, 33], [-0.62, 67], [-0.45, 100]]))
            notes.append(f"個股P/C {senti['pc']['equity']:.2f}")
        if "vix" in senti:
            parts.append(vix_score(senti["vix"]["v"]))
            notes.append(f"VIX {senti['vix']['v']:.1f}")
        if "fg" in senti:
            parts.append(float(senti["fg"]["v"]))   # F&G 本身就是 0–100 貪婪度，直讀不經錨點
            notes.append(f"F&G {senti['fg']['v']:.0f}")
        if not parts: raise RuntimeError("no sentiment inputs")
        # sub 必須反映「這一次真的合成了哪幾個輸入」。寫死三個來源，在其中一個
        # 抓不到的日子就是對使用者謊報計算方式——正是 MAINTENANCE §6.4 的失效模式，
        # 只是躲在 §6.4 指定給「會變動的敘述」的安全地帶（sub）裡面。
        srcs = [s for s, on in (("CBOE 個股 Put/Call（日）", bool(senti.get("pc", {}).get("equity"))),
                                ("VIX（日）", "vix" in senti),
                                ("CNN F&G（日）", "fg" in senti)) if on]
        sub = ("＋".join(srcs) + "等權合成") if len(srcs) > 1 else \
              (srcs[0] + "單一輸入（其餘情緒來源本次抓取失敗）")
        upd("senti", round(sum(parts) / len(parts), 1), "｜".join(notes), sum(parts) / len(parts), sub=sub)
        # dir/src/url/note 原本寫死來源名稱，等於 sub 誠實、
        # 同一張卡的其餘四欄卻繼續謊報。upd() 不碰這幾欄，所以在這裡一起帶。
        names = [s.split("（")[0] for s in srcs]
        IND["senti"]["dir"] = "合成規則（本次：" + "＋".join(names) + "）"
        IND["senti"]["src"] = " / ".join(names)
        # url 要跟著 src 的第一個來源走。
        SENTI_URL = {"CBOE 個股 Put/Call": "https://www.cboe.com/us/options/market_statistics/",
                     "VIX": "https://fred.stlouisfed.org/series/VIXCLS",
                     "CNN F&G": "https://www.cnn.com/markets/fear-and-greed"}
        IND["senti"]["url"] = SENTI_URL.get(names[0], SENTI_URL["VIX"])
        # note 只留不隨來源浮動的結構性說明（§6.4 的通則）。
        # AAII 多空差已於 v2.6.2 退出（從未在 Actions 抓成功，不影響分數，MAINTENANCE §6.36）。
        IND["senti"]["note"] = ("橋水問題③④的公開替代：以投機行為（CBOE 個股 Put/Call，取負）、"
                                "自滿度（VIX 非單調計分）、綜合情緒（CNN Fear & Greed，0–100 直讀）"
                                "三個角度衡量情緒，當次抓得到幾個"
                                "就等權平均幾個——實際參與的來源見上方 sub。")
    attempt("calc senti", f_senti)

    # ============ L2 資金與信用 ============
    def f_hy():
        obs = fred("BAMLH0A0HYM2")
        d, v = obs[-1]; b = fred_back(obs, 91)
        # 基期拿不到就 fail（沿用舊值），不要用 0bp 假變化算分——hyoas 的分數
        # 完全由 3 個月變化決定，「缺資料→預設值」正是 §5.1 要擋的編造。
        if b is None: raise RuntimeError("hyoas: no 91d base")
        d3 = (v - b) * 100
        upd("hyoas", v, f"{v:.2f}%（3個月 {d3:+.0f}bp）", pw(d3, IND["hyoas"]["anchors"]), str(d))
        sp["hy"] = {"now": v, "m3": b, "y1": fred_back(obs, 365), "asof": str(d)}
    def f_ccc():
        d, v, b = fred_latest_and_back("BAMLH0A3HYC", 91)
        if b is None: raise RuntimeError("ccc: no 91d base")   # 同 f_hy：缺基期就沿用舊值
        d3 = (v - b) * 100
        s = (pw(v, IND["ccc"]["anchors"]) + pw(d3, [[-50, 0], [0, 33], [100, 67], [250, 100]])) / 2
        upd("ccc", v, f"{v:.2f}%（3個月 {d3:+.0f}bp）", s, str(d),
            sub="最弱信用層日頻壓力計；2022 熊市高點約 12%")
        sp["ccc"] = {"now": v, "m3": b, "asof": str(d)}
    def f_orclbond():
        v = orcl_bond_yield()
        upd("orclbond", v, f"{v:.2f}%", pw(v, IND["orclbond"]["anchors"]))
        sp["orclbond"] = {"now": v, "asof": str(TODAY)}
    def f_ig():
        obs = fred("BAMLC0A0CM")
        d, v = obs[-1]
        sp["ig"] = {"now": v, "m3": fred_back(obs, 91), "asof": str(d)}
    def f_fedfunds():
        obs = fred("FEDFUNDS")
        d, v = obs[-1]
        sp["fedfunds"] = {"now": v, "y1": fred_back(obs, 365), "asof": str(d)}
    def f_usinfo():
        obs = fred("USINFO")
        d, v = obs[-1]
        sp["usinfo"] = {"now": v, "y1": fred_back(obs, 365), "asof": str(d)}
    attempt("FRED HY", f_hy); attempt("FRED CCC", f_ccc)
    attempt("ORCL bond", f_orclbond); attempt("FRED IG", f_ig)
    attempt("FRED FEDFUNDS 磚塊", f_fedfunds); attempt("FRED USINFO 磚塊", f_usinfo)

    # ============ L3 基本面兌現 ============
    def f_rpo():
        yoy, tot, det, asof = rpo_backlog()
        upd("rpo", round(yoy, 1), f"+{yoy:.0f}%（合計 ${tot:.0f}B）",
            pw(-yoy, [[-60, 0], [-35, 25], [-15, 55], [0, 80], [15, 100]]),
            asof=asof, sub=det)
    attempt("EDGAR RPO", f_rpo)

    # 需求端兌現：使用有沒有跟上投資（v2.4.0，MAINTENANCE §6.28）。
    # 取負號慣例：擴散越快＝支撐越強＝分數越低；錨點存在 data.json，healthcheck 會與 brief 對帳。
    def f_adopt():
        chg, cur, prev, cyc, ref_end = btos_ai_pace()
        chg = round(chg, 1)
        upd("adopt_pace", chg, f"{chg:+.1f}pp（採用率 {cur:.1f}%）",
            pw(-chg, IND["adopt_pace"]["anchors"]), asof=ref_end,
            sub=f"BTOS {cyc} 期 {cur:.1f}%，13 期前 {prev:.1f}%")
    attempt("Census BTOS", f_adopt)

    def f_edgar():
        E = refresh_edgar(data)
        data["charts"]["aggQ"] = E["agg"] + ([E["prov"]] if E["prov"] else [])
        data["charts"]["ttm"] = E["ttm"] + ([E["ttm_prov"]] if E["ttm_prov"] else [])
        if E["debt_chart"]:
            data["charts"]["debt"]["labels"] = [x[0] for x in E["debt_chart"]]
            data["charts"]["debt"]["values"] = [x[1] for x in E["debt_chart"]]
        t = E["ttm"][-1]
        sub = f"官方最新單季 {E['agg'][-1]['ratio']:.1f}%"
        if E["prov"]:
            sub = (f"{E['prov']['q']} 初步：單季 {E['prov']['ratio']:.1f}%、TTM {E['ttm_prov']['ratio']:.1f}%"
                   f"（{E['prov']['have']}/5 家已申報，缺 {'/'.join(E['prov']['missing'])} 沿用上季）")
        upd("capexocf", t["ratio"], f"{t['ratio']:.1f}%", pw(t["ratio"], IND["capexocf"]["anchors"]), t["q"], sub=sub)
        # 基期 TTM FCF ≤ 0 時 YoY 方向反轉（-10B→+5B 的「改善」會算成 -150% 的滿熱分），
        # 這種期沿用舊值不計分。FCF 正從 244B 壓向 137B，這個劇本不是幻想情境。
        if len(E["ttm"]) >= 5 and E["ttm"][-5]["fcf"] and E["ttm"][-5]["fcf"] > 0:
            g = (t["fcf"] / E["ttm"][-5]["fcf"] - 1) * 100
            upd("fcf", round(g, 1), f"{g:+.1f}%", pw(g, IND["fcf"]["anchors"]), t["q"],
                sub=f"TTM FCF ${t['fcf']}B" + (f"｜初步 ${E['ttm_prov']['fcf']}B" if E["ttm_prov"] else ""))
        if E["dna_gap"] is not None:
            upd("dnagap", round(E["dna_gap"], 1), f"{E['dna_gap']:+.1f}pp",
                pw(E["dna_gap"], IND["dnagap"]["anchors"]), t["q"])
        n_co = len(E.get("debt_co") or [])
        if not E["debt_prior"]:
            # 五家全部缺基期時原本靜默不更新：指標停在舊值、attempt 仍記成功、
            # lastAutoRun.fail 看不到，只有 fresh 過 130 天才會轉 stale。改成 raise，
            # 讓它出現在 fail 清單裡——抓不到就要響，這是 §5.1 的另一半。
            raise RuntimeError("debt: 五家都找不到 ≥330 天前的基期")
        if True:
            g = (E["debt_now"] / E["debt_prior"] - 1) * 100
            upd("debt", round(g, 1), f"{g:+.1f}%", pw(g, IND["debt"]["anchors"]), t["q"],
                sub=(f"合計 ${E['debt_now']:.0f}B" if n_co >= 5 else
                     f"{n_co}/5 家合計 ${E['debt_now']:.0f}B（缺基期的公司本次剔除）"))
    attempt("EDGAR quarterly", f_edgar)

    # ============ 台灣供應鏈 v2 ============
    TWI = {i["id"]: i for i in tw["items"]}
    # 台股卡片的 src 原本只有 data.json 的種子值、tupd 從不覆寫，於是 v1 的來源一路留到
    # 現在（tsmc_pe 早就改抓 TWSE 官方了，卡片還寫 Google Finance，同卡 note 自己在打臉）。
    # 改成由引擎每次一起寫，來源就不可能再跟實際抓取路徑脫節。
    TW_SRC = {
        "tw_rev":      ("TWSE 公開資訊觀測站月營收", "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"),
        "tw_export":   ("財政部關務署 海關出口統計", "https://opendata.customs.gov.tw/"),
        "tsmc_pe":     ("TWSE 官方本益比（BWIBBU）", "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"),
        "odm_pe":      ("TWSE 官方本益比（BWIBBU）", "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"),
        "tsmc_200dma": ("2330.TW 價格序列（yfinance→Yahoo→Stooq 三層備援）", "https://finance.yahoo.com/quote/2330.TW/"),
        "tsmc_52w":    ("2330.TW 價格序列（yfinance→Yahoo→Stooq 三層備援）", "https://finance.yahoo.com/quote/2330.TW/"),
        "twii_pos":    ("2330.TW 價格序列（yfinance→Yahoo→Stooq 三層備援）", "https://finance.yahoo.com/quote/2330.TW/"),
        "elec_rel":    ("TWSE 官方指數 MI_INDEX", "https://openapi.twse.com.tw/v1/exchangeReport/MI_INDEX"),
        "tw_margin":   ("TWSE 信用交易統計 MI_MARGN", "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN"),
        "tw_daytrade": ("TWSE 當日沖銷交易統計 TWTB4U", "https://www.twse.com.tw/rwd/zh/dayTrading/TWTB4U"),
        "margin_mktcap":  ("TWSE 臺股儀表板 MI_MARGN_TREND", "https://www.twse.com.tw/dashboard/zh/credit/margin.html"),
        "short_ratio":    ("TWSE 臺股儀表板 MI_MARGN_TREND", "https://www.twse.com.tw/dashboard/zh/credit/margin.html"),
        "margin_keeprate":("TWSE 整體信用交易 BFIJ3U", "https://www.twse.com.tw/dashboard/zh/credit/margin.html"),
        "credit_turnover":("TWSE 集中市場歷史概況 MI_MARGN_HISTORY", "https://www.twse.com.tw/dashboard/zh/credit/margin.html"),
        "tsmc_weight": ("TWSE 已發行股數 × 收盤價自算", "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"),
    }
    # 無條件套用，不放在 tupd 裡：某一項這次抓取失敗、沒經過 tupd，來源欄仍要正確。
    for _iid, (_s, _u) in TW_SRC.items():
        if _iid in TWI:
            TWI[_iid]["src"], TWI[_iid]["url"] = _s, _u

    def tupd(iid, value, disp, score, asof=None, sub=None):
        t = TWI[iid]
        t["value"], t["disp"] = value, disp
        t["score"] = round(score, 1) if score is not None else None
        t["asof"] = asof or str(TODAY)
        # sub 由引擎依當次實際情形生成（目前用到的是三層備援的價格項與 margin_keeprate）。
        # 沒東西可寫就把鍵拿掉，不要留一個空字串讓前端畫出空白列。
        if sub: t["sub"] = sub
        else: t.pop("sub", None)

    def f_twrev():
        comp, table, month = tw_monthly_rev()
        tw["revTable"] = table; tw["revMonth"] = month
        tupd("tw_rev", comp, f"加權年增 {comp:+.1f}%",
             pw(-comp, [[-90, 5], [-45, 20], [-12, 45], [0, 65], [15, 90]]), month or str(TODAY))
    attempt("TW 月營收", f_twrev)

    def f_twpe():
        pes, d = tw_bwibbu()
        tw["officialPE"] = pes
        pe = pes["2330"]["pe"]
        tupd("tsmc_pe", pe, f"{pe:.1f}×（官方）", pw(pe, [[15, 0], [22, 33], [28, 67], [35, 100]]), d)
        odm = [pes[c]["pe"] for c in ["2317", "2382", "3231", "6669"] if c in pes and pes[c]["pe"]]
        if odm:
            avg = sum(odm) / len(odm)
            tupd("odm_pe", round(avg, 1), f"平均 {avg:.1f}×（官方）",
                 pw(avg, [[10, 0], [15, 33], [20, 67], [28, 100]]), d)
    attempt("TW 官方PE", f_twpe)

    tw_px_done = set()

    def f_tw2330():
        st = series_stats(S["2330"])
        dev = (st["close"] / st["dma200"] - 1) * 100
        hit = PX_HIT.get("2330.TW")
        psub = f"本次價格來源：{hit}" if hit else None
        tupd("tsmc_200dma", round(dev, 1), f"{dev:+.1f}%",
             pw(dev, [[0, 0], [15, 33], [30, 67], [50, 100]]), str(st["date"]), sub=psub)
        tw_px_done.add("tsmc_200dma")
        if "chg52w" in st:
            tupd("tsmc_52w", round(st["chg52w"], 1), f"{st['chg52w']:+.1f}%",
                 pw(st["chg52w"], [[20, 0], [50, 33], [90, 67], [150, 100]]), str(st["date"]), sub=psub)
            tw_px_done.add("tsmc_52w")
        if "pos52w" in st:
            tupd("twii_pos", round(st["pos52w"], 1), f"{st['pos52w']:.1f}%",
                 pw(st["pos52w"], [[50, 0], [75, 33], [90, 67], [100, 100]]), str(st["date"]), sub=psub)
            tw_px_done.add("twii_pos")
    if "2330" in S: attempt("calc TW 2330", f_tw2330)
    # 這次沒更新到的那幾張卡，不可以留著上一輪的「本次價格來源」——三層全掛那天
    # f_tw2330 根本不會執行（S 裡沒有 "2330"），tupd 不被呼叫，舊 sub 就會在
    # 今天的卡片上說謊。序列偏短讓 chg52w／pos52w 守衛沒過時也是同一回事。
    for _iid in ("tsmc_200dma", "tsmc_52w", "twii_pos"):
        if _iid in TWI and _iid not in tw_px_done:
            TWI[_iid].pop("sub", None)

    def f_twidx():
        d, taiex, elec = tw_index_today()
        hist = tw.setdefault("idx_hist", [])
        if not hist or hist[-1]["d"] != d:
            hist.append({"d": d, "taiex": taiex, "elec": elec})
        # v2.2.7 起可以回補（RWD 的 MI_INDEX 吃 date=）。補滿之後每次執行直接跳過。
        n = backfill_idx_hist(hist)
        if n: log(f"[idx_hist] 回補 {n} 筆，共 {len(hist)} 筆")
        tw["idx_hist"] = hist[-90:]
        hist = tw["idx_hist"]
        if len(hist) >= 21:
            rel = (hist[-1]["elec"] / hist[-21]["elec"] - 1) * 100 - (hist[-1]["taiex"] / hist[-21]["taiex"] - 1) * 100
            tupd("elec_rel", round(rel, 1), f"{rel:+.1f}pp（20日）",
                 pw(rel, [[-3, 15], [0, 35], [4, 67], [10, 100]]), d)
        else:
            tupd("elec_rel", None, f"序列累積中（{len(hist)}/21 交易日）", None, d)
    attempt("TW 電子指數", f_twidx)

    def f_twmargin():
        d, bal = tw_margin_balance()
        dd = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        hist = tw.setdefault("margin_hist", [])
        if not hist or hist[-1]["d"] != dd:
            hist.append({"d": dd, "bal": bal})
        n = backfill_margin_hist(hist)
        if n: log(f"[margin] 回補 {n} 筆歷史，序列長度 {len(hist)}")
        tw["margin_hist"] = hist[-90:]
        hist = tw["margin_hist"]
        span = None
        if len(hist) >= 21:
            span = (dt.date.fromisoformat(hist[-1]["d"]) - dt.date.fromisoformat(hist[-21]["d"])).days
        # 只看筆數不夠：回補時任何一天抓失敗就被永久跳過（只補不覆蓋），之後 hist[-21]
        # 會落在超過 20 個交易日前，20 日變動被高估而沒有任何機器會發現。20 個交易日
        # 正常是 26–32 個日曆日，放寬到 26–40 天，超出就當序列有洞、不計分。
        if span is not None and 26 <= span <= 40:
            g = (hist[-1]["bal"] / hist[-21]["bal"] - 1) * 100
            tupd("tw_margin", bal, f"{bal:.0f} 十億元（20日 {g:+.1f}%）",
                 pw(g, [[-4, 10], [0, 35], [5, 67], [12, 100]]), dd)
        elif span is not None:
            tupd("tw_margin", bal, f"{bal:.0f} 十億元（序列有洞：末 21 筆跨 {span} 天）", None, dd)
        else:
            tupd("tw_margin", bal, f"{bal:.0f} 十億元（序列累積中 {len(hist)}/21）", None, dd)
    attempt("TW 融資餘額", f_twmargin)

    def f_twdaytrade():
        d, r = tw_day_trade_ratio()
        dd = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        # 錨點是專家判斷（校準日 2026-08-17）：台灣當沖占比 2020 年前多在 20% 上下，
        # 2021 年高峰逼近 45%，近年在 35–45% 徘徊。**它有結構性上升趨勢**，固定門檻
        # 會隨年份漂移，這一組要定期回頭校準（見 brief §4.6 的註記）。
        tupd("tw_daytrade", r, f"{r:.1f}%（買進金額占比）",
             pw(r, [[20, 0], [30, 30], [40, 60], [48, 85], [55, 100]]), dd)
    attempt("TW 當沖比重", f_twdaytrade)

    # ---- v2.3.0（2026-09-24）證交所臺股儀表板端點帶進來的四項 ----
    # 這四項全部落在台灣區塊，**不進三層、不影響 composite，也不動質化佔比（brief §4.5）**。
    def f_twmarginlevel():
        """融資餘額占市值比重（日頻）＋券資比（日頻）。

        錨點刻意**不用** 2000 年以來的全區間：融資占市值從 2000 年的 2.31% 單向衰減到
        2025 年的 0.36%，那是法人化／ETF 化／借券取代融券的結構性變化，不是泡沫程度
        降了六倍。拿全區間當尺，今天會永遠打個位數、指標從此不會動——一根看起來活著的
        死指標比沒有更糟。所以用 2018 年以來的實際區間（0.36–0.54）訂錨，
        2000 年那個數字只寫進 note 當對照。與 tw_daytrade 同一類：**錨點會漂，要定期回頭校準**。
        """
        rows = tw_margin_trend()
        r = rows[-1]
        # bal 十億元 → 億元 = bal*10；mktval 億元。實測 0.385% vs 官方月值 0.38%，對得上。
        ratio = r["bal"] * 1000 / r["mktval"]
        tupd("margin_mktcap", round(ratio, 3), f"{ratio:.2f}%（對照 2000 年 2.31%）",
             pw(ratio, [[0.30, 0], [0.42, 33], [0.55, 67], [0.80, 100]]), r["d"])
        if r["mshr"]:
            sr = r["sshr"] / r["mshr"] * 100
            # 取負：沒人放空＝一面倒看多＝熱。**這根的錨點信心最低**——BFIJ3U 與 TREND
            # 都只給得出 60 個交易日，沒有長序列可校準，目前這組是依台股券資比長期
            # 落在 1–8% 的認知訂的，屬待校準（brief §4.6 有標）。
            tupd("short_ratio", round(sr, 2), f"{sr:.2f}%（融券張數／融資張數）",
                 pw(-sr, [[-8, 0], [-5, 30], [-3, 60], [-1.8, 85], [-1.0, 100]]), r["d"])
    attempt("TW 融資占市值", f_twmarginlevel)

    def f_twkeeprate():
        """整體融資維持率（取負）＋追繳／處分戶數。

        錨點**不是統計分位數而是制度常數**：130% 是法定追繳線、166% 是市場慣用警戒水準。
        這是刻意的——BFIJ3U 只保留約一個月，沒有分位數可算，而制度線不會隨年份漂移，
        比一個用 12 天樣本估出來的分位數誠實得多。
        維持率越低＝融資部位越脆弱＝越接近強制去槓桿，所以取負後餵錨點。
        """
        d, keep, call_n, exe_n, below_n = tw_credit_risk()
        hist = tw.setdefault("keeprate_hist", [])
        if not hist or hist[-1]["d"] != d:
            hist.append({"d": d, "k": keep, "call": call_n, "exe": exe_n})
        tw["keeprate_hist"] = hist[-250:]
        tupd("margin_keeprate", round(keep, 2), f"{keep:.1f}%（追繳 {call_n} 戶・處分 {exe_n} 戶）",
             pw(-keep, [[-210, 0], [-190, 25], [-166, 60], [-150, 85], [-140, 100]]), d,
             sub=f"低於維持率 {below_n} 戶；130% 為追繳線")
    attempt("TW 融資維持率", f_twkeeprate)

    def f_twcreditturnover():
        """信用交易占成交總值比重——官方月頻值，不自己推導（理由見 tw_credit_turnover()）。"""
        asof, cr, mr, rows = tw_credit_turnover()
        tw["creditHistory"] = [{"y": r.get("label"), "m": r.get("marginRatio"),
                                "c": r.get("creditRatio")} for r in rows]
        tupd("credit_turnover", round(cr, 2), f"{cr:.2f}%（對照 2000 年 40.98%）",
             pw(cr, [[5.0, 0], [7.0, 33], [9.0, 67], [12.0, 100]]), asof)
    attempt("TW 信用交易占比", f_twcreditturnover)

    def f_twweight():
        v, n, d = tw_tsmc_weight()
        tupd("tsmc_weight", round(v, 2), f"{v:.2f}%", pw(v, [[30, 20], [38, 50], [45, 80], [52, 100]]), str(d),
             sub=f"上市普通股 {n:,} 檔合計")
        # note 原本是每月人工寫的數字敘述，改自動後會過期（§6.4），改由引擎寫結構性說明。
        TWI["tsmc_weight"]["note"] = (
            "集中度風險儀：台積電占上市普通股總市值的比重，越高代表大盤越依賴單一公司。"
            "2026-12 起改為每日自算；與期交所 2026 年 9～11 月的月底公布值相比，低 0.12～0.17 個百分點。")
    attempt("TW 台積電市值占比", f_twweight)

    def f_twexport():
        # 三層來源（v2.4.1，MAINTENANCE §6.29）：
        # ① Mac 端抓的關務署值（主）② Actions 直連關務署（IP 被擋，幾乎都失敗，留著以防解封）
        # ③ FRED IMP5830 美國自台灣進口（備援，**口徑不同**，sub 會標明，healthcheck 會 WARN）
        why = []
        try:
            month, yoy, fetched = tw_export_from_feed()
            src = ("財政部關務署 海關出口統計（Mac 端抓取）", "https://opendata.customs.gov.tw/")
            sub = f"Mac 端抓取 {fetched[:10]}" if fetched else None
        except Exception as e1:
            why.append(f"feed：{e1}")
            try:
                month, yoy = tw_customs_export_yoy()
                src, sub = ("財政部關務署 海關出口統計", "https://opendata.customs.gov.tw/"), None
            except Exception as e2:
                why.append(f"直連：{e2}")
                month, yoy = us_imports_taiwan_yoy()
                src = ("備援：FRED IMP5830 美國自台灣進口（Census）", "https://fred.stlouisfed.org/series/IMP5830")
                sub = "備援口徑：美國自台灣進口年增，不是台灣總出口（Mac 端資料過期且直連失敗）"
                log(f"[tw_export] 改用 FRED 備援（{'；'.join(why)}）")
        tupd("tw_export", round(yoy, 1), f"{yoy:+.1f}%（{month}）",
             pw(-yoy, [[-50, 10], [-20, 30], [0, 60], [10, 85]]), month, sub=sub)
        TWI["tw_export"]["src"], TWI["tw_export"]["url"] = src
    attempt("TW 海關出口", f_twexport)

    subs_def = {"動能": ["tsmc_200dma", "tsmc_52w", "elec_rel", "twii_pos"],
                "估值": ["tsmc_pe", "odm_pe"],
                "籌碼": ["tw_margin", "tw_daytrade", "short_ratio"],
                "槓桿": ["margin_mktcap", "margin_keeprate", "credit_turnover"],
                "基本面": ["tw_rev", "tw_export"]}
    subs = {}
    for k, ids in subs_def.items():
        ss = [TWI[i]["score"] for i in ids if i in TWI and TWI[i].get("score") is not None]
        subs[k] = round(sum(ss) / len(ss), 1) if ss else None
    tw["subs"] = subs
    # v2.3.0（2026-09-24）由四組改五組。籌碼量的是**行為**（融資變動、當沖、券資比），
    # 槓桿量的是**水位**（融資占市值、維持率、信用交易占比）——兩者本週就在講相反的故事，
    # 混在同一組會互相抵消。動能與估值各讓 5pp、籌碼讓 5pp 給新的槓桿組；
    # 基本面維持 0.2（它是反證錨，不動）。
    wmap = {"動能": 0.25, "估值": 0.25, "籌碼": 0.15, "槓桿": 0.15, "基本面": 0.2}
    # 寫進 data.json，讓前端讀同一份而不是自己抄一份（原本 index.html 的
    # 「動能30%・估值30%…」是寫死的第二份拷貝，改 wmap 不會動到它）。
    tw["subWeights"] = dict(wmap)
    valid = {k: v for k, v in subs.items() if v is not None}
    wsum = sum(wmap[k] for k in valid)
    if wsum: tw["heat"] = round(sum(v * wmap[k] for k, v in valid.items()) / wsum, 1)

    # ============ 引爆觸發器 ============
    trig_vals = {}
    def f_cpi():
        obs = fred("CPIAUCSL", days=800)
        base = [v for d, v in obs if d <= obs[-1][0] - dt.timedelta(days=360)]
        trig_vals["cpi"] = ((obs[-1][1] / base[-1] - 1) * 100, obs[-1][0])
    def f_ff():
        d, v, _ = fred_latest_and_back("FEDFUNDS", 0)
        trig_vals["ff"] = (v, d)
    def f_y10():
        trig_vals["y10"] = fred_latest_and_back("DGS10", 91)
    def f_sahm():
        # Sahm Rule：三個月失業率移動平均，較前 12 個月的三月均最低值上升 ≥0.50pp。
        # FRED 直接發布這個序列（月頻），**不要自己從 UNRATE 重算**——
        # 重算一次就多一份會漂的定義，而 FRED 那份就是規則作者的定義。
        d, v, _ = fred_latest_and_back("SAHMREALTIME", 0, days=1200)
        trig_vals["sahm"] = (v, d)
    attempt("FRED CPI", f_cpi); attempt("FRED FEDFUNDS", f_ff); attempt("FRED DGS10", f_y10)
    attempt("FRED Sahm", f_sahm)

    TRIG_NOTE = {
        "hy80": "信用市場確認轉向（GS／歷史典型）",
        "ccc12": "最弱信用層壓力達 2022 熊市級",
        # 這句自 v2.2.10 改寫：舊版寫「GSY：歷史崩盤機率 80% 區」，
        # 而 §4.1 明文禁止把論文的 53%／80% 當成本標的的校準對外講——
        # SOXX 2001 才成立，在論文定義下從未觸發過。卡片不可以替系統宣稱一個機率。
        "gsy150": "產業 24 個月漲幅的極端值；論文機率是引用、非本標的校準（§4.1）",
        "cpi4": "Hartnett：通膨迫使實質緊縮＝刺破機制",
        "policy_gap": "UBS：貨幣條件由順風轉逆風",
        "y10_5": "長久期 AI 資產的折現硬約束",
        "megaipo": "Hartnett：大頂前的最後供給事件（每週人工覆核）",
        "sahm05": "唯一量實體經濟的一項：三月失業率均較前 12 個月低點升 ≥0.50pp",
    }
    # 觸發器名稱過去是 data.json 的種子值、引擎從不覆寫——跟 v2.2.10 之前的 note 同一種失效。
    # v2.3.2 把 megaipo 的口徑由「OpenAI／SpaceX」改為「OpenAI／Anthropic」（SpaceX 2026-06-12
    # 已掛牌、非 AI 標的，覆核一向不計入；brief §3.5），名稱因此交給引擎寫，下一次執行即生效。
    # 只列改過的那一項；其餘仍沿用種子值。
    TRIG_NAME = {
        "megaipo": "OpenAI／Anthropic 巨型 IPO 完成",
    }

    def set_trig(tid, state, val, asof=None, prog=None):
        """asof 要填「這個判斷所依據的資料」的日期，不是今天。

        來源抓失敗時 sp／IND 裡留的是上一輪的舊值，判斷照樣算得出來；這時若把
        asof 蓋成今天，前端就會顯示成今天剛驗證過——對使用者謊報新鮮度，正是
        §5.1「絕不編造數字」要擋的事。只有真的沒有來源日期可用（megaipo 這種
        人工旗標）才退回 TODAY。

        prog＝距門檻進度 0–100%（現值 ÷ 門檻，夾在 0–100），把布林警報變成連續
        預警：ccc 在 85% 和在 20% 是完全不同的訊息，state 都是 0。megaipo 是
        人工旗標沒有連續量，prog 恆為 None。觸發器本身仍不進綜合溫度（§3.5）。

        `note` 自 v2.2.10 起也由這裡無條件覆寫（來源是上面的 `TRIG_NOTE`）。
        在此之前它是 `data.json` 的種子值、引擎從不覆寫，於是 v2.2.1 把
        `indicators[].note` 改由引擎寫時漏了觸發器這一份，`gsy150` 的卡片
        就這樣繼續對使用者宣稱「歷史崩盤機率 80% 區」——而 §4.1 自 v2.2.1（2026-08-17）就已
        禁止這句話。比照 §6.4／`tsmc_pe` 掛 Google Finance 的同型失效處理：
        會過期的敘述一律交給引擎，不要留在種子值裡。
        """
        for t in data["triggers"]:
            if t["id"] == tid:
                t["state"] = 1 if state else 0
                t["value"] = val
                t["asof"] = str(asof or TODAY)
                t["prog"] = None if prog is None else max(0, min(100, round(prog)))
                if tid in TRIG_NOTE: t["note"] = TRIG_NOTE[tid]
                if tid in TRIG_NAME: t["name"] = TRIG_NAME[tid]
    hy = sp.get("hy", {})
    if hy.get("now") is not None and hy.get("m3") is not None:
        d3 = (hy["now"] - hy["m3"]) * 100
        set_trig("hy80", d3 >= 80, f"{d3:+.0f}bp/3M", hy.get("asof"), prog=d3 / 80 * 100)
    if sp.get("ccc", {}).get("now") is not None:
        set_trig("ccc12", sp["ccc"]["now"] >= 12, f"{sp['ccc']['now']:.2f}%",
                 sp["ccc"].get("asof"), prog=sp["ccc"]["now"] / 12 * 100)
    if "cpi" in trig_vals:
        v, d = trig_vals["cpi"]
        set_trig("cpi4", v >= 4, f"{v:.1f}%", d, prog=v / 4 * 100)
    if "ff" in trig_vals:
        v, d = trig_vals["ff"]
        set_trig("policy_gap", v >= params["ngdp_nominal"],
                 f"FF {v:.2f}% vs 名目GDP≈{params['ngdp_nominal']}%", d,
                 prog=(v / params["ngdp_nominal"] * 100) if params.get("ngdp_nominal") else None)
    if "sahm" in trig_vals:
        v, d = trig_vals["sahm"]
        # 唯一量得到實體經濟的觸發器。其餘七項幾乎全是市場與信用，
        # 而泡沫要破通常需要實體端先出事——這一項補的是那個盲區。
        set_trig("sahm05", v >= 0.50, f"{v:+.2f}pp", d,
                 prog=max(0.0, v) / 0.50 * 100)
    if "y10" in trig_vals:
        d, v, b = trig_vals["y10"]
        set_trig("y10_5", v >= 5.0, f"{v:.2f}%", d, prog=v / 5.0 * 100)
        sp["us10y"] = {"now": v, "m3": b, "asof": str(d)}
    if IND.get("gsy_runup", {}).get("value") is not None:
        set_trig("gsy150", IND["gsy_runup"]["value"] >= 150,
                 f"{IND['gsy_runup']['value']:+.0f}%", IND["gsy_runup"].get("asof"),
                 prog=IND["gsy_runup"]["value"] / 150 * 100)
    # megaipo 是人工旗標，沒有外部資料來源，用 TODAY 是對的
    set_trig("megaipo", bool(params.get("megaipo_done")), "已完成" if params.get("megaipo_done") else "未發生")

    # ============ 新聞 ============
    def f_news():
        data["events"] = fetch_news()
    attempt("Google News", f_news)

    # ============ 層分數、綜合、象限、歷史 ============
    # 整層指標全部無效時填 None，不填 50.0——50 是一個編出來的中性分，違反 §5.1
    # 的根本契約，而且沒有任何機器抓得到（healthcheck 過去用同一條規則重算，
    # 所以兩邊會一起說謊）。真的發生時就讓它空著，composite 改以剩餘層重新歸一，
    # 比照 tw.heat 的做法。
    dims = {}
    for dk in data["dimMeta"]:
        ss = [i["score"] for i in data["indicators"] if i["dim"] == dk and i.get("score") is not None]
        dims[dk] = round(sum(ss) / len(ss), 1) if ss else None
    data["dims"] = dims
    live = {k: v for k, v in dims.items() if v is not None}
    wsum = sum(data["dimMeta"][k]["w"] for k in live)
    data["composite"] = round(sum(data["dimMeta"][k]["w"] * live[k] for k in live) / wsum, 1) if wsum else None
    hs = [dims[k] for k in ("L1", "L2") if dims[k] is not None]
    heat = round(sum(hs) / len(hs), 1) if hs else None
    support = round(100 - dims["L3"], 1) if dims["L3"] is not None else None
    if heat is None or support is None: regime = "待數據"
    elif heat >= 55 and support < 45: regime = "泡沫危險區"
    elif heat >= 55: regime = "過熱但有撐（melt-up 風險）"
    elif support >= 45: regime = "健康擴張"
    else: regime = "失速風險"
    data["quadrant"] = {"heat": heat, "support": support, "regime": regime}

    # trig＝當日觸發器點亮數。沒有它，「上週點亮幾個」就只能靠覆核當場記基準——
    # 2026-08-10 之前的舊筆沒有這個欄位，屬正常，前端與覆核要容忍缺欄。
    snap = {"date": str(TODAY), "composite": data["composite"], "dims": dims,
            "tw": tw.get("heat"), "quad": [support, heat],
            "trig": sum(1 for t in data["triggers"] if t.get("state"))}
    hist = [h for h in data["history"] if h["date"] != str(TODAY)]
    hist.append(snap)
    data["history"] = hist[-400:]
    data["meta"]["built"] = str(TODAY)
    data["meta"]["builtTime"] = f"{TODAY}（GitHub Actions 自動更新）"
    # 每個來源的「連續成功次數」。AGENT_BRIEF §9 要求「表上列的來源若已連續數週出現在
    # ok 裡，就該把它從表與白名單一起移除」——但 data.json 只留最後一次自動更新，這條
    # 規則過去沒有任何依據可查，寫了等於執行不了。改由引擎自己累計，healthcheck 才抓得到。
    _prev = (data["meta"].get("lastAutoRun") or {}).get("streak") or {}
    streak = {n: 0 for n in fail}
    for n in ok:
        streak[n] = int(_prev.get(n, 0)) + 1
    # 每個來源的「連續失敗次數」（v2.3.2，2026-11-11）。streak 只記成功、失敗一律歸零，
    # 所以分不出「剛壞一次」與「壞了一週」。healthcheck 靠這個欄位把白名單外的新失敗分級：
    # 連續 1 次 WARN、≥2 次 FAIL（NEW_FAIL_HARD）。理由見 MAINTENANCE §6.26。
    _pfr = (data["meta"].get("lastAutoRun") or {}).get("failrun") or {}
    failrun = {n: int(_pfr.get(n, 0)) + 1 for n in fail}
    # feed：這一輪由 Mac 端 feeds/fred.json 供應的 FRED 序列（v2.5.2，§6.32）。
    # attempt 照樣算成功——資料是 FRED 原值、日期也是 FRED 的——但不能安靜地變成常態，
    # 所以記下來讓 healthcheck WARN。
    data["meta"]["lastAutoRun"] = {"date": str(TODAY), "ok": ok, "fail": fail,
                                   "streak": streak, "failrun": failrun,
                                   "feed": sorted(FRED_VIA_FEED)}

    set_fresh(data["indicators"])
    refresh_mkt(data)          # 放在分數與 history 都定案之後：它壞掉也碰不到任何分數

    # 原子寫檔：進程在寫到一半被 kill（OOM／超時）時，截斷的 data.json 會讓之後
    # 每一次執行在第一行 json.loads 就死掉——先寫 .tmp 再 rename，rename 是原子的。
    tmp = DATA.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.replace(DATA)
    refresh_fallback_snapshot(data)
    log(f"done. composite={data['composite']} dims={dims} tw={tw.get('heat')} regime={regime} ok={len(ok)} fail={len(fail)}")
    if fail: log("failed (old values kept): " + ", ".join(fail))

# ------------------------------------------------------------------ 溫度軌跡圖的股價對照（v2.6.0）

def refresh_mkt(data):
    """更新 data["mkt"]：股價對照與三種市場標記。**不計分**，規格見 AGENT_BRIEF §4.7。

    刻意不走 main() 的 attempt()：那張 ok／fail 清單連續失敗兩次會讓 healthcheck FAIL、
    擋住每週覆核發布，而這一塊只是展示。失敗記在自己的 mkt.fail，healthcheck 只 WARN（§6.34）。
    """
    old = data.get("mkt") or {}
    try:
        import mkt_signals as K
        anchors = {i["id"]: i.get("anchors") for i in data["indicators"]}
        px = {k: K.px_long(sym, "2001-07-01", http_get) for k, sym in K.SYMS.items()}
        fail, obs = K.stale(px, TODAY), None
        # 圖窗最多 420 個交易日，再加 91 天基期；預設的 620 天會讓最舊的標記無聲消失
        try: obs = fred("BAMLH0A0HYM2", days=900)
        except Exception as e:
            fail.append("信用利差"); log(f"[mkt] 信用利差抓取失敗，信用背離沿用舊值：{str(e)[:120]}")
        stats = json.loads((ROOT / "backtest" / "temp_signals.json").read_text(encoding="utf-8"))
        new = K.build(px, anchors, obs, stats, old)
        new["built"], new["fail"] = str(TODAY), fail
        data["mkt"] = new
        log(f"[mkt] {len(new['rows'])} 列，過熱={new['hot']['on']} 恐慌={new['panic']['on']}")
    except Exception as e:
        log(f"[mkt] 更新失敗，沿用舊值：{str(e)[:200]}")
        if old: data["mkt"] = {**old, "fail": ["全部"]}

# ------------------------------------------------------------------ 離線退路快照

FALLBACK_MAXLAG = 14        # 天。healthcheck 的 WARN 門檻是 45，這裡刻意更緊
FALLBACK_MAXDIFF = 3.0      # composite 分差。healthcheck 是 5
FALLBACK_HIST = 60          # 快照的 history 裁到最後幾筆（頁面大小）

def refresh_fallback_snapshot(data, path=None):
    """把 index.html 的 #dashboard-data 內嵌快照重灌成現行 data.json。

    這份快照只有在 `fetch("data.json")` 失敗時才會被看到——**平常沒有人看得到它，
    所以它一放就是好幾個月**，而 fetch 失敗那天使用者看到的就是它。
    §6.7 記過同型的事：讀得到「鍵」不等於讀得到「欄位」。

    **不是每天重灌**：每天改 index.html 會讓一個 110KB 的檔案每天多一筆
    幾十 KB 的 diff，而快照本來就允許落後。只在「舊到會誤導」時重灌，
    門檻比 healthcheck 的 WARN 更緊，所以那個 WARN 永遠不該有機會亮。

    **決定重灌或不重灌都要 log。** 靜默跳過的守衛比沒有守衛更糟（§6.13）。
    """
    import re as _re
    p = Path(path) if path else ROOT / "index.html"
    if not p.is_file():
        log("[snapshot] 找不到 index.html，略過"); return False
    html = p.read_text(encoding="utf-8")
    m = _re.search(r'(<script[^>]*id="dashboard-data"[^>]*>)(.*?)(</script>)', html, _re.S)
    if not m:
        log("[snapshot] index.html 找不到 #dashboard-data 區塊，略過"); return False

    why = []
    try:
        old = json.loads(m.group(2))
    except Exception as e:
        old, why = None, [f"舊快照不是合法 JSON（{e.__class__.__name__}）"]
    if old is not None:
        if (old.get("meta") or {}).get("version") != (data.get("meta") or {}).get("version"):
            why.append("meta.version 不同")
        try:
            lag = (dt.date.fromisoformat(str(data["meta"]["built"])[:10])
                   - dt.date.fromisoformat(str(old["meta"]["built"])[:10])).days
            if lag > FALLBACK_MAXLAG: why.append(f"落後 {lag} 天")
        except Exception:
            why.append("舊快照的 meta.built 解不出日期")
        oc, dc = old.get("composite"), data.get("composite")
        if isinstance(oc, (int, float)) and isinstance(dc, (int, float)) \
                and abs(oc - dc) > FALLBACK_MAXDIFF:
            why.append(f"composite 差 {abs(oc - dc):.1f}")
        orx = (old.get("quadrant") or {}).get("regime")
        drx = (data.get("quadrant") or {}).get("regime")
        if orx and drx and orx != drx:
            why.append("象限 regime 不同")

    if not why:
        log("[snapshot] 內嵌快照仍在容忍範圍內，不重灌"); return False

    snap = dict(data)
    snap["history"] = (data.get("history") or [])[-FALLBACK_HIST:]
    body = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
    new_html = html[:m.start(2)] + body + html[m.end(2):]
    # 寫回之前先把自己產出的東西再解析一次。regex 換字串出錯時，
    # 頁面仍然是合法 HTML、只是那塊 JSON 壞了——而它平常沒人看得到。
    chk = _re.search(r'<script[^>]*id="dashboard-data"[^>]*>(.*?)</script>', new_html, _re.S)
    try:
        json.loads(chk.group(1))
    except Exception as e:
        log(f"**[snapshot] 重灌後的 JSON 解析失敗（{e}），沒有寫入 index.html**"); return False
    tmp = p.with_suffix(".html.tmp")
    tmp.write_text(new_html, encoding="utf-8")
    tmp.replace(p)
    log(f"[snapshot] 已重灌內嵌快照（{'、'.join(why)}）；history 裁到 {len(snap['history'])} 筆")
    return True


def selftest():
    assert abs(pw(42.18, [[25, 0], [32, 33], [40, 67], [44.19, 100]]) - 84.2) < 0.1
    assert vix_score(16.73) == 50.0
    assert zone(None) == "pending"
    rows = [("2023-07-01", "2023-09-30", 9917), ("2023-10-01", "2023-12-31", 9735),
            ("2024-01-01", "2024-03-31", 10952), ("2023-07-01", "2024-03-31", 30604),
            ("2023-07-01", "2024-06-30", 44477)]
    q = to_quarters(rows, (7, 1))
    assert q[dt.date(2024, 6, 30)] == 13873
    closes = [(dt.date(2020, 1, 1) + dt.timedelta(days=i), 100 * (1.001 ** i)) for i in range(800)]
    g = gsy_stats(closes)
    assert "ret24" in g and "accel" in g and "volchg" in g
    fx = '<rss><channel><item><title>T - Bloomberg</title><link>https://x/a</link><pubDate>Mon, 20 Jul 2026 08:00:00 GMT</pubDate><source url="https://b.com">Bloomberg</source></item></channel></rss>'
    assert _parse_news_items(fx)[0]["title"] == "T"
    assert bucket(dt.date(2026, 2, 28)) == "2026Q1" and bucket(dt.date(2026, 5, 31)) == "2026Q2"
    spy = [(dt.date(2026, 11, 20), 500.0), (dt.date(2026, 11, 27), 550.0)]
    est, days, sd = cape_rollforward(36.44, dt.date(2026, 11, 23), spy)
    assert abs(est - 40.084) < 0.01 and days == 4 and sd == dt.date(2026, 11, 27)
    assert cape_rollforward(36.44, dt.date(2026, 11, 1), spy)[0] is None
    # 基準日當天的收盤不可以當起點（v2.6.1 修的錯）
    spy2 = [(dt.date(2026, 11, 20), 500.0), (dt.date(2026, 11, 23), 520.0), (dt.date(2026, 11, 27), 550.0)]
    assert abs(cape_rollforward(36.44, dt.date(2026, 11, 23), spy2)[0] - 40.084) < 0.01
    # FRED feed（v2.5.2）：過期要擋、窗外要裁、缺序列要丟；引擎每一處 fred() 的序列都要在 FRED_SERIES 裡。
    _now = dt.datetime(2026, 12, 21, 0, 0, tzinfo=dt.timezone.utc)
    _e = {"fetched_at": "2026-12-20T05:40:00+08:00",
          "obs": [[str(TODAY - dt.timedelta(days=900)), 4.0], [str(TODAY - dt.timedelta(days=1)), 4.5]]}
    _j = {"series": {"DGS10": _e}}
    assert fred_feed_obs(_j, "DGS10", 620, _now) == [(TODAY - dt.timedelta(days=1), 4.5)]
    for _bad in ({"series": {"DGS10": {**_e, "fetched_at": "2026-12-10T05:40:00+08:00"}}}, {"series": {}}):
        try: fred_feed_obs(_bad, "DGS10", 620, _now); raise AssertionError("fred feed guard")
        except RuntimeError: pass
    _src = Path(__file__).read_text(encoding="utf-8")
    _used = set(re.findall(r'fred(?:_latest_and_back)?\("([A-Z0-9]+)"', _src))
    assert _used <= set(FRED_SERIES), f"FRED_SERIES 漏了：{sorted(_used - set(FRED_SERIES))}"
    assert FRED_FEED_DAYS >= max(int(x) for x in re.findall(r'fred(?:_latest_and_back)?\("[A-Z0-9]+"[^)]*days=(\d+)', _src) or [0])
    # FRED API（v2.5.3）：金鑰絕不能出現在例外訊息裡（attempt 會把訊息原樣寫進 Actions 日誌）
    import os, requests
    _get, _env = requests.get, os.environ.get("FRED_API_KEY")
    class _R: status_code = 403
    try:
        os.environ["FRED_API_KEY"] = "SELFTESTKEY0123"
        requests.get = lambda *a, **k: _R()
        try: fred_api("DGS10", "2026-01-01"); raise AssertionError("fred_api should fail")
        except RuntimeError as e: assert "SELFTESTKEY0123" not in str(e), "FRED 金鑰外洩到例外訊息"
        def _boom(*a, **k): raise requests.ConnectionError("https://api.stlouisfed.org/...?api_key=SELFTESTKEY0123")
        requests.get = _boom
        try: fred_api("DGS10", "2026-01-01"); raise AssertionError("fred_api should fail")
        except RuntimeError as e: assert "SELFTESTKEY0123" not in str(e), "FRED 金鑰外洩到例外訊息"
    finally:
        requests.get = _get
        if _env is None: os.environ.pop("FRED_API_KEY", None)
        else: os.environ["FRED_API_KEY"] = _env
    # 市場標記（v2.6.0）：mkt_signals 自帶 pw 與四項重建，必須和引擎同一個答案
    import random as _rd, mkt_signals as K
    _g = _rd.Random(3); _anc = {"gsy_runup": [[25, 0], [50, 25], [100, 60], [150, 85], [250, 100]],
        "gsy_accel": [[-30, 5], [0, 30], [30, 60], [80, 90], [150, 100]],
        "volchg": [[-6, 10], [0, 33], [5, 67], [15, 100]], "soxmom": [[0, 0], [10, 33], [25, 67], [60, 100]]}
    for _v in (-99, 0, 12.3, 60, 999): assert abs(K.pw(_v, _anc["soxmom"]) - pw(_v, _anc["soxmom"])) < 1e-9
    _d0, _a, _b, _x, _y = dt.date(2020, 1, 1), [], [], 100.0, 100.0
    for i in range(900):
        _x *= 1 + _g.gauss(.001, .02); _y *= 1 + _g.gauss(.0005, .01)
        _a.append((_d0 + dt.timedelta(days=i), _x)); _b.append((_d0 + dt.timedelta(days=i), _y))
    _s = gsy_stats(_a); _m = series_stats(_a)["chg3m"] - series_stats(_b)["chg3m"]
    _want = (pw(_s["ret24"], _anc["gsy_runup"]) + pw(_s["accel"], _anc["gsy_accel"])
             + pw(_s["volchg"], _anc["volchg"]) + pw(_m, _anc["soxmom"])) / 4
    assert abs(K.market_temp(_a, _b, _anc)[-1][1] - _want) < 1e-6, "重建溫度與引擎不一致"
    assert K.hot_flags(list(range(300)))[1][-1] and not K.hot_flags(list(range(300, 0, -1)))[1][-1]
    _t, _f = K.panic_flags([10.0] * 600 + [40.0]); assert _t[-1] == 10.0 and _f[-1] and _t[0] is None
    # 盤中跑到時，未收盤的那一根要丟掉（台北 11:00 的加權；台北 06:30 的美股則已收盤）
    _utc = dt.timezone.utc; _r = [(dt.date(2026, 12, 23), 1.0), (dt.date(2026, 12, 24), 2.0)]
    assert len(K.drop_unfinished(_r, "^TWII", dt.datetime(2026, 12, 24, 3, tzinfo=_utc))) == 1
    assert len(K.drop_unfinished(_r, "^TWII", dt.datetime(2026, 12, 24, 7, tzinfo=_utc))) == 2
    assert len(K.drop_unfinished(_r, "^GSPC", dt.datetime(2026, 12, 24, 22, 30, tzinfo=_utc))) == 2
    # 利差分數與 f_hy 同口徑：91 天基期、沒有基期就 None
    _o = [(_d0 + dt.timedelta(days=i), 3.0 + (0.5 if i >= 100 else 0)) for i in range(101)]
    assert K.oas_scores(_o, [_o[-1][0]], [[0, 25], [30, 50], [80, 75]]) == [60.0]
    assert K.oas_scores(_o, [_o[50][0]], [[0, 25], [30, 50]]) == [None]
    assert K.ffill(_r, [dt.date(2026, 12, 24)]) == [2.0] and K.ffill(_r, [dt.date(2026, 12, 24)], strict=True) == [1.0]
    assert K.stale({k: _r for k in K.SYMS}, dt.date(2026, 12, 26)) == [] and len(K.stale({k: _r for k in K.SYMS}, dt.date(2027, 1, 4))) == 5
    # 台積電權重（v2.6.2）：TDR 與沒有收盤價的不算
    _is = [{"公司代號": c, "產業別": k, "已發行普通股數或TDR原股發行股數": n} for c, k, n in
           (("2330", "24", "100"), ("1101", "01", "200"), ("9105", "91", "999"), ("1102", "01", "300"))]
    _px = [{"Code": "2330", "ClosingPrice": "1,000.00"}, {"Code": "1101", "ClosingPrice": "500"},
           {"Code": "9105", "ClosingPrice": "9"}, {"Code": "1102", "ClosingPrice": ""}]
    assert tsmc_weight_calc(_is, _px) == (50.0, 2)
    print("selftest OK")

if __name__ == "__main__":
    if "--selftest" in sys.argv: selftest()
    else: main()

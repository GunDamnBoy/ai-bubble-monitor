#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「AI 採用」分頁的資料（adoption.json）。只供展示，**不進任何分數**（MAINTENANCE §6.30）。

架構對照高盛〈AI Adoption Tracker〉，全部用公開資料：
  btos    Census BTOS 企業 AI 採用率（全國、產業、子產業、員工規模）
  invest  AI 相關硬體投資（BEA 電腦設備＋Census 資料中心／電力／電子廠營建）、M3 出貨
  labor   BLS CES 受 AI 影響產業就業、科技業占比、資料中心相關營建就業；CPS 失業率
  demand  Indeed Hiring Lab AI 職缺占比（CC BY 4.0）
  entry   新人進場門檻：JOLTS 招募率、首次求職失業、紐約聯準會新鮮人缺口、年輕勞參率缺口的合成指數，
          及其與失業率的落差（MAINTENANCE §6.31）

原則同引擎：任一段抓取失敗就保留上一版那一段、在 meta.fail 記名字，絕不編造。
抓取、重試、xlsx 解析與 BTOS 期別換算直接用引擎的函式（import update_data），不另寫一套。

用法：python scripts/update_adoption.py            # 寫 adoption.json
      python scripts/update_adoption.py --selftest # 只跑純函式的自我測試
"""
import json, sys, csv, io, datetime as dt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_data as U   # noqa: E402

OUT = U.ROOT / "adoption.json"
TODAY = U.TODAY
BACK = 13   # 半年＝13 期

# ---------------- 名稱對照 ----------------
SECT = {"11": "農林漁牧", "21": "礦業與油氣", "22": "公用事業", "23": "營建", "31": "製造業", "42": "批發", "44": "零售",
        "48": "運輸倉儲", "51": "資訊", "52": "金融保險", "53": "不動產租賃", "54": "專業科技服務", "55": "企業管理",
        "56": "行政支援廢棄物", "61": "教育服務", "62": "醫療社福", "71": "藝文娛樂", "72": "住宿餐飲", "81": "其他服務"}
SUB = {"113": "林業", "114": "漁獵", "115": "農林支援", "211": "油氣開採", "212": "採礦（油氣除外）", "213": "採礦支援活動",
       "221": "公用事業", "236": "建築營造", "237": "重型與土木工程", "238": "專業營造承包", "311": "食品製造",
       "312": "飲料菸草製造", "313": "紡織廠", "314": "紡織品製造", "315": "成衣製造", "316": "皮革製造", "321": "木製品製造",
       "322": "紙製品製造", "323": "印刷", "324": "石油煤製品", "325": "化學製造", "326": "塑膠橡膠製品", "327": "非金屬礦物製品",
       "331": "基本金屬", "332": "金屬製品", "333": "機械製造", "334": "電腦與電子產品製造", "335": "電機設備製造",
       "336": "運輸設備製造", "337": "家具製造", "339": "其他製造", "423": "耐久財批發", "424": "非耐久財批發",
       "425": "批發電子市場與代理", "441": "汽車與零件零售", "444": "建材園藝零售", "445": "食品飲料零售", "449": "家具家電零售",
       "455": "綜合商品零售", "456": "健康個人護理零售", "457": "加油站", "458": "服飾配件零售", "459": "運動嗜好書籍樂器零售",
       "481": "航空運輸", "483": "水運", "484": "卡車運輸", "485": "客運", "486": "管線運輸", "487": "觀光運輸", "488": "運輸支援",
       "492": "快遞", "493": "倉儲", "512": "影音製作", "513": "出版業", "516": "廣播與內容提供", "517": "電信",
       "518": "運算、資料處理與網站代管", "519": "網路搜尋、圖書館與檔案", "522": "信用中介", "523": "證券、商品與金融投資",
       "524": "保險業", "531": "不動產", "532": "租賃服務", "533": "無形資產出租", "541": "專業科技服務", "551": "企業管理",
       "561": "行政支援", "562": "廢棄物管理", "611": "教育服務", "621": "門診醫療", "622": "醫院", "623": "護理與居住照護",
       "624": "社會救助", "711": "表演與運動", "712": "博物館與歷史場所", "713": "娛樂、博弈與休閒", "721": "住宿", "722": "餐飲",
       "811": "修理維護", "812": "個人與洗衣服務"}
SIZE = {"A": "1–4 人", "B": "5–9 人", "C": "10–19 人", "D": "20–49 人", "E": "50–99 人", "F": "100–249 人", "G": "250 人以上"}

# 受 AI 影響產業（高盛 Ex.19 註腳的名單）；tech＝科技業占比的四項
AFF = {"CES6054161001": "管理顧問", "CES6054143001": "平面設計", "CES6056110001": "辦公室行政", "CES6056142001": "電話客服中心",
       "CES6054150001": "電腦系統設計", "CES5051320001": "軟體出版", "CES5051900001": "網路搜尋等資訊服務",
       "CES5051800001": "資料處理與代管", "CES5051200001": "影音製作", "CES5051600001": "廣播", "CES5051300001": "出版",
       "CES6056141001": "文件準備服務"}
DEV_NON = ["CES6054161001", "CES6054143001", "CES6056110001", "CES6056142001"]
DEV_TECH = ["CES6054150001", "CES5051320001", "CES5051900001", "CES5051800001"]
TECH = ["CES5051320001", "CES5051800001", "CES5051900001", "CES6054150001"]
DC = {"CES2023821001": "電氣承包商", "CES2023822001": "水電與空調承包商", "CES2023710001": "公用事業工程",
      "CES2023622001": "商業建築"}
CONS, TOTAL = "CES2000000001", "CES0000000001"
INDEED = {"US": "美國", "GB": "英國", "CA": "加拿大", "DE": "德國", "FR": "法國", "AU": "澳洲"}


# ---------------- 純函式（selftest 涵蓋） ----------------
def ym(d): return f"{d.year}-{d.month:02d}"

def ym_add(s, n):
    y, m = map(int, s.split("-")); k = y * 12 + m - 1 + n
    return f"{k // 12}-{k % 12 + 1:02d}"

def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None

def r1(x, n=1): return None if x is None else round(x, n)

def linfit(xs, ys):
    n = len(xs); mx, my = sum(xs) / n, sum(ys) / n
    k = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    return k, my - k * mx

def roll12(d, min_n=11):
    """{月: 值} 的 12 個月移動平均。容許窗內缺 1 個月（2025-10 美國政府停擺，CPS 當月停辦、永久沒有資料），
    否則缺一個月會讓後面 12 個月全被丟掉，折線圖的類別軸會把 2025-09 直接接到 2026-10。"""
    out, first = {}, min(d) if d else None
    for m in d:
        if ym_add(m, -11) < first: continue                     # 序列開頭不足 12 個月就不算，不用缺月額度
        xs = [d[ym_add(m, -j)] for j in range(12) if ym_add(m, -j) in d]
        if len(xs) >= min_n: out[m] = sum(xs) / len(xs)
    return out

def pct(v):
    try: return float(str(v).strip().rstrip("%"))
    except (TypeError, ValueError): return None


# ---------------- BTOS ----------------
def _btos_rows(sheets, keycol):
    """回傳 ({(key, 'cur'|'exp'): {期別: 值}}, 期別→參考期結束日)。keycol=True 表示第一欄是產業／規模代碼。"""
    est = sheets["Response Estimates"]
    hdr = [str(h) if h is not None else "" for h in est[0]]
    off = 1 if keycol else 0
    out = {}
    for r in est[1:]:
        if len(r) < 4 + off: continue
        q, ans = str(r[1 + off] or "").lower(), str(r[3 + off] or "").strip()
        if ans != "Yes" or "business functions" not in q or "employees" in q: continue
        kind = ("cur" if q.startswith("in the last two weeks, did this business use") else
                "exp" if q.startswith("during the next six months") else None)
        if not kind: continue
        key = str(r[0]).split(".")[0] if keycol else "US"
        out[(key, kind)] = {hdr[i]: pct(r[i]) for i in range(4 + off, min(len(hdr), len(r))) if pct(r[i]) is not None}
    ref = {}
    for r in sheets.get("Collection and Reference Dates", [])[1:]:
        if len(r) > 7 and r[3] is not None and isinstance(r[7], float):
            ref[str(r[3]).split(".")[0]] = (dt.date(1899, 12, 30) + dt.timedelta(days=int(r[7]))).isoformat()
    return out, ref

def btos_block():
    base = "https://www.census.gov/hfp/btos/downloads/"
    get = lambda name: U._xlsx_sheets(U.http_get(base + name, ua=U.UA_BROWSER).content)
    nat, ref = _btos_rows(get("National.xlsx"), False)
    cur, exp = nat[("US", "cur")], nat[("US", "exp")]
    cycles = sorted(cur)
    latest = cycles[-1]
    prior2, back = U._btos_back(latest, 2), U._btos_back(latest, BACK)
    national = {"labels": [], "current": [], "expected": [], "beat": []}
    for c in cycles:
        e6 = exp.get(U._btos_back(c, BACK))
        national["labels"].append(ref.get(c, c)); national["current"].append(cur[c])
        national["expected"].append(exp.get(c)); national["beat"].append(r1(cur[c] - e6) if e6 is not None else None)

    sec, _ = _btos_rows(get("Sector.xlsx"), True)
    sector = [{"name": "全體產業", "cur": cur[latest], "exp": exp.get(latest),
               "chg": r1(cur[latest] - cur[prior2]) if prior2 in cur else None, "all": True}]
    for code, name in SECT.items():
        c, e = sec.get((code, "cur"), {}), sec.get((code, "exp"), {})
        if latest in c:
            sector.append({"name": name, "cur": c[latest], "exp": e.get(latest),
                           "chg": r1(c[latest] - c[prior2]) if prior2 in c else None})

    sub, _ = _btos_rows(get("Subsector.xlsx"), True)
    subs = []
    for code, name in SUB.items():
        c, e = sub.get((code, "cur"), {}), sub.get((code, "exp"), {})
        if latest in c and latest in e:
            subs.append({"name": name, "cur": c[latest], "exp": e[latest], "chg": r1(e[latest] - c[latest])})

    siz, _ = _btos_rows(get("Employment%20Size%20Class.xlsx"), True)
    size = [{"name": n, "cur": siz.get((k, "cur"), {}).get(latest), "exp": siz.get((k, "exp"), {}).get(latest),
             "cur6m": siz.get((k, "cur"), {}).get(back)} for k, n in SIZE.items()]
    if any(s["cur"] is None for s in size): raise RuntimeError("btos: 員工規模缺最新期")
    return {"asof": ref.get(latest, latest), "cycle": latest, "national": national,
            "sector": sorted(sector, key=lambda s: -(s["exp"] or 0)),
            "sub_top": sorted(subs, key=lambda s: -s["cur"])[:15],
            "sub_exp": sorted(subs, key=lambda s: -s["chg"])[:15], "size": size}


# ---------------- 投資 ----------------
def construction_monthly():
    rows = U._xlsx_sheets(U.http_get("https://www.census.gov/construction/c30/xlsx/privsatime.xlsx",
                                     ua=U.UA_BROWSER).content)
    sh = next(iter(rows.values()))
    hdr_i = next(i for i, r in enumerate(sh[:10]) if r and str(r[0]).strip() == "Date")
    hdr = [str(h or "").strip() for h in sh[hdr_i]]
    col = {k: hdr.index(k) for k in ("Data center", "Electric", "Computer/ electronic/ electrical")}
    mon = {"Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6, "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10,
           "Nov": 11, "Dec": 12}
    out = {}
    for r in sh[hdr_i + 1:]:
        if not r: continue                          # xlsx 的空白列解析出來是 []
        s = str(r[0] or "")
        if len(s) < 6 or s[:3] not in mon or s[3] != "-": continue
        key = f"{2000 + int(s[4:6])}-{mon[s[:3]]:02d}"
        try: out[key] = {k: float(r[i]) / 1000 for k, i in col.items()}
        except (TypeError, ValueError): continue
    if len(out) < 60: raise RuntimeError("construction: 列數太少")
    return out

def invest_block():
    con = construction_monthly()
    comp = {f"{d.year}Q{(d.month - 1) // 3 + 1}": v for d, v in U.fred("B935RC1Q027SBEA", days=3650)}
    q = {}
    for k, v in con.items():
        y, m = map(int, k.split("-")); q.setdefault(f"{y}Q{(m - 1) // 3 + 1}", []).append(v)
    qs = sorted(k for k in comp if k in q and len(q[k]) == 3 and k >= "2020Q1")
    def qv(k): return {"computers": comp[k], **{n: mean([x[n] for x in q[k]]) for n in q[k][0]}}
    base_k = [k for k in qs if k.startswith("2022")]
    if len(base_k) != 4: raise RuntimeError("invest: 2022 四季不齊")
    base = {n: mean([qv(k)[n] for k in base_k]) for n in qv(base_k[0])}
    keys = [("computers", "電腦與周邊設備"), ("Data center", "資料中心營建"), ("Electric", "電力營建"),
            ("Computer/ electronic/ electrical", "電子製造廠營建")]
    hw = {"labels": qs, "series": [{"name": nm, "data": [r1(qv(k)[n] - base[n]) for k in qs]} for n, nm in keys]}
    hw["total"] = [r1(sum(s["data"][i] for s in hw["series"])) for i in range(len(qs))]

    m3 = {}
    for sid, nm in (("A34AVS", "電子計算機"), ("A34BVS", "儲存裝置"), ("A34XVS", "通訊設備"), ("A34SVS", "電腦與電子產品合計")):
        obs = U.fred(sid, days=3000)
        vals = {ym(d): v for d, v in obs}
        ks = sorted(vals)
        ma = {k: mean([vals.get(ym_add(k, -j)) for j in range(3)]) for k in ks if all(ym_add(k, -j) in vals for j in range(3))}
        if "2022-09" not in ma: raise RuntimeError(f"M3 {sid}: 缺 2022-09 基期")
        m3[nm] = {k: v / ma["2022-09"] * 100 for k, v in ma.items() if k >= "2019-01"}
    labs = sorted(set().union(*[set(v) for v in m3.values()]))
    return {"asof": qs[-1], "hw": hw,
            "m3": {"labels": labs, "series": [{"name": nm, "data": [r1(v.get(k)) for k in labs]} for nm, v in m3.items()]}}


# ---------------- 勞動 ----------------
def bls(series, y0, y1):
    """BLS API v2。無金鑰時額度按 IP 計（每天 25 次），GitHub Actions 的共用 IP 常被別人用光，
    所以有環境變數 BLS_API_KEY（repo secret）就帶上（每天 500 次、一次可查 20 年）。"""
    import os, requests
    body = {"seriesid": series, "startyear": str(y0), "endyear": str(y1)}
    if os.environ.get("BLS_API_KEY"): body["registrationkey"] = os.environ["BLS_API_KEY"]
    r = requests.post("https://api.bls.gov/publicAPI/v2/timeseries/data/", json=body,
                      headers={"User-Agent": U.UA_DEFAULT}, timeout=60)
    r.raise_for_status(); j = r.json()
    if j.get("status") != "REQUEST_SUCCEEDED": raise RuntimeError(f"BLS: {j.get('status')} {j.get('message')}")
    out = {}
    for s in j["Results"]["series"]:
        for x in s["data"]:
            if x["period"].startswith("M") and x["period"] != "M13":
                out.setdefault(s["seriesID"], {})[f"{x['year']}-{x['period'][1:]}"] = float(x["value"])
    return out

def labor_block():
    ids = list(AFF) + list(DC) + [CONS, TOTAL]
    y1 = TODAY.year
    S = {}
    for a, b in ((y1 - 19, y1 - 10), (y1 - 9, y1)):            # 無金鑰的 v2 一次最多 10 年
        for k, v in bls(ids, a, b).items(): S.setdefault(k, {}).update(v)
    miss = [k for k in ids if k not in S]
    if miss: raise RuntimeError(f"BLS 缺序列：{miss}")
    months = sorted(set.intersection(*[set(S[k]) for k in AFF]))
    chg = {m: sum(S[k][m] - S[k][ym_add(m, -1)] for k in AFF) for m in months if ym_add(m, -1) in months}
    cm = sorted(chg)
    aff = {"labels": [], "data": []}
    for m in cm:
        if m < "2017-01" or not all(ym_add(m, -j) in chg for j in range(3)): continue
        aff["labels"].append(m); aff["data"].append(r1(mean([chg[ym_add(m, -j)] for j in range(3)])))

    def yoy(k, m):
        p = ym_add(m, -12); return (S[k][m] / S[k][p] - 1) * 100 if p in S[k] and m in S[k] else None
    dev = {}
    for k in DEV_NON + DEV_TECH:
        base = mean([yoy(k, m) for m in S[k] if "2015-01" <= m <= "2019-12"])
        dev[k] = {m: yoy(k, m) - base for m in S[k] if m >= "2017-01" and yoy(k, m) is not None}
    dl = sorted(set.intersection(*[set(v) for v in dev.values()]))
    pack = lambda ks: {"labels": dl, "series": [{"name": AFF[k], "data": [r1(dev[k][m]) for m in dl]} for k in ks]}

    tm = sorted(m for m in S[TOTAL] if all(m in S[k] for k in TECH))
    share = {m: sum(S[k][m] for k in TECH) / S[TOTAL][m] * 100 for m in tm}
    fit = [m for m in tm if "2007-01" <= m <= "2019-12"]
    idx = {m: i for i, m in enumerate(tm)}
    kk, c0 = linfit([idx[m] for m in fit], [share[m] for m in fit])
    tech = {"labels": tm, "share": [r1(share[m], 3) for m in tm], "trend": [r1(kk * idx[m] + c0, 3) for m in tm]}

    b0 = "2022-12"
    dm = sorted(m for m in S[CONS] if m >= b0 and all(m in S[k] for k in DC))
    excess = {"labels": dm, "series": []}
    for k, nm in DC.items():
        excess["series"].append({"name": nm, "data": [r1(S[k][m] - S[k][b0] * S[CONS][m] / S[CONS][b0]) for m in dm]})
    excess["total"] = [r1(sum(s["data"][i] for s in excess["series"])) for i in range(len(dm))]
    ym21 = [m for m in dm if yoy(CONS, m) is not None]
    dcyoy = {"labels": ym21, "series": [{"name": nm, "data": [r1(yoy(k, m)) for m in ym21]} for k, nm in DC.items()]
             + [{"name": "營建業整體", "data": [r1(yoy(CONS, m)) for m in ym21]}]}

    un = {}
    for sid in ("UNRATE", "LNS14000036", "LNU04032237"):
        un[sid] = {ym(d): v for d, v in U.fred(sid, days=4500)}   # 多抓一年，讓 12 個月平均從 2016-01 就有值
    info12 = roll12(un["LNU04032237"])
    ul = sorted(m for m in un["UNRATE"] if m >= "2016-01" and m in un["LNS14000036"] and m in info12)
    unemp = {"labels": ul, "series": [{"name": "整體", "data": [un["UNRATE"][m] for m in ul]},
                                      {"name": "20–24 歲", "data": [un["LNS14000036"][m] for m in ul]},
                                      {"name": "資訊業（12 個月平均）", "data": [r1(info12[m], 2) for m in ul]}]}
    return {"asof": aff["labels"][-1], "aff": aff, "dev_non": pack(DEV_NON), "dev_tech": pack(DEV_TECH),
            "tech": tech, "dc_excess": excess, "dc_yoy": dcyoy, "unemp": unemp}


# ---------------- 需求 ----------------
def demand_block():
    txt = U.http_get("https://raw.githubusercontent.com/hiring-lab/ai-tracker/master/AI_posting.csv").text
    acc = {}
    for r in csv.DictReader(io.StringIO(txt)):
        c = r.get("jobcountry")
        if c in INDEED and r["date"] >= "2022-01-01":
            acc.setdefault((c, r["date"][:7]), []).append(float(r["AI_share_postings"]))
    labs = sorted({m for _, m in acc})
    if len(labs) < 12: raise RuntimeError("indeed: 月份太少")
    return {"asof": labs[-1], "labels": labs,
            "series": [{"name": nm, "data": [r1(mean(acc.get((c, m), [])), 2) for m in labs]} for c, nm in INDEED.items()]}


# ---------------- 新人進場門檻（MAINTENANCE §6.31） ----------------
# 四個成分各自標準化（2001–2019 基準）後等權平均成「入門門檻指數」，越高＝新人越難進場；
# 「落差」＝指數減失業率的 z 分數，量的是失業率看不到的那一半（在職者 vs 想進來的人）。
ENTRY_FRED = ["JTSHIR", "LNS13023569", "CLF16OV", "LNS11300036", "LNS11300060", "UNRATE"]
NYFED_CLM = "https://www.newyorkfed.org/medialibrary/research/interactives/data/college-labor-market/"
E_BASE = ("2001-01", "2019-12")

def interp_gaps(d, limit=2):
    """{月: 值} 內部缺月做線性內插，每段最多補 limit 個月（同 pandas interpolate(limit=2)）。
    只補首尾有值之間的洞；2025-10 停擺缺的那一個月靠這個補上。"""
    if not d: return dict(d)
    ks = sorted(d); out = dict(d); m = ks[0]
    while m < ks[-1]:
        n = ym_add(m, 1)
        if n not in d:
            j = n
            while j not in d: j = ym_add(j, 1)
            gap = []; k = n
            while k != j: gap.append(k); k = ym_add(k, 1)
            a, b, L = d[m], d[j], len(gap) + 1
            for i, g in enumerate(gap[:limit], 1): out[g] = a + (b - a) * i / L
            m = j
        else: m = n
    return out

def roll(d, n, f=None):
    """{月: 值} 的 n 個月滾動（窗內 n 個月全齊才算）；f 預設平均。"""
    f = f or (lambda xs: sum(xs) / len(xs))
    return {m: f([d[ym_add(m, -j)] for j in range(n)]) for m in d if all(ym_add(m, -j) in d for j in range(n))}

def zstat(d, lo=E_BASE[0], hi=E_BASE[1]):
    xs = [v for m, v in d.items() if lo <= m <= hi]
    mu = sum(xs) / len(xs); sd = (sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5
    return mu, sd

def entry_calc(F, ny_u, ny_ue):
    """F：{FRED 代碼: {月: 值}}；ny_u／ny_ue：紐約聯準會 {月: {欄名: 值}}。回傳 adoption.json 的 entry 段。"""
    F = {k: interp_gaps(v) for k, v in F.items()}
    end = max([max(v) for v in F.values()] + [max(ny_u), max(ny_ue)])
    J, NE, CLF, Y, P, UR = (F[k] for k in ENTRY_FRED)
    raw = {
        "hires": {m: -v for m, v in roll(J, 3).items()},
        "newent": roll({m: NE[m] / CLF[m] * 100 for m in NE if m in CLF}, 3),
        "ugap": {m: r["Recent graduates"] - r["All workers"] for m, r in ny_u.items()},
        "uegap": {m: r["Recent graduates"] - r["College graduates"] for m, r in ny_ue.items()},
    }
    gap = roll({m: Y[m] - P[m] for m in Y if m in P}, 3)
    trend = roll(gap, 120)
    raw["lfpgap"] = {m: -(gap[m] - trend[m]) for m in trend}
    z = {}
    for k, d in raw.items():
        mu, sd = zstat(d); z[k] = {m: (v - mu) / sd for m, v in d.items()}
    comp = {"hires": z["hires"], "newent": z["newent"], "lfpgap": z["lfpgap"],
            "gradgap": {m: (z["ugap"][m] + z["uegap"][m]) / 2 for m in z["ugap"] if m in z["uegap"]}}
    prov = set()
    for k, d in comp.items():                       # 落後的成分沿用最近值，最多 2 個月，標成暫估
        lm = max(d)
        for i in (1, 2):
            m = ym_add(lm, i)
            if m <= end: d[m] = d[lm]; prov.add(m)
    months = sorted(m for m in comp["hires"] if m >= E_BASE[0] and all(m in comp[k] for k in comp))
    idx = {m: sum(comp[k][m] for k in comp) / 4 for m in months}
    mu, sd = zstat({m: UR[m] for m in months})
    uz = {m: (UR[m] - mu) / sd for m in months}
    wedge = {m: idx[m] - uz[m] for m in months}
    conf = [m for m in months if m not in prov]
    bm = max((m for m in conf if m <= E_BASE[1]), key=lambda m: wedge[m])
    u3 = roll(UR, 3); sahm = {m: u3[m] - v for m, v in roll(u3, 12, min).items()}
    first = lambda ms, cond: next((m for m in ms if cond(m)), None)
    w08 = [m for m in months if "2005-01" <= m <= "2009-12"]
    lead = {"idx": first(w08, lambda m: idx[m] >= 0), "sahm": first(w08, lambda m: sahm.get(m, -9) >= 0.5)}
    if lead["idx"] and lead["sahm"]:
        a, b = (int(x[:4]) * 12 + int(x[5:]) for x in (lead["idx"], lead["sahm"])); lead["lag"] = a - b
    last = conf[-1]
    prev = conf[-2]
    ref = "2022-11" if "2022-11" in wedge else None
    show = [m for m in months if m >= "2022-01"]
    return {
        "asof": last, "prov": sorted(m for m in prov if m in idx),
        "labels": months, "idx": [r1(idx[m], 3) for m in months], "u_z": [r1(uz[m], 3) for m in months],
        "wedge": [r1(wedge[m], 3) for m in months],
        "comp": {"labels": show, "series": [{"name": nm, "data": [r1(comp[k][m], 3) for m in show]}
                 for k, nm in (("hires", "招募率（反轉）"), ("newent", "首次求職失業"),
                               ("gradgap", "新鮮人缺口"), ("lfpgap", "年輕勞參率缺口（反轉）"))]},
        "latest": {"month": last, "idx": r1(idx[last], 3), "u_z": r1(uz[last], 3), "wedge": r1(wedge[last], 3),
                   "wedge_prev": r1(wedge[prev], 3), "wedge_ref": r1(wedge[ref], 3) if ref else None, "ref": ref},
        "base_max": {"month": bm, "wedge": r1(wedge[bm], 3)},
        "lead2008": lead,
        "src": {k: max(F[k]) for k in ENTRY_FRED} | {"nyfed": max(ny_u)},
    }

def entry_block():
    y0 = 1990
    F = {}
    for s in ENTRY_FRED:
        F[s] = {ym(d): v for d, v in U.fred(s, days=(TODAY - dt.date(y0, 1, 1)).days)}
        if min(F[s]) > "2001-01" or len(F[s]) < 200: raise RuntimeError(f"entry: FRED {s} 歷史不足")
    def nyfed(name):
        out = {}
        for r in csv.DictReader(io.StringIO(U.http_get(NYFED_CLM + name).text)):
            try:
                mo, _, yy = r["Date"].split("/")
                out[f"{yy}-{int(mo):02d}"] = {k: float(v) for k, v in r.items() if k not in ("Date", "NBER") and v}
            except (ValueError, KeyError): continue
        if len(out) < 300: raise RuntimeError(f"entry: 紐約聯準會 {name} 列數太少")
        return out
    return entry_calc(F, nyfed("college-labor-unemployment-data.csv"), nyfed("college-labor-underemployment-data.csv"))


# ---------------- main ----------------
def main():
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    out, ok, fail = {}, [], []
    for name, fn in (("btos", btos_block), ("invest", invest_block), ("labor", labor_block), ("demand", demand_block),
                     ("entry", entry_block)):
        try:
            out[name] = fn(); ok.append(name)
        except Exception as e:
            fail.append(name); print(f"[FAIL] {name}: {e}", flush=True)
            if name in old: out[name] = old[name]        # 沿用上一版，不編造
    if not ok:
        print("[FAIL] 五段全部失敗，不寫檔"); return 1
    out["meta"] = {"built": str(TODAY), "ok": ok, "fail": fail,
                   "note": "展示用，不進任何分數（MAINTENANCE §6.30）。架構對照高盛〈AI Adoption Tracker〉，全部為公開資料。"}
    tmp = OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(OUT)
    print(f"[OK] adoption.json 寫入：成功 {ok}，失敗 {fail}", flush=True)
    return 0


def selftest():
    assert ym_add("2026-01", -1) == "2025-12" and ym_add("2025-12", 1) == "2026-01" and ym_add("2026-03", -12) == "2025-03"
    k, c = linfit([0, 1, 2], [1, 3, 5]); assert abs(k - 2) < 1e-9 and abs(c - 1) < 1e-9
    assert pct("25.0%") == 25.0 and pct(".") is None and pct(None) is None
    assert mean([1, None, 3]) == 2 and mean([None]) is None
    s = {ym_add("2024-01", i): float(i) for i in range(36) if ym_add("2024-01", i) != "2025-10"}   # 缺 2025-10
    r = roll12(s)
    assert "2025-10" not in r and "2025-11" in r and "2026-09" in r and "2026-06" in r       # 缺 1 個月的窗照算
    assert "2024-11" not in r and "2024-12" in r                                              # 前 11 個月不足
    assert roll12({**s, **{"2025-10": 21.0}})["2026-06"] == mean([s.get(ym_add("2026-06", -j), 21.0) for j in range(12)])
    assert "2025-11" not in roll12({k: v for k, v in s.items() if k != "2025-09"})           # 缺 2 個月就不算
    g = interp_gaps({"2025-09": 1.0, "2025-11": 3.0})                                        # 停擺缺 1 個月：補中點
    assert g["2025-10"] == 2.0
    g = interp_gaps({"2025-01": 0.0, "2025-05": 4.0})                                        # 缺 3 個月：只補前 2 個
    assert g["2025-02"] == 1.0 and g["2025-03"] == 2.0 and "2025-04" not in g
    r3 = roll({"2026-01": 1.0, "2026-02": 2.0, "2026-03": 6.0}, 3)
    assert r3 == {"2026-03": 3.0}
    assert roll({"2026-01": 5.0, "2026-02": 2.0}, 2, min) == {"2026-02": 2.0}
    mu, sd = zstat({"2001-01": 1.0, "2001-02": 3.0, "2020-01": 99.0})                         # 基準期外的值不算
    assert mu == 2.0 and abs(sd - 2 ** 0.5) < 1e-12
    print("selftest OK")


if __name__ == "__main__":
    if "--selftest" in sys.argv: selftest()
    else: sys.exit(main())

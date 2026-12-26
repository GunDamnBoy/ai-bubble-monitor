#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 泡沫監控儀表板 · 健康檢查（不改 repo、不碰 git、不連網）

「不改 repo」是精確的說法：本檔不會動 repo 內的任何檔案，但為了用 `node --check`
驗 index.html 的 JS 語法，會在系統暫存目錄寫一個唯一檔名的 .js 並在結束時刪掉。

用法：
    python3 healthcheck.py              # 自動偵測 repo 位置
    python3 healthcheck.py --repo PATH  # 指定 repo

輸出每行為 PASS／WARN／FAIL。維護時把 FAIL 與 WARN 全部帶進報告。
"""
import argparse
import ast
import datetime as dt
import json
import os
import re
import subprocess
import sys

R = {"pass": 0, "warn": 0, "fail": 0}
_LINES = []


def _p(kind, msg):
    R[kind] += 1
    _LINES.append((kind, msg))
    print(f"{kind.upper():4} {msg}")


def days_ago(s):
    """把 YYYY-MM-DD 轉成距今天數；格式不對回 None（不擋流程）。"""
    try:
        return (TODAY_TPE - dt.date.fromisoformat(str(s)[:10])).days
    except Exception:
        return None


def num(x):
    """只有真的是數字才回傳 float；None／字串／布林一律回 None。"""
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def same(a, b, tol=0.15):
    """數值比對的外層：雙方都是 None 算相符，其餘交給 near()。

    v2.1.8 讓 dims／composite／quadrant 在整層失效時合法地變成 None，而 near() 的
    定義是「兩者都是數字才算相符」——於是 None vs None 會判不一致，把一個**設計上
    支援的情境**變成 FAIL 擋住交付。tw.subs 那段早就寫了 (存 is None) != (算 is None)
    的正確版本，這裡當時沒照抄。
    """
    if a is None or b is None:
        return a is None and b is None
    return near(a, b, tol)


def near(a, b, tol=0.15):
    """兩者都是數字、且差距在容忍值內才算相符。

    不要退回舊的 `(a or -999)` 寫法：存檔值合法地等於 0（例如某層全部指標
    都是 0 分、或 tw 子群算出 0.0）時，`0 or -999` 會變成 -999 而誤報不一致。
    """
    fa, fb = num(a), num(b)
    return fa is not None and fb is not None and abs(fa - fb) <= tol


def ok(m): _p("pass", m)
def warn(m): _p("warn", m)
def bad(m): _p("fail", m)


# 各層指標項數。層人數直接決定質化佔比（等權平均），加減指標必須回頭改
# AGENT_BRIEF §4 各層表與 §4.5 的 27.5%。放在模組層是因為 index.html 那句
# 「N 項指標依三層頻率分組」也要拿它對帳。
# 2026-12-02 L3 6→7（加入 adopt_pace，MAINTENANCE §6.28）。
LAYER_N = {"L1": 9, "L2": 7, "L3": 7}

# 已知會失敗、設計上可降級的來源。
# 鍵＝`meta.lastAutoRun.fail` 裡出現的字串（由 update_data.py 的 attempt() 標籤決定）；
# 值＝AGENT_BRIEF.md 第 9 節那一列的辨識關鍵字。
# 兩者要對得起來：只加進這裡而沒寫進 §9，等於偷偷把一個失敗來源正常化。
# 2026-12-26 起是空的（v2.6.2，§6.36）：AAII 退出 senti、台積電權重改用證交所資料自算。
KNOWN_FAIL = {}
# 引擎已經沒有的 attempt() 標籤。舊的 data.json 裡還會留著，下一次自動更新就消失，不算失敗。
RETIRED_LABELS = {"AAII", "TW 台積電權重"}
# CNN Fear & Greed 已於 2026-08-22 退場：streak 連續成功 17 次（門檻 15），照 brief §9
# 的規則從白名單與 §9 的表一起移除。當初「Actions runner 通不通未實測」的疑慮，
# 由 streak 回答了。它之後再壞掉會是 FAIL 而不是 WARN——那正是目的。
# CBOE 已於 2026-08-17 退場：streak 連續成功 16 次（門檻 15），照 brief §9 的規則
# 從白名單與 §9 的表一起移除。它之後再壞掉就會是 FAIL 而不是 WARN——那正是目的。
# 白名單的意義是「這個來源壞掉屬於已知、只 WARN 不擋交付」；反過來說，把一個來源
# 留在名單裡就等於放棄偵測它。所以退場規則是硬的：連續成功達門檻才移除，移除時
# 同步刪掉 brief §9 那一列。
#
# 「連續數週都成功」以前沒有依據可查（data.json 只留最後一次自動更新），所以那條維護
# 規則寫了也執行不了。現在引擎會累計 meta.lastAutoRun.streak，超過這個門檻就 WARN，
# 提醒把該來源從 §9 與本名單一起移除。15 次自動更新 ≈ 三週（每週五個交易日）。
OK_STREAK_RETIRE = 15

# 白名單外的新失敗來源，連續失敗幾次才判 FAIL（v2.3.2，2026-11-11）。
# 以前是「出現一次就 FAIL」，而 healthcheck 是 auto_publish.py 的發布閘門——
# 2026-11-07 「TW 融資占市值」失敗一次（引擎已降級沿用 11-05 的值），就把 11-09 的
# 每週覆核整份擋下，直到手動 workflow_dispatch 重跑才放行（MAINTENANCE §6.26）。
# 連續 1 次 → WARN（引擎本來就會沿用舊值，頁面沒有錯）；≥ 此值 → FAIL。
# 代價：真的壞掉要晚一次引擎執行才擋。沒有 failrun 欄位（舊版引擎寫的 data.json）
# 一律當作 FAIL，不猜。已退場的來源（CBOE、CNN F&G）同樣走這條分級。
NEW_FAIL_HARD = 2

# 「今天」一律用台北日——引擎的 TODAY 是 UTC+8（update_data.py:13），asof 蓋的是台北日期。
# 本檔若用容器本地的 date.today()（Actions／覆核容器都是 UTC），在 UTC 16:00–24:00 的
# 窗口（台北隔日 00:00–08:00）會把引擎當天的戳記全判成「未來日期」而 FAIL 擋住流程。
TODAY_TPE = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=8)).date()

# 質化指標的 asof 過期門檻（天），依各項的自然更新頻率分開設，見 AGENT_BRIEF §4.5。
# 未列在這裡的質化 id 一律套 45 天預設——新增第七個質化指標時記得補一列。
# 放在模組層是因為 index.html 來源表的 QUALF 分級也要拿它對帳。
QUAL_MAXAGE = {"narrative": 21, "circular": 21, "weakcredit": 21,  # 每週覆核
               "tokens": 75,                                       # 月度第三方彙整
               "vc": 130, "cloudrev": 130}                         # 季度


def _is_repo(c):
    return bool(c) and os.path.isfile(os.path.join(c, "data.json")) \
        and os.path.isfile(os.path.join(c, "index.html"))


def find_repo(explicit=None):
    # 便宜的候選先查，命中就 return。下面那段 os.walk 只是最後手段——
    # 在家目錄非空的機器上（使用者的 Mac）它會掃好幾分鐘，看起來像整支程式當掉，
    # 而且連第一行輸出都還沒印。原本無條件先掃再比對，等於 --repo 形同虛設。
    for c in (explicit,
              os.path.dirname(os.path.abspath(__file__)),
              os.path.expanduser("~/Projects/ai-bubble-monitor"),
              os.path.expanduser("~/ai-bubble-monitor"),
              "/tmp/bubble", "/tmp/v2"):
        if _is_repo(c):
            return c
    cands = []
    for base in ("/sessions", os.path.expanduser("~")):
        if os.path.isdir(base):
            for root, dirs, _ in os.walk(base):
                if root.count(os.sep) - base.count(os.sep) > 4:
                    dirs[:] = []
                    continue
                if "ai-bubble-monitor" in dirs:
                    cands.append(os.path.join(root, "ai-bubble-monitor"))
                    dirs[:] = [d for d in dirs if d != "ai-bubble-monitor"]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "data.json")) and os.path.isfile(os.path.join(c, "index.html")):
            return c
    return None


# ---------------------------------------------------------------- 1. data.json
def check_data(repo):
    path = os.path.join(repo, "data.json")
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as ex:
        bad(f"data.json 無法解析：{ex}")
        return None
    ok("data.json 可解析")

    meta = d.get("meta", {})
    if meta.get("version") != 2:
        warn(f"meta.version = {meta.get('version')}（本檢查針對 v2 撰寫）")

    # 新鮮度
    built = meta.get("built")
    try:
        age = (TODAY_TPE - dt.date.fromisoformat(built)).days
        if age <= 1:
            ok(f"資料新鮮度：built={built}（{age} 天前）")
        elif age <= 4:
            warn(f"資料新鮮度：built={built}（{age} 天前；遇連假可能正常）")
        else:
            bad(f"資料新鮮度：built={built}（{age} 天前，Actions 可能已停擺）")
    except Exception:
        bad(f"meta.built 格式異常：{built!r}")

    # 層權重
    dm = d.get("dimMeta", {})
    wsum = sum(v.get("w", 0) for v in dm.values())
    if abs(wsum - 1.0) < 1e-9:
        ok("dimMeta 權重加總 = 1.0（" + "／".join(f"{k} {v['w']}" for k, v in dm.items()) + "）")
    else:
        bad(f"dimMeta 權重加總 = {wsum}，應為 1.0")

    # 指標 → 層分數 → 綜合溫度 → 象限：全部重算比對
    inds = d.get("indicators", [])
    got_n = {k: sum(1 for i in inds if i.get("dim") == k) for k in dm}
    if len(inds) == sum(LAYER_N.values()) and got_n == LAYER_N:
        ok(f"indicators 共 {len(inds)} 項，層人數符合規格 {LAYER_N}")
    else:
        warn(f"指標數 {len(inds)} 項、層人數 {got_n}，規格是 {sum(LAYER_N.values())} 項 {LAYER_N}"
             "（若是刻意增減，要同步更新 AGENT_BRIEF §4 各層表與 §4.5 的質化佔比 27.5%）")

    recomputed = {}
    for dk in dm:
        ss = [i["score"] for i in inds if i.get("dim") == dk and i.get("score") is not None]
        recomputed[dk] = round(sum(ss) / len(ss), 1) if ss else None   # v2.1.8：不再填 50.0
    stored = d.get("dims", {})
    diffs = [f"{k}: 存 {stored.get(k)} vs 算 {recomputed[k]}" for k in recomputed
             if not same(stored.get(k), recomputed[k])]
    if diffs:
        bad("層分數與指標不一致（有人改了分數沒重算）：" + "；".join(diffs))
    else:
        ok(f"層分數與指標一致：{recomputed}")

    live = {k: v for k, v in recomputed.items() if v is not None}
    wsum = sum(dm[k]["w"] for k in live)
    comp = round(sum(dm[k]["w"] * live[k] for k in live) / wsum, 1) if wsum else None
    if not same(d.get("composite"), comp):
        bad(f"composite 不一致：存 {d.get('composite')} vs 算 {comp}")
    else:
        ok(f"composite 一致：{comp}")

    hs = [recomputed[k] for k in ("L1", "L2") if recomputed.get(k) is not None]
    heat = round(sum(hs) / len(hs), 1) if hs else None
    support = round(100 - recomputed["L3"], 1) if recomputed.get("L3") is not None else None
    regime = ("待數據" if heat is None or support is None else
              "泡沫危險區" if heat >= 55 and support < 45 else
              "過熱但有撐（melt-up 風險）" if heat >= 55 else
              "健康擴張" if support >= 45 else "失速風險")
    q = d.get("quadrant", {})
    if not (same(q.get("heat"), heat) and same(q.get("support"), support)):
        bad(f"quadrant 不一致：存 {q} vs 算 heat={heat} support={support}")
    elif q.get("regime") != regime:
        bad(f"regime 不一致：存「{q.get('regime')}」vs 算「{regime}」")
    else:
        ok(f"象限一致：heat={heat} support={support}｜{regime}")

    # 指標欄位完整性
    need = {"id", "dim", "name", "score", "zone", "asof", "fresh"}
    prob = []
    for i in inds:
        miss = need - set(i)
        if miss:
            prob.append(f"{i.get('id')} 缺 {sorted(miss)}")
            continue
        s = i["score"]
        if s is not None and not (0 <= s <= 100):
            prob.append(f"{i['id']} score={s} 超出 0-100")
        z = "pending" if s is None else ("green" if s < 33 else "yellow" if s < 67 else "orange" if s < 84 else "red")
        if i["zone"] != z:
            prob.append(f"{i['id']} zone={i['zone']} 應為 {z}")
        a = i.get("anchors")
        if a and any(a[k][0] >= a[k + 1][0] for k in range(len(a) - 1)):
            prob.append(f"{i['id']} anchors 的 x 未遞增")
        if i.get("dim") not in dm:
            prob.append(f"{i['id']} dim={i.get('dim')} 不在 dimMeta")
    if prob:
        bad("指標欄位問題：" + "；".join(prob))
    else:
        ok("指標欄位、燈號、錨點單調性皆正常")

    # cape 的兩層降級（v2.6.1）：沿用上次的官方分母、或以 SPY 價格滾動最後一筆實測值。
    # 推估本身不是錯，但它不該安靜地變成常態——掛著就 WARN，讓每週覆核與維護看得到。
    cape = next((i for i in inds if i.get("id") == "cape"), None)
    if cape and str(cape.get("sub") or "").startswith(("推估", "沿用")):
        warn(f"cape 目前走備援（席勒官方檔抓不到）：{cape.get('sub')}")

    # tw_export 的 FRED 備援（v2.4.1）：口徑是美國自台灣進口，不是台灣總出口。
    # 同 cape 的理由：備援可以用，但不能安靜地變成常態。出現就代表 Mac 端的 feed 從資料月份月底起已超過 105 天。
    twx = next((i for i in d.get("tw", {}).get("items", []) if i.get("id") == "tw_export"), None)
    if twx and str(twx.get("sub") or "").startswith("備援"):
        warn(f"tw_export 目前用 FRED 備援口徑（Mac 端 feeds/tw_export.json 過期）：{twx.get('sub')}")

    # null 分數（退出平均）
    nulls = [i["id"] for i in inds if i.get("score") is None]
    if nulls:
        warn(f"score 為 null（已退出當層平均）：{', '.join(nulls)}")
    else:
        ok("無 null 分數指標")

    # fresh 是引擎依 asof 與 IND_MAXAGE 標的（v2.1.4 起才真的會寫 "stale"）。
    # 這裡用引擎自己那份門檻重算一次跟存檔比對——門檻改了而沒重跑、或有人手改
    # data.json 的 fresh，都會在這裡現形。定級 FAIL：它直接決定使用者看不看得到
    # 「⚠ 資料延遲」，錯了就是在頁面上謊報新鮮度。
    eng_src = ""
    engp = os.path.join(repo, "scripts", "update_data.py")
    if os.path.isfile(engp):
        eng_src = open(engp, encoding="utf-8").read()
    mma = re.search(r"^IND_MAXAGE = (\{.*?^\})", eng_src, re.S | re.M)
    mdef = re.search(r"^IND_MAXAGE_DEFAULT = (\d+)", eng_src, re.M)
    # asof 的解析**不另寫一份**：直接把引擎那支 asof_date 的原始碼挖出來執行。
    # 自己再寫一份解析器就是又開一個漂移面（這份 repo 最常犯的錯），而且
    # 兩份對「2026Q2 算到哪一天」的看法只要差一天，這個檢查就會誤報。
    _ns = {"re": re, "dt": dt}
    mfn = re.search(r"^def asof_date\(a\):.*?(?=^\ndef |\Z)", eng_src, re.S | re.M)
    if mfn:
        try:
            exec(compile(mfn.group(0), "<engine.asof_date>", "exec"), _ns)
        except Exception as ex:
            warn(f"引擎的 asof_date 取不出來（{ex}），fresh 無法對帳")
    _asof_date = _ns.get("asof_date")
    if not _asof_date:
        warn("解不出引擎的 asof_date，fresh 無法對帳"
             "——被重構過就要同步更新本檢查，不要讓它靜默跳過")
    elif not (mma and mdef):
        warn("解不出引擎的 IND_MAXAGE／IND_MAXAGE_DEFAULT，fresh 無法對帳"
             "——被重構過就要同步更新本檢查，不要讓它靜默跳過")
    else:
        maxage = ast.literal_eval(mma.group(1))
        dflt = int(mdef.group(1))
        # 漏補一列的指標會靜默落到 45 天預設——對日頻指標而言那等於把徽章關掉，
        # 而上面那個比對讀的是同一份表，只驗得了「一致」、驗不了「完整」。
        ids = {i["id"] for i in d.get("indicators", [])}
        miss, extra = sorted(ids - set(maxage)), sorted(set(maxage) - ids)
        if miss or extra:
            bad(f"IND_MAXAGE 與指標集合不符——缺：{miss or '無'}（會靜默套 {dflt} 天預設）／"
                f"多：{extra or '無'}。加減指標時這張表要跟著改（INTERNALS §6「幾處一組」）")
        # **基準日用資料自己的日期，不是今天。** 存檔的 fresh 是「上一次引擎執行那天」
        # 算出來的；用今天重算，週日／週一與每天 06:30 前那段（引擎還沒跑）就會出現
        # 假 FAIL，把每週覆核的交付卡死——而覆核者被 prompt 禁止改 asof，等於無解。
        basis = _asof_date((d.get("meta", {}).get("lastAutoRun") or {}).get("date")) \
            or _asof_date(d.get("meta", {}).get("built")) or TODAY_TPE
        bad_rows, unparsed = [], []
        for i in d.get("indicators", []):
            try:
                ad = _asof_date(i.get("asof"))
            except Exception:
                ad = None
            if ad is None:
                unparsed.append(i["id"]); continue
            lim = maxage.get(i["id"], dflt)
            want = "stale" if (basis - ad).days > lim else "ok"
            if i.get("fresh") != want:
                bad_rows.append(f"{i['id']}: 存檔 {i.get('fresh')!r}、依 asof={i['asof']}"
                                f"（距基準日 {basis} 有 {(basis - ad).days} 天）與門檻 {lim} 應為 {want!r}")
        if bad_rows:
            bad("fresh 與 asof／IND_MAXAGE 不一致：" + "；".join(bad_rows[:4])
                + ("…" if len(bad_rows) > 4 else ""))
        else:
            nstale = sum(1 for i in d.get("indicators", []) if i.get("fresh") == "stale")
            msg = f"fresh 與 asof／門檻一致（基準日 {basis}，{nstale} 項標為資料延遲）"
            if unparsed:
                msg += f"；asof 解不出日期而略過：{unparsed}"
            (warn if unparsed else ok)(msg)

    # 質化指標集合
    QUAL = {"narrative", "circular", "weakcredit", "vc", "cloudrev", "tokens"}
    actual = {i["id"] for i in inds if i.get("qual")}
    if actual == QUAL:
        ok(f"質化指標集合符合規格（{len(QUAL)} 項）")
    else:
        bad(f"質化指標集合漂移：多 {sorted(actual - QUAL)}、少 {sorted(QUAL - actual)}")

    # 質化指標的 note／asof 稽核。
    #
    # 質化分數沒有引擎可以重算，唯一的查核機制是人寫的 note（AGENT_BRIEF §4.5）。
    # 但「note 一定要有分數軌跡」這條沒辦法無差別套用：vc／cloudrev 是季度指標，
    # 分數整季不動時 note 本來就不該重寫，硬要求會製造永遠修不掉的 WARN——
    # 而永遠修不掉的 WARN 等於沒有 WARN。所以這裡只查三件做得到的事：
    #   (1) note 裡若寫了「… → Y」的軌跡，Y 必須等於現在的 score
    #       （這才是真正的失效模式：分數改了、note 忘了改，或改錯邊）
    #   (2) note 裡要有一個看得出來的日期／月份，否則理由無從判斷是否過期
    #   (3) asof 停太久 → 這一項已經連續好幾次覆核沒被真正看過
    #       門檻依各指標的自然更新頻率分開設，不用同一個數字。
    # （QUAL_MAXAGE 已移到模組層，因為 check_brief 也要拿它跟 index.html 的 QUALF 對帳）
    # 「本週由 4.5 下修至 4.0（score 80→70）」「本週由橙(82)轉紅(85)」都要抓得到
    TRAIL = [re.compile(r"(\d+(?:\.\d+)?)\s*(?:→|->)\s*(\d+(?:\.\d+)?)"),
             re.compile(r"本週由\D{0,4}(\d+(?:\.\d+)?)\D{0,6}?"
                        r"(?:轉|升至|降至|上修至|下修至|改為)\D{0,4}(\d+(?:\.\d+)?)")]
    DATEISH = re.compile(r"\d{4}-\d{1,2}(?:-\d{1,2})?|\d{1,2}\s*[/月]\s*\d{0,2}")
    qprob, qwarn = [], []
    for i in inds:
        if not i.get("qual"):
            continue
        qid, note, sc = i["id"], str(i.get("note") or ""), num(i.get("score"))
        # (1) 軌跡終點對不對得上現在的分數
        ends = [m for rx in TRAIL for m in rx.finditer(note)]
        if ends and sc is not None:
            tail = float(ends[-1].group(2))
            # 級距分數（0–100）才比對；narrative 那種「4.5 下修至 4.0」是原始級數，跳過
            if tail > 5 and abs(tail - sc) > 1e-9:
                qprob.append(f"{qid}：note 軌跡終點 {tail:g} ≠ 現在的 score {sc:g}")
        # (2) 日期
        if not DATEISH.search(note):
            qwarn.append(f"{qid} 的 note 沒有任何可辨識的日期")
        # (3) asof 停太久
        a = days_ago(str(i.get("asof"))[:7] + "-01"
                     if re.fullmatch(r"\d{4}-\d{2}\D*", str(i.get("asof")) or "")
                     else i.get("asof"))
        lim = QUAL_MAXAGE.get(qid, 45)
        if a is None:
            qwarn.append(f"{qid} 的 asof={i.get('asof')!r} 解不出日期")
        elif a > lim:
            qwarn.append(f"{qid} 的 asof 已 {a} 天沒動（該項門檻 {lim} 天）")
    if qprob:
        bad("質化 note 與 score 不符：" + "；".join(qprob))
    for w in qwarn:
        warn("質化：" + w)
    if not qprob and not qwarn:
        ok(f"質化 {len(QUAL)} 項的 note 軌跡、日期與 asof 新鮮度皆正常")

    # 觸發器
    TRIG = {"hy80", "ccc12", "gsy150", "cpi4", "policy_gap", "y10_5", "megaipo", "sahm05"}
    tr = d.get("triggers", [])
    tids = {t.get("id") for t in tr}
    if tids == TRIG:
        lit = [t["id"] for t in tr if t.get("state")]
        # 項數從 TRIG 現算。原本這行把「7」寫死在訊息字串裡——集合比對通過了
        # （8 == 8），印出來的字卻還在說 7。**通過的檢查印出說謊的字**，
        # 是 §6.4／§6.8 那一族最小的一顆。
        ok(f"觸發器 {len(TRIG)} 項齊全，點亮 {len(lit)}/{len(TRIG)}"
           + ("：" + ", ".join(lit) if lit else ""))
    else:
        bad(f"觸發器集合漂移：多 {sorted(tids - TRIG)}、少 {sorted(TRIG - tids)}")
    if any(t.get("state") not in (0, 1, True, False) for t in tr):
        bad("觸發器 state 必須是 0/1")

    # 觸發器的 note 自 v2.2.10 起由引擎的 TRIG_NOTE 無條件覆寫。少一個 id 就會
    # 靜默沿用 data.json 的種子值——`gsy150` 那顆對使用者宣稱「歷史崩盤機率 80% 區」
    # 十四天沒人發現，就是因為 v2.2.1 把 indicators[].note 交給引擎時漏了這一份，
    # 而沒有任何機器在看種子欄位。這條檢查就是那一格的守衛，比照 IND_MAXAGE 的做法。
    # 定級 FAIL：漏一個 id 的後果是頁面上留著一句沒人維護的舊話。
    mtn = re.search(r"^\s*TRIG_NOTE = (\{.*?^\s*\})", eng_src, re.S | re.M)
    if not eng_src:
        pass                      # 沒有引擎原始碼（例如只驗 data.json）就不驗這一項
    elif not mtn:
        warn("解不出引擎的 TRIG_NOTE，觸發器 note 無法對帳"
             "——被重構過就要同步更新本檢查，不要讓它靜默跳過")
    else:
        tn = ast.literal_eval(mtn.group(1))
        miss = sorted(TRIG - set(tn))
        extra = sorted(set(tn) - TRIG)
        if miss or extra:
            bad(f"TRIG_NOTE 與觸發器集合不符——缺：{miss or '無'}（會靜默沿用種子 note）／"
                f"多：{extra or '無'}")
        else:
            stale = [t["id"] for t in tr
                     if t.get("id") in tn and t.get("note") != tn[t["id"]]]
            if stale:
                warn(f"觸發器 note 與引擎的 TRIG_NOTE 不同（下次引擎跑完會自動改寫）："
                     f"{', '.join(stale)}")
            else:
                ok(f"TRIG_NOTE 涵蓋全部 {len(TRIG)} 項觸發器，且與 data.json 一致")

    # asof 不可以是未來：那只可能來自「拿今天當來源日期」這類編造
    future = []
    for label, rows in (("指標", inds), ("觸發器", tr),
                        ("tw.items", (d.get("tw") or {}).get("items") or [])):
        for r in rows:
            a = days_ago(r.get("asof"))
            if a is not None and a < 0:
                future.append(f"{label} {r.get('id')}（{r.get('asof')}）")
    if future:
        bad("asof 是未來日期：" + "／".join(future))

    # 台灣
    tw = d.get("tw", {})
    TWI = {t["id"]: t for t in tw.get("items", [])}
    # 這是本檔用來**重算** tw.subs／tw.heat 的第二份成員定義（下面 check_brief 那段
    # 對帳讀的是引擎原始碼，查不到這一份）。加減子群成員時它也要改——2026-08-17 補
    # tw_daytrade 時就漏改了這一份，引擎一跑就 FAIL 2 條，正是 INTERNALS §6「幾處一組」講的事。
    subs_def = {"動能": ["tsmc_200dma", "tsmc_52w", "elec_rel", "twii_pos"],
                "估值": ["tsmc_pe", "odm_pe"],
                "籌碼": ["tw_margin", "tw_daytrade", "short_ratio"],
                "槓桿": ["margin_mktcap", "margin_keeprate", "credit_turnover"],
                "基本面": ["tw_rev", "tw_export"]}
    missing = [i for ids in subs_def.values() for i in ids if i not in TWI]
    if missing:
        bad(f"tw.items 缺少子群成員：{missing}")
    subs = {}
    for k, ids in subs_def.items():
        ss = [TWI[i]["score"] for i in ids if i in TWI and TWI[i].get("score") is not None]
        subs[k] = round(sum(ss) / len(ss), 1) if ss else None
    sd = [f"{k}: 存 {tw.get('subs', {}).get(k)} vs 算 {v}" for k, v in subs.items()
          if (tw.get("subs", {}).get(k) is None) != (v is None)
          or (v is not None and not near(tw.get("subs", {}).get(k), v))]
    if sd:
        bad("tw.subs 不一致：" + "；".join(sd))
    else:
        ok(f"tw.subs 一致：{subs}")
    # 權重**不在這裡寫死**（v2.3.0 之前這是第五份拷貝，2026-09-24 加「槓桿」子群時
    # 它是唯一沒被改到的一份，於是 heat 用舊權重重算、報了一個假的不一致）。
    # 改讀 data.json 的 tw.subWeights——它在下面會與引擎的 wmap 及 brief §4.6 三方對帳，
    # 所以拿它當基準不是放水，是把唯一真相集中到一處。
    wmap = {k: float(v) for k, v in (tw.get("subWeights") or {}).items()}
    valid = {k: v for k, v in subs.items() if v is not None and k in wmap}
    if not wmap:
        warn("data.json 缺 tw.subWeights，tw.heat 無法對帳（引擎跑過一次就會有）")
    missing_w = [k for k in subs if k not in wmap]
    if wmap and missing_w:
        bad(f"tw.subWeights 缺少子群 {missing_w}（subs 有、權重表沒有）")
    ws = sum(wmap[k] for k in valid)
    if wmap and not ws:
        # 全部子群都 null：分母為 0，heat 算不出來。以前這裡直接跳過，連 heat 一致性
        # 都不檢查，等於整塊靜默——正是 §4.5 批判過的「抓不到就跳過」。
        bad("tw.subs 所有子群皆為 null，tw.heat 無法計算（台股資料整批失效？）")
    if wmap and ws:
        h = round(sum(v * wmap[k] for k, v in valid.items()) / ws, 1)
        if not near(tw.get("heat"), h):
            bad(f"tw.heat 不一致：存 {tw.get('heat')} vs 算 {h}")
        else:
            ok(f"tw.heat 一致：{h}")
        # 分母不是 1.0 時要講出來。null 子群被剔除後重新歸一是設計，但它意味著
        # **那個子群補回來的那一天，tw.heat 會不連續地跳一下**——看起來會像資料出錯。
        # 沉默地 PASS 等於把一個未來一定會發生的誤判留給下一個人。
        if ws < 0.999:
            gone = [k for k in subs if subs[k] is None]
            base = sum(v * wmap[kk] for kk, v in valid.items())   # 分子（尚未歸一）
            sim = ""
            if len(gone) == 1:
                g = gone[0]
                sim = "，屆時約為 " + "／".join(
                    f"{g} {x} 分→heat {round(base + wmap[g] * x, 1)}" for x in (35, 50, 67))
            warn(f"tw.heat 目前以 {len(valid)}/{len(wmap)} 組歸一（分母 {ws:.2f}，缺：{'、'.join(gone)}）"
                 f"——補齊那天 heat 會不連續跳動（現值 {tw.get('heat')}）{sim}")
    if "tsmc_weight" in TWI:
        aw = TWI["tsmc_weight"].get("asof")
        try:
            age = (TODAY_TPE - dt.date.fromisoformat(str(aw))).days
            (warn if age > 14 else ok)(f"tsmc_weight（每日自算）asof={aw}（{age} 天前）")   # 14 天涵蓋春節休市
        except Exception:
            warn(f"tsmc_weight asof 格式異常：{aw!r}")

    # history
    h = d.get("history", [])
    dates = [x.get("date") for x in h]
    if len(dates) != len(set(dates)):
        dup = sorted({x for x in dates if dates.count(x) > 1})
        bad(f"history 有重複日期：{dup}")
    elif dates != sorted(dates):
        bad("history 未依日期遞增排序")
    elif len(h) > 400:
        bad(f"history 共 {len(h)} 筆，超過 400 上限")
    else:
        ok(f"history {len(h)} 筆，日期唯一且遞增（{dates[0]} → {dates[-1]}）")
    if dates and dates[-1] != built:
        bad(f"history 最後一筆 {dates[-1]} ≠ meta.built {built}")
    # v2（2026-08-04）才有象限。更早的舊筆不回填（history 只附加），是已知事實、不必天天 WARN；
    # 之後的筆缺 quad 才是引擎壞了。
    noquad = [x["date"] for x in h if "quad" not in x]
    lost = [x for x in noquad if x >= "2026-08-04"]
    if lost:
        warn(f"history 有 {len(lost)} 筆 v2 之後的紀錄缺 quad：{lost[0]} … {lost[-1]}")
    elif noquad:
        ok(f"history 缺 quad 的只有 v2 以前的 {len(noquad)} 筆舊紀錄（設計如此，不回填）")
    trail = [x for x in h if "quad" in x]
    ok(f"象限軌跡目前 {len(trail)} 個點") if trail else bad("象限軌跡沒有任何點")

    # events：逐項獨立判斷，不要用 elif 串（第一個問題會蓋掉後面的）
    ev = d.get("events", [])
    if not ev:
        bad("events 空白")
    else:
        probs = []
        if len(ev) > 12:
            probs.append(f"共 {len(ev)} 條，超過 12 上限")
        nourl = [str(x.get("t", "?"))[:16] for x in ev if not x.get("url")]
        if nourl:
            probs.append(f"{len(nourl)} 條缺 url（{nourl[0]}…）")
        nod = [str(x.get("t", "?"))[:16] for x in ev if not x.get("d")]
        if nod:
            probs.append(f"{len(nod)} 條缺日期 d（{nod[0]}…）")
        if probs:
            bad("events：" + "；".join(probs))
        else:
            ok(f"events {len(ev)} 條、皆有 url（最新 {ev[0].get('d')}）")

    # stage：純人工維護，最常見的漏更新是「勾選數改了，current 與 note 沒跟著改」
    st = d.get("stage", {})
    sprob = []
    cl = st.get("checklist", [])
    if len(cl) != 6:
        sprob.append(f"checklist 應為 6 項，實際 {len(cl)}")
    badst = [c.get("item", "?")[:12] for c in cl if num(c.get("state")) not in (0.0, 0.5, 1.0)]
    if badst:
        sprob.append(f"checklist state 只能是 0／0.5／1，異常：{badst}")
    cur = num(st.get("current"))
    if cur is None or not (1 <= cur <= 4):
        sprob.append(f"stage.current={st.get('current')!r} 應是 1–4 的數")
    sts = st.get("stages", [])
    act = [s for s in sts if s.get("active")]
    if len(sts) != 4:
        sprob.append(f"stages 應為 4 階，實際 {len(sts)}")
    if len(act) != 1:
        sprob.append(f"stages 必須剛好一階 active，實際 {len(act)} 階")
    elif cur is not None and int(cur) != act[0].get("n"):
        sprob.append(f"stage.current={cur} 的整數位與 active 階段 n={act[0].get('n')} 不符")
    if len(act) == 1:
        an = act[0].get("n") or 0
        wrong = [s.get("n") for s in sts
                 if bool(s.get("done")) != ((s.get("n") or 0) < an)]
        if wrong:
            sprob.append(f"stages 的 done 應為「n < active 才 True」，不符：{wrong}")
    # note 開頭的「點亮 X／6」必須等於 checklist 實際加總
    # note 開頭的「點亮 X／6」必須存在，且等於 checklist 實際加總。
    # 這裡刻意「抓不到就報錯」而不是「抓不到就跳過」：舊版寫成 `if m and …`，
    # 於是把全形／改成半形、或改寫句型，就會靜靜地關掉比對，而且照樣印一行 PASS
    # 說 stage 一致——比沒有檢查更糟。斜線兩種都收，句型不對則明講。
    lit = sum(num(c.get("state")) or 0 for c in cl)
    m = re.search(r"點亮\s*([0-9.]+)\s*[／/]\s*(\d+)", str(st.get("note", "")))
    if not m:
        sprob.append("stage.note 找不到「點亮 X／6」這一句（格式要照抄，"
                     f"目前 checklist 實算是 {lit:g}／{len(cl)}）")
    elif abs(float(m.group(1)) - lit) > 1e-9 or int(m.group(2)) != len(cl):
        sprob.append(f"stage.note 寫「點亮 {m.group(1)}／{m.group(2)}」，"
                     f"但 checklist 實際是 {lit:g}／{len(cl)}")
    if sprob:
        bad("stage：" + "；".join(sprob))
    else:
        ok(f"stage 一致：{st.get('label')} current={st.get('current')}，checklist 點亮 {lit:g}／{len(cl)}")

    # charts
    ch = d.get("charts", {})
    for k in ("aggQ", "ttm"):
        rows = ch.get(k, [])
        qs = [r.get("q") for r in rows]
        if qs != sorted(qs):
            bad(f"charts.{k} 季別未遞增")
        prov = [r for r in rows if r.get("prov")]
        if prov:
            p = prov[-1]
            if p.get("have") is None:
                # ttm 的初步旗標由 aggQ 帶入，本身不重複記 have／missing
                ok(f"charts.{k} 末筆為初步季 {p['q']}（初步旗標沿用 aggQ）")
            else:
                miss = "／".join(p.get("missing", [])) or "無"
                ok(f"charts.{k} 末筆為初步季 {p['q']}（{p['have']}/5 家，缺 {miss}）")
        else:
            ok(f"charts.{k} 末筆 {qs[-1] if qs else '無'}（無初步季）")

    # lastAutoRun
    lar = meta.get("lastAutoRun", {})
    if not lar:
        # 整塊缺失代表引擎從未成功跑完過——這不該只是末行一句「成功 0 項」的誤導 PASS
        bad("meta.lastAutoRun 不存在或為空：引擎從未寫過執行紀錄，自動更新可能從沒跑成功過")
    KNOWN = set(KNOWN_FAIL)
    fails = set(lar.get("fail", [])) - RETIRED_LABELS
    newf = fails - KNOWN
    if newf:
        fr = lar.get("failrun")
        if isinstance(fr, dict):
            hard = {k for k in newf if int(fr.get(k, NEW_FAIL_HARD)) >= NEW_FAIL_HARD}
        else:
            hard = set(newf)      # 舊版引擎沒寫 failrun：分不出第幾次，從嚴
        soft = newf - hard
        if hard and isinstance(fr, dict):
            bad(f"新的失敗來源已連續失敗 ≥{NEW_FAIL_HARD} 次（非已知清單）：{sorted(hard)}")
        elif hard:
            bad(f"出現新的失敗來源（非已知清單；meta.lastAutoRun 沒有 failrun、分不出第幾次，從嚴判定）："
                f"{sorted(hard)}")
        if soft:
            warn(f"新的失敗來源首次失敗（非已知清單，引擎已沿用舊值；下一次自動更新再失敗就是 FAIL）："
                 f"{sorted(soft)}")
    if fails & KNOWN:
        warn(f"已知失敗來源（設計上可降級）：{sorted(fails & KNOWN)}")
    # FRED 經 Mac 端 feed 供應（v2.5.2，MAINTENANCE §6.32）：資料是 FRED 原值、日期也是 FRED 的，
    # 所以 attempt 算成功、不擋發布；但它代表 Actions 直連仍被擋，不能安靜地變成常態——同 cape 推估的理由。
    if lar.get("feed"):
        warn(f"FRED 直連失敗、改由 Mac 端 feeds/fred.json 供應：{lar['feed']}（直連仍被擋；feed 停了就會變成上面的失敗分級）")
    # feed 檔本身的年紀：Mac 端停了，引擎會在 96 小時後拒用（FRED_FEED_MAXAGE_H）。提早一天提醒。
    # 只在 FRED 真的用到 feed、或 FRED 有失敗時才看年紀：哪天直連解封、Mac 端停掉，feed 檔留著也不該天天叫。
    fp = os.path.join(repo, "feeds", "fred.json")
    fred_trouble = bool(lar.get("feed")) or any(str(x).startswith("FRED") for x in lar.get("fail", []))
    if fred_trouble and os.path.exists(fp):
        try:
            fj = json.load(open(fp, encoding="utf-8"))
            now = dt.datetime.now(dt.timezone.utc)
            old_s = []
            for sid, ent in (fj.get("series") or {}).items():
                t = dt.datetime.fromisoformat(str(ent.get("fetched_at")))
                if t.tzinfo is None: t = t.replace(tzinfo=dt.timezone.utc)
                h = (now - t).total_seconds() / 3600
                if h > 72: old_s.append(f"{sid}（{h:.0f}h）")
            if old_s:
                warn(f"feeds/fred.json 有序列超過 72 小時沒更新（引擎 96 小時後拒用）：{old_s}；查 ~/Library/Logs/bubble-twexport.log")
            else:
                ok(f"feeds/fred.json {len(fj.get('series') or {})} 條序列都在 72 小時內")
        except Exception as ex:
            warn(f"feeds/fred.json 解析失敗：{ex}")
    elif fred_trouble and not os.path.exists(fp):
        warn("FRED 有失敗、而 feeds/fred.json 不存在：先查 repo secret FRED_API_KEY 是否還有效（官方 API 是主路）；Mac 端備援預設沒啟用（MAINTENANCE §6.32）")
    # §9 的反向規則：白名單裡的來源若已連續成功夠久，就該退場，否則它會安靜地留著，
    # 下次真的壞掉只會是 WARN 而不是 FAIL。沒有 streak 欄位代表引擎還沒跑過新版，不報錯。
    # 抓不到就 WARN，不是靜默跳過照印 PASS——後者可以無聲關掉整個比對，
    # 這正是 §4.5 那條「舊版寫成『抓不到就跳過』比沒有檢查更糟」的教訓。
    stk = lar.get("streak")
    if not isinstance(stk, dict) or not stk:
        warn("meta.lastAutoRun.streak 不存在或為空，白名單退場檢查跳過"
             "（引擎跑過一次新版就會有；若已跑過還是空的，就是引擎那段沒生效）")
    else:
        retire = {k: stk[k] for k in KNOWN if stk.get(k, 0) >= OK_STREAK_RETIRE}
        if retire:
            warn("已連續成功 ≥%d 次、可考慮從 brief §9 與 KNOWN_FAIL 移除：%s"
                 % (OK_STREAK_RETIRE, ", ".join(f"{k}({v})" for k, v in sorted(retire.items()))))
        elif not KNOWN:
            ok("已知失敗白名單是空的：任何來源失敗都照連續次數分級")
        else:
            # 沒出現在 streak 裡的白名單來源標成「—」：它代表該來源這次既沒成功也沒失敗，
            # 通常表示 attempt() 標籤被改了而 §9／KNOWN_FAIL 沒跟上。
            ok("白名單來源的連續成功次數都還沒到退場門檻（%d 次執行）：%s" % (
                OK_STREAK_RETIRE,
                ", ".join(f"{k}={stk[k]}" if k in stk else f"{k}=—（本次未執行）"
                          for k in sorted(KNOWN))))
        absent = [k for k in KNOWN if k not in stk]
        if absent:
            warn("白名單來源本次既不在 ok 也不在 fail（attempt 標籤可能已改名）：%s"
                 % ", ".join(sorted(absent)))
    ok(f"最近一次自動更新 {lar.get('date')}：成功 {len(lar.get('ok', []))} 項、失敗 {len(fails)} 項")
    return d


# ------------------------------------------------------------ 2. brief 一致性
def check_brief(repo, d):
    path = os.path.join(repo, "AGENT_BRIEF.md")
    if not os.path.isfile(path):
        bad("找不到 AGENT_BRIEF.md")
        return
    txt = open(path, encoding="utf-8").read()
    ok("AGENT_BRIEF.md 存在")
    if not d:
        return

    # 層權重
    dm = d["dimMeta"]
    for dk, label in (("L1", "L1"), ("L2", "L2"), ("L3", "L3")):
        m = re.search(r"\*\*" + dk + r"\*\*\s*\|[^|]*\|\s*\*\*([0-9.]+)\*\*", txt)
        if not m:
            warn(f"brief 中找不到 {label} 的權重列")
        elif abs(float(m.group(1)) - dm[dk]["w"]) > 1e-9:
            bad(f"brief 的 {label} 權重 {m.group(1)} ≠ data.json 的 {dm[dk]['w']}")
    ok("brief 層權重與 data.json 比對完成")

    # 錨點
    IND = {i["id"]: i for i in d["indicators"]}
    mism, checked = [], 0
    for line in txt.splitlines():
        m = re.match(r"\|\s*`(\w+)`\s*\|", line)
        if not m or m.group(1) not in IND:
            continue
        a = re.findall(r"`(\[\[[^`]*\]\])`", line)
        if not a:
            continue
        try:
            want = ast.literal_eval(a[0])
        except Exception:
            continue
        checked += 1
        got = IND[m.group(1)].get("anchors")
        if got and [[float(x) for x in p] for p in want] != [[float(x) for x in p] for p in got]:
            mism.append(f"{m.group(1)}: brief {want} vs data {got}")
    if mism:
        bad("brief 錨點與 data.json 不符：" + "；".join(mism))
    else:
        ok(f"brief 錨點與 data.json 相符（比對 {checked} 項）")

    # 台灣指標錨點：tw.items 沒有 anchors 欄位，錨點只寫在引擎的 tupd(...) 裡，
    # brief §4.6 的表是人手改分數時唯一的規格來源 → 必須機械比對，否則一定漂
    up = os.path.join(repo, "scripts", "update_data.py")
    if os.path.isfile(up):
        eng = engine_tw_anchors(up)
        if not eng:
            # 引擎重構（tupd 改名、分數先存變數再傳）會讓這裡回空 dict，之後
            # mism2／undoc／bt 全空、三個分支都不走——「抓不到就靜默跳過照印 PASS」
            # 的變體，只是藏在 else-chain 的縫裡。抓不到就要說。
            warn("引擎的台灣錨點解析不到（tupd 呼叫型態可能已改），§4.6 對帳整段跳過")
        bt = {}
        for line in txt.splitlines():
            m = re.match(r"\|\s*`(\w+)`\s*\|", line)
            if not m or m.group(1) not in eng:
                continue
            a = re.findall(r"`(\[\[[^`]*\]\])`", line)
            if a:
                try:
                    bt[m.group(1)] = ast.literal_eval(a[0])
                except Exception:
                    pass
        undoc = sorted(set(eng) - set(bt))
        mism2 = [f"{k}: brief {bt[k]} vs 引擎 {eng[k]}" for k in sorted(bt)
                 if [[float(x) for x in p] for p in bt[k]]
                 != [[float(x) for x in p] for p in eng[k]]]
        if mism2:
            bad("brief §4.6 的台灣錨點與 update_data.py 不符：" + "；".join(mism2))
        elif undoc:
            warn(f"引擎有錨點但 brief §4.6 沒記的台灣指標：{undoc}（手改分數時會沒有依據）")
        elif bt:
            ok(f"brief §4.6 台灣錨點與引擎一致（比對 {len(bt)} 項）")

    # 台股子群權重：brief §4.6 的表 ↔ 引擎的 wmap ↔ data.json 的 tw.subWeights。
    # 三處一致的規則本來只寫在文件裡，依 MAINTENANCE §6.7／§6.8 的結論改成機器把關。
    up_ = os.path.join(repo, "scripts", "update_data.py")
    if os.path.isfile(up_):
        msrc = re.search(r"wmap\s*=\s*(\{[^}]*\})", open(up_, encoding="utf-8").read())
        if not msrc:
            warn("update_data.py 找不到 wmap，台股子群權重無法對帳（是不是改名了？）")
        else:
            eng_w = {k: float(v) for k, v in ast.literal_eval(msrc.group(1)).items()}
            bw = {}
            for line in txt.split("\n"):
                # 不寫死子群名：認的是 §4.6 那張表的**結構**——中文名 ∣ 小數權重 ∣
                # 以反引號 id 開頭的成員欄。寫死名字的版本在新增子群時會安靜地漏掉那一列。
                m = re.match(r"\|\s*([一-鿿]+)\s*\|\s*(0\.\d+)\s*\|\s*`\w+`", line)
                if m:
                    bw[m.group(1)] = float(m.group(2))
            dw = {k: float(v) for k, v in (d.get("tw", {}).get("subWeights") or {}).items()}
            if bw != eng_w:
                bad(f"brief §4.6 子群權重 {bw} 與引擎 wmap {eng_w} 不符")
            elif not dw:
                warn("data.json 缺 tw.subWeights（前端會少印子群權重；引擎跑過一次就會有）")
            elif dw != eng_w:
                bad(f"data.json 的 tw.subWeights {dw} 與引擎 wmap {eng_w} 不符")
            elif abs(sum(eng_w.values()) - 1.0) > 1e-9:
                bad(f"台股子群權重加總 {sum(eng_w.values())} ≠ 1.0")
            else:
                ok(f"台股子群權重三處一致且加總 = 1.0：{eng_w}")

        # 子群的**成員組成**（不只權重）：brief §4.6 的表 ↔ 引擎的 subs_def。
        # 「籌碼是唯一的單點子群」這句話在 brief 與 MAINTENANCE 各有一份拷貝，
        # 改了成員而沒同步就會無聲變成假的——依 §6.8 的教訓，交給機器守。
        esrc = re.search(r"subs_def\s*=\s*(\{.*?\})\s*\n", open(up_, encoding="utf-8").read(), re.S)
        if not esrc:
            warn("update_data.py 找不到 subs_def，台股子群成員無法對帳")
        else:
            try:
                eng_m = {k: sorted(v) for k, v in ast.literal_eval(esrc.group(1)).items()}
            except Exception:
                eng_m = None
                warn("update_data.py 的 subs_def 解析失敗，台股子群成員無法對帳")
            if eng_m:
                bm = {}
                for line in txt.split("\n"):
                    m = re.match(r"\|\s*([一-鿿]+)\s*\|\s*0\.\d+\s*\|(\s*`\w+`.+?)\|", line)
                    if m:
                        bm[m.group(1)] = sorted(re.findall(r"`(\w+)`", m.group(2)))
                if bm != eng_m:
                    diff = [f"{k}: brief {bm.get(k)} vs 引擎 {eng_m.get(k)}"
                            for k in set(bm) | set(eng_m) if bm.get(k) != eng_m.get(k)]
                    bad("brief §4.6 子群成員與引擎 subs_def 不符：" + "；".join(diff))
                else:
                    singles = [k for k, v in eng_m.items() if len(v) == 1]
                    ok(f"台股子群成員 brief↔引擎一致（單點子群：{singles or '無'}）")

    # index.html 來源表的質化頻率分級（QUALF）↔ 本檔的 QUAL_MAXAGE。
    # 兩份分級各自寫死，改一邊不會有人記得改另一邊——正是要靠機器盯的那種。
    ih = os.path.join(repo, "index.html")
    if os.path.isfile(ih):
        mq = re.search(r"const QUALF = (\{.*?\});", open(ih, encoding="utf-8").read(), re.S)
        if not mq:
            warn("index.html 找不到 QUALF，質化頻率分級無法對帳")
        else:
            fe = dict(re.findall(r"(\w+)\s*:\s*\"([^\"]+)\"", mq.group(1)))
            # 天數門檻 → 該落在哪個頻率字眼
            def band(days):
                return "週" if days <= 30 else ("月" if days <= 90 else "季")
            mism = [f"{k}: 來源表寫「{fe[k]}」但 QUAL_MAXAGE={QUAL_MAXAGE[k]} 天（應為{band(QUAL_MAXAGE[k])}頻）"
                    for k in QUAL_MAXAGE if k in fe and not fe[k].startswith(band(QUAL_MAXAGE[k]))]
            missq = sorted(set(QUAL_MAXAGE) - set(fe))
            if mism:
                bad("index.html 來源表的質化頻率與 QUAL_MAXAGE 不符：" + "；".join(mism))
            elif missq:
                warn(f"QUAL_MAXAGE 有、index.html 的 QUALF 沒列的質化指標：{missq}（會落到預設值）")
            else:
                ok(f"index.html 來源表質化頻率與 QUAL_MAXAGE 一致（{len(fe)} 項）")

    # §9 已知失效來源 vs healthcheck 的 KNOWN_FAIL 白名單
    s9 = txt.split("## 9.", 1)[-1].split("\n## 10.", 1)[0]
    undoc9 = [k for k, kw in KNOWN_FAIL.items() if kw not in s9]
    if undoc9:
        bad("healthcheck 把 " + "／".join(undoc9) +
            " 當成已知可降級的失敗來源，但 brief 第 9 節沒有這一列"
            "（等於偷偷把失敗正常化）")
    else:
        ok(f"brief §9 已知失效來源與 healthcheck 白名單一致（{len(KNOWN_FAIL)} 項）")

    # 觸發器門檻文字
    for tid in ("hy80", "ccc12", "gsy150", "cpi4", "policy_gap", "y10_5", "megaipo", "sahm05"):
        if f"`{tid}`" not in txt:
            bad(f"brief 第 3.5 節缺觸發器 {tid}")

    # 台灣籃
    up = os.path.join(repo, "scripts", "update_data.py")
    if os.path.isfile(up):
        src = open(up, encoding="utf-8").read()
        codes = set(re.findall(r'\("(\d{4})", "', src.split("TW_BASKET", 1)[-1][:600]))
        bcodes = set(re.findall(r"`(\d{4}) ", txt)) | set(re.findall(r"`(\d{4})\s", txt))
        miss = codes - bcodes
        if miss:
            bad(f"brief 的台灣籃缺少 update_data.py 有的代號：{sorted(miss)}")
        elif codes:
            ok(f"台灣月營收籃 {len(codes)} 檔，brief 與引擎一致")

    # cron
    wf = os.path.join(repo, ".github", "workflows", "update.yml")
    if os.path.isfile(wf):
        y = open(wf, encoding="utf-8").read()
        # 單引號、雙引號、裸值三種 YAML 寫法都要認得（含行尾註解）；認不得就 WARN，不能無聲消失。
        # 行首只允許空白與 "-"，免得先匹配到被註解掉的 cron 行而誤判 FAIL。
        m = re.search(r"^[ \t-]*cron:\s*['\"]?([^'\"\n#]+?)['\"]?\s*(?:#.*)?$", y, re.M)
        if m:
            if m.group(1).strip() in txt:
                ok(f"workflow cron `{m.group(1).strip()}` 與 brief 一致")
            else:
                bad(f"workflow cron `{m.group(1).strip()}` 未出現在 brief 第 7 節")
        else:
            warn("update.yml 裡解析不到 cron 表達式，cron↔brief 對帳跳過")
        if "pages/builds" in y:
            ok("workflow 保有 Pages 明確重建步驟（GITHUB_TOKEN 推送不會自動重建）")
        else:
            bad("workflow 缺少 POST /pages/builds 步驟 → 網站會停在舊值")
        if re.search(r"pages:\s*write", y):
            ok("workflow 具備 pages: write 權限")
        else:
            bad("workflow 缺少 pages: write 權限")
        # FRED 的 csv 端點擋自動抓取（§6.32），只剩官方 API 會成功；workflow 沒把 secret 傳進去，十條序列就只能靠 Mac 端 feed
        if "FRED_API_KEY: ${{ secrets.FRED_API_KEY }}" in y:
            ok("workflow 把 FRED_API_KEY secret 傳給引擎")
        else:
            warn("workflow 沒把 FRED_API_KEY 傳給引擎：FRED 只能退回 csv（被擋）與 Mac 端 feed（MAINTENANCE §6.32）")
    else:
        bad("找不到 .github/workflows/update.yml")
    # 「AI 採用」每週流程也要 FRED（invest／labor／entry 三段）。2026-12-21 只補了 update.yml，這支漏了（§6.36）
    ap = os.path.join(repo, ".github", "workflows", "adoption.yml")
    if os.path.isfile(ap):
        if "FRED_API_KEY: ${{ secrets.FRED_API_KEY }}" in open(ap, encoding="utf-8").read():
            ok("adoption workflow 把 FRED_API_KEY secret 傳給腳本")
        else:
            warn("adoption workflow 沒把 FRED_API_KEY 傳給腳本：invest／labor／entry 三段會抓不到（MAINTENANCE §6.36）")


# -------------------------------------------------------- 3-a. 內嵌退路快照
def check_fallback(html, d):
    """index.html 內嵌的 #dashboard-data 是 fetch data.json 失敗時的離線退路。
    它不會自動更新，v1→v2 改版時最容易被遺忘（曾發生整頁退回 v1 舊模型）。"""
    m = re.search(r'<script[^>]*id="dashboard-data"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        bad("index.html 找不到 #dashboard-data 內嵌退路快照")
        return
    try:
        fb = json.loads(m.group(1))
    except Exception as ex:
        bad(f"#dashboard-data 內嵌快照不是合法 JSON：{ex}")
        return

    fv = (fb.get("meta") or {}).get("version")
    dv = (d.get("meta") or {}).get("version") if d else None
    if dv is None:
        warn("data.json 沒有 meta.version，無法比對內嵌快照版本")
    elif fv == dv:
        ok(f"#dashboard-data 內嵌快照版本與 data.json 相同（v{fv}）")
    else:
        bad(f"#dashboard-data 內嵌快照是 v{fv}，data.json 是 v{dv}"
            "（fetch 失敗時整頁會退回舊模型，須以現行 data.json 重新產生）")

    for k in ("triggers", "quadrant", "dims"):
        if k not in fb:
            bad(f"#dashboard-data 內嵌快照缺 v2 區塊 {k}")

    fh, dh = len(fb.get("history") or []), len((d or {}).get("history") or [])
    if fh > 60:
        warn(f"#dashboard-data 內嵌快照 history {fh} 筆，超過 60 筆就該裁到最後 60 筆以免頁面過大")
    elif fh:
        ok(f"#dashboard-data 內嵌快照 history {fh} 筆（data.json {dh} 筆）")
    else:
        warn("#dashboard-data 內嵌快照 history 是空的（離線開啟時象限軌跡與歷史表會整塊消失）")

    # 快照本來就是「某個時點的拷貝」，跟 data.json 不同是正常的；危險的是它舊到
    # 講出另一個故事——fetch 失敗那天，使用者看到的會是這份快照而不是最新數字。
    # 所以不比對「有沒有差」，只比對「差到會誤導沒有」。
    if d:
        fb_built, d_built = (fb.get("meta") or {}).get("built"), (d.get("meta") or {}).get("built")
        lag = None
        try:
            lag = (dt.date.fromisoformat(str(d_built)[:10])
                   - dt.date.fromisoformat(str(fb_built)[:10])).days
        except Exception:
            warn(f"內嵌快照 meta.built={fb_built!r} 解不出日期，無法判斷落後多久")
        div = []
        if lag is not None and lag > 45:
            div.append(f"built 落後 data.json {lag} 天（{fb_built} vs {d_built}）")
        fc, dc = num(fb.get("composite")), num(d.get("composite"))
        if fc is not None and dc is not None and abs(fc - dc) > 5:
            div.append(f"composite 差 {abs(fc - dc):.1f}（快照 {fc} vs 現行 {dc}）")
        fr = (fb.get("quadrant") or {}).get("regime")
        dr = (d.get("quadrant") or {}).get("regime")
        if fr and dr and fr != dr:
            div.append(f"象限 regime 不同（快照「{fr}」vs 現行「{dr}」）")
        if div:
            warn("內嵌快照已舊到會誤導，請以現行 data.json 重灌："
                 + "；".join(div))
        elif lag is not None:
            ok(f"內嵌快照與現行 data.json 差距在容忍範圍內（落後 {lag} 天）")


def engine_tw_anchors(path):
    """用 AST 抓出 tupd("id", ..., pw(值, [[錨點]]), ...) 裡的錨點字面值。

    台灣指標的錨點沒有進 data.json（tw.items 沒有 anchors 欄位），只以字面量
    寫在引擎裡，所以這是唯一能跟 brief §4.6 對帳的來源。抓不到（例如分數不是
    直接由 pw 算出來）就不列入，寧可少報也不要誤報。
    """
    out = {}
    if not os.path.isfile(path):
        return out
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except SyntaxError:
        return out
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "tupd" and n.args):
            continue
        iid = n.args[0]
        if not (isinstance(iid, ast.Constant) and isinstance(iid.value, str)):
            continue
        for sub in ast.walk(n):
            if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name)
                    and sub.func.id == "pw" and len(sub.args) >= 2):
                try:
                    out[iid.value] = ast.literal_eval(sub.args[1])
                except Exception:
                    pass
                break
    return out


def engine_spreads(path):
    """用 AST 找出 update_data.py 寫進 sp[...] 的鍵與欄位。
    回傳 {鍵: {欄位, ...}}；只認得字面量寫法（sp["hy"] = {...}、sp["hy"]["y1"] = ...），
    動態組出來的鍵抓不到，所以這裡的結果是「保證有寫」而不是「全部」。"""
    out = {}
    if not os.path.isfile(path):
        return out
    try:
        tree = ast.parse(open(path, encoding="utf-8").read())
    except SyntaxError:
        return out

    def const(node):
        return node.value if isinstance(node, ast.Constant) else None

    for n in ast.walk(tree):
        if not isinstance(n, ast.Assign):
            continue
        for t in n.targets:
            if not isinstance(t, ast.Subscript):
                continue
            base, key = t.value, const(t.slice)
            if isinstance(base, ast.Name) and base.id == "sp" and isinstance(key, str):
                flds = out.setdefault(key, set())
                if isinstance(n.value, ast.Dict):
                    flds.update(k for k in map(const, n.value.keys) if isinstance(k, str))
            elif (isinstance(base, ast.Subscript) and isinstance(base.value, ast.Name)
                  and base.value.id == "sp" and isinstance(const(base.slice), str)
                  and isinstance(key, str)):
                out.setdefault(const(base.slice), set()).add(key)
    return out


# -------------------------------------------------------- 3-b. spreads 欄位對帳
def check_spreads_keys(repo, html, d):
    """前端信用磚塊直接讀 charts.spreads.<鍵>.<欄位>；引擎沒寫的欄位會算成 NaN
    並顯示成「−NaNbp」。曾經真的上線過，所以做成機械檢查。"""
    if "const sp = DATA.charts.spreads" not in html:
        warn("index.html 找不到 const sp = DATA.charts.spreads，略過 spreads 對帳")
        return
    js = "\n".join(re.findall(
        r"<script(?![^>]*application/json)[^>]*>(.*?)</script>", html, re.S))
    # 點記法 sp.hy.m3 與括號記法 sp["hy"]["m3"] 都要認得，否則改個寫法就漏檢
    read_keys = set(re.findall(r"\bsp\.([A-Za-z_]\w*)", js))
    read_keys |= set(re.findall(r"""\bsp\[\s*["'](\w+)["']\s*\]""", js))
    # 鍵與欄位各自可能是 .name 或 ["name"]，四種組合都要抓
    KEY = r"""(?:\.([A-Za-z_]\w*)|\[\s*["'](\w+)["']\s*\])"""
    read_fields = set()
    for k1, k2, f1, f2 in re.findall(r"\bsp" + KEY + r"\s*" + KEY, js):
        read_fields.add(((k1 or k2), (f1 or f2)))
    if not read_keys:
        warn("index.html 沒有讀取任何 charts.spreads 鍵，略過對帳")
        return

    up = os.path.join(repo, "scripts", "update_data.py")
    written = engine_spreads(up)
    live = d.get("charts", {}).get("spreads") or {} if d else {}

    miss = sorted(read_keys - set(written) - set(live))
    if miss:
        bad("index.html 讀 charts.spreads 的 " + "／".join(miss) +
            "，但 update_data.py 沒有寫入（該磚塊會空白或顯示 NaN）")
    else:
        ok(f"charts.spreads 前端讀取的 {len(read_keys)} 個鍵，引擎都有寫入")

    # data.json 還有、但引擎已經不再寫的鍵：現在看起來正常，值卻永遠凍在今天
    # （不能只用 read_keys - written - live，那會被 live 裡的殘值蓋掉這類退化）
    regress = sorted((read_keys & set(live)) - set(written))
    if regress:
        bad("charts.spreads 的 " + "／".join(regress) +
            " 仍在 data.json 裡，但 update_data.py 已經不寫了"
            "（前端照畫，值會停在最後一次寫入的日期，看起來卻很正常）")

    unused = sorted(set(written) - read_keys)
    if unused:
        warn("引擎寫了 charts.spreads 的 " + "／".join(unused) +
             "，但前端沒有畫（無害，確認是不是忘了做磚塊）")

    holes, pending = [], []
    for k, f in sorted(read_fields):
        if k not in live or not isinstance(live[k], dict):
            continue          # 鍵本身的問題已在上面報過
        if f in live[k]:
            continue
        (pending if f in written.get(k, set()) else holes).append(f"{k}.{f}")
    if holes:
        bad("前端讀得到鍵但引擎沒寫欄位：" + "／".join(holes) +
            "（相減會變成 NaN，引擎要補寫或前端要略過）")
    if pending:
        warn("引擎已寫但現行 data.json 還沒有的欄位：" + "／".join(pending) +
             "（下次自動更新後生效；在那之前線上仍是舊值）")
    if not holes and not pending:
        ok(f"charts.spreads 前端讀取的 {len(read_fields)} 個欄位在 data.json 中都存在")

    # 月頻序列（FEDFUNDS、USINFO）本來就落後 30–60 天，只抓真的凍住的殘留
    stale = [f"{k}（{v['asof']}）" for k, v in live.items()
             if isinstance(v, dict) and v.get("asof")
             and (days_ago(v["asof"]) or 0) > 120]
    if stale:
        warn("charts.spreads 這些鍵的 asof 超過 120 天，確認引擎是否真的有在抓："
             + "／".join(sorted(stale)))


# -------------------------------------------------------- 3. 引擎與前端
def check_code(repo, d):
    up = os.path.join(repo, "scripts", "update_data.py")
    if not os.path.isfile(up):
        bad("找不到 scripts/update_data.py")
    else:
        try:
            r = subprocess.run([sys.executable, up, "--selftest"], capture_output=True,
                               text=True, timeout=90, cwd=repo)
            if r.returncode == 0 and "selftest OK" in r.stdout:
                ok("update_data.py --selftest 通過")
            else:
                bad(f"update_data.py --selftest 失敗：{(r.stderr or r.stdout).strip()[-300:]}")
        except Exception as ex:
            warn(f"無法執行 selftest：{ex}")

    idx = os.path.join(repo, "index.html")
    if not os.path.isfile(idx):
        bad("找不到 index.html")
        return
    html = open(idx, encoding="utf-8").read()
    if 'fetch("data.json"' in html or "fetch('data.json'" in html:
        ok("index.html 採 fetch-first 讀取 data.json")
    else:
        bad("index.html 沒有 fetch data.json 的邏輯（會永遠顯示內嵌快照）")
    for fn in ("renderQuad", "renderTriggers", "renderTwV2", "renderTwProse", "renderTempMkt"):
        if fn not in html:
            bad(f"index.html 缺 v2 render 函式 {fn}")

    # index.html 有一句寫死的「N 項指標依三層頻率分組」。它是結構性敘述、不必由引擎生成，
    # 但加減指標時最容易漏改（MAINTENANCE §6.4 的老毛病）——所以把它交給機器對帳。
    mN = re.search(r"(\d+)\s*項指標依三層頻率分組", html)
    real = sum(LAYER_N.values())
    if not mN:
        warn("index.html 找不到「N 項指標依三層頻率分組」這句，無法核對指標項數")
    elif int(mN.group(1)) != real:
        bad(f"index.html 寫「{mN.group(1)} 項指標」，但三層實際共 {real} 項"
            f"（{'＋'.join(f'{k} {v}' for k, v in LAYER_N.items())}）")
    else:
        ok(f"index.html 的「{real} 項指標」與三層項數一致")

    # 象限分界 45／55 在四個地方各有一份：引擎（update_data.py 的 regime 判斷）、
    # 本檔（下方 quadrant 重算）、brief §3.3、前端 renderQuad 的底圖與分隔線。
    # 前三份互相對帳，唯獨前端那份沒人看——改門檻時象限背景不會跟著動，
    # 頁面會把點畫在錯的色塊上（對使用者說謊 → FAIL，比照「N 項指標」那句的定級）。
    if "X(45)" in html and "Y(55)" in html and "45,55,100" in html:
        ok("index.html renderQuad 的 45/55 象限分界與引擎一致（第四份拷貝有對帳）")
    else:
        bad("index.html renderQuad 找不到 45/55 象限分界（X(45)/Y(55)）——"
            "門檻可能已改而前端底圖沒跟上，或 renderQuad 被重構（重構後請同步更新本檢查）")

    # 燈號界 <33／33-67／67-84／≥84 在三個地方各有一份實作：引擎的 zone()、
    # 前端的 zoneOf()，以及 stripHTML() 那條色帶的區段寬度（33/34/17/16 的累積和
    # 就是 33／67／84 三條界）。brief §4.4 自己寫著「沒有機器在比對」——這裡補上。
    # 定級 FAIL：色帶是使用者判讀單一指標冷熱的依據，界線對不上就是在頁面上說謊。
    eng = os.path.join(repo, "scripts", "update_data.py")
    zsrc = open(eng, encoding="utf-8").read() if os.path.isfile(eng) else ""

    def _bounds(txt, pat):
        m = re.search(pat, txt, re.S)
        return [int(x) for x in m.groups()] if m else None

    b_eng = _bounds(zsrc, r"def zone\(s\):.*?<\s*(\d+).*?<\s*(\d+).*?<\s*(\d+)")
    b_web = _bounds(html, r"zoneOf\s*=.*?<\s*(\d+).*?<\s*(\d+).*?<\s*(\d+)")
    mseg = re.search(r'segs = \[\[(\d+),\s*"good"\],\s*\[(\d+),\s*"warn"\],'
                     r'\s*\[(\d+),\s*"serious"\],\s*\[(\d+),\s*"crit"\]\]', html)
    b_strip = seg_total = None
    if mseg:
        w = [int(x) for x in mseg.groups()]
        b_strip = [w[0], w[0] + w[1], w[0] + w[1] + w[2]]
        seg_total = sum(w)
    missing = [n for n, b in (("引擎 zone()", b_eng), ("前端 zoneOf()", b_web),
                              ("前端 stripHTML() 色帶", b_strip)) if b is None]
    if missing:
        warn("燈號界對帳跳過（解不出來）：" + "、".join(missing)
             + "——這幾處被重構過就要同步更新本檢查，不要讓它靜默跳過")
    elif not (b_eng == b_web == b_strip):
        bad(f"燈號界三處不一致：引擎 zone() {b_eng}／前端 zoneOf() {b_web}／"
            f"stripHTML() 色帶推算 {b_strip}——改這組界要三個地方一起改（brief §3.4／§4.4）")
    elif seg_total != 100:
        bad(f"stripHTML() 色帶區段加總 {seg_total}%，不是 100%")
    else:
        ok(f"燈號界三處一致：<{b_eng[0]}／{b_eng[0]}-{b_eng[1]}／{b_eng[1]}-{b_eng[2]}／≥{b_eng[2]}"
           "（引擎 zone()、前端 zoneOf()、stripHTML() 色帶）")

    check_fallback(html, d)
    check_spreads_keys(repo, html, d)

    # JS 語法
    blocks = re.findall(r"<script(?![^>]*application/json)[^>]*>(.*?)</script>", html, re.S)
    js = "\n".join(blocks)
    if not js.strip():
        warn("index.html 找不到可檢查的 <script> 區塊")
        return
    # 用固定檔名（舊版是 /tmp/_bubble_check.js）會在兩個 healthcheck 同時跑時互相蓋掉，
    # 而且寫檔動作若放在 try 外面，磁碟滿或 /tmp 唯讀時會直接把整個健康檢查炸掉。
    # 改用 tempfile 產生唯一檔名，並把寫檔一起包進 try。
    import tempfile
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix="bubble_check_", suffix=".js")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(js)
        r = subprocess.run(["node", "--check", tmp], capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            ok("index.html 的 JS 語法正常（node --check）")
        else:
            bad(f"index.html JS 語法錯誤：{r.stderr.strip()[:300]}")
    except FileNotFoundError:
        warn("環境無 node，略過 JS 語法檢查")
    except Exception as ex:
        warn(f"JS 語法檢查未完成：{ex}")
    finally:
        try:
            if tmp:
                os.remove(tmp)
        except OSError:
            pass

    # idx_hist 的 elec 混到不同尺度 → elec_rel 的 20 期變化變成垃圾，而它會長得像數字。
    # 2026-08-22 實測發生過：舊的子字串退路抓到第三條序列（24,519 vs 正解 2,872）。
    ih = ((d or {}).get("tw") or {}).get("idx_hist") or []
    ev = [float(h["elec"]) for h in ih if isinstance(h.get("elec"), (int, float))]
    if len(ev) >= 2:
        if max(ev) / max(min(ev), 1e-9) > 3:
            bad(f"tw.idx_hist 的 elec 橫跨 {min(ev):.0f}–{max(ev):.0f}，"
                "量級差超過 3 倍——混了兩條不同的指數，elec_rel 會算出垃圾")
        else:
            ok(f"tw.idx_hist 的 elec 尺度一致（{min(ev):.0f}–{max(ev):.0f}，{len(ev)} 筆）")

    mt = os.path.join(repo, "MAINTENANCE.md")
    ok("MAINTENANCE.md 存在") if os.path.isfile(mt) else bad("找不到 MAINTENANCE.md")

    # ---- 拆檔之後的指向鏈 ----
    # §5／§6／§10 於 2026-08-22 搬到 INTERNALS.md，brief 只留指路的殘節。
    # 這道檢查是拆檔的配套：**沒有它，INTERNALS.md 被刪掉或被搬回來，
    # 兩邊都不會有人報錯**——brief 讀起來仍然通順，只是指向一個不存在的地方，
    # 或者同一份內容在兩個檔案裡各留一份然後慢慢分岔。
    itn = os.path.join(repo, "INTERNALS.md")
    if not os.path.isfile(itn):
        bad("找不到 INTERNALS.md，但 AGENT_BRIEF.md 的 §5／§6／§10 指向它")
    else:
        it = open(itn, encoding="utf-8").read()
        missing = [h for h in ("## 5.", "## 6.", "## 10.") if h not in it]
        if missing:
            bad(f"INTERNALS.md 缺少章節 {missing}（brief 的殘節指向它們）")
        else:
            ok("INTERNALS.md 有 §5／§6／§10 三節")
        bt = open(os.path.join(repo, "AGENT_BRIEF.md"), encoding="utf-8").read()
        secs = {}
        for tag, nxt in (("## 5.", "## 6."), ("## 6.", "## 7."), ("## 10.", None)):
            body = bt.split(tag, 1)[-1]
            secs[tag] = body.split(nxt, 1)[0] if nxt else body
        for tag, body in secs.items():
            if "INTERNALS.md" not in body:
                bad(f"AGENT_BRIEF.md 的 {tag} 殘節沒有指向 INTERNALS.md（指向鏈斷了）")
            elif len(body) > 1200:
                bad(f"AGENT_BRIEF.md 的 {tag} 殘節長達 {len(body)} 字元——"
                    "內容被搬回來了？兩個檔案各留一份會慢慢分岔")
        if all("INTERNALS.md" in b and len(b) <= 1200 for b in secs.values()):
            ok("brief 的 §5／§6／§10 殘節都指向 INTERNALS.md 且未回填")


ADOPTION_MAXAGE = 14   # adoption.yml 每週六跑；超過兩週代表至少漏了一輪


def check_adoption(repo):
    """「AI 採用」分頁的資料（展示用，不進分數，MAINTENANCE §6.30）。

    一律只 WARN、不 FAIL：它不影響任何分數，不該擋住泡沫溫度的發布。
    但它也不能安靜地停更——頁面會一直顯示舊數字，而讀者看不出來。
    """
    p = os.path.join(repo, "adoption.json")
    if not os.path.isfile(p):
        warn("adoption.json 不存在（AI 採用分頁會顯示「待資料」）")
        return
    try:
        a = json.load(open(p, encoding="utf-8"))
    except Exception as e:
        warn(f"adoption.json 解析失敗：{e}")
        return
    m = a.get("meta", {})
    try:
        age = (TODAY_TPE - dt.date.fromisoformat(str(m.get("built"))[:10])).days
    except Exception:
        warn(f"adoption.json 的 meta.built 解不出日期：{m.get('built')!r}")
        return
    miss = [k for k in ("btos", "invest", "labor", "demand", "entry") if k not in a]
    if miss:
        warn(f"adoption.json 缺段落（分頁對應區塊顯示待資料）：{miss}")
    if m.get("fail"):
        warn(f"adoption.json 上一輪有段落抓取失敗、沿用舊值：{m['fail']}")
    if age > ADOPTION_MAXAGE:
        warn(f"adoption.json 已 {age} 天沒更新（門檻 {ADOPTION_MAXAGE} 天）——查 adoption-weekly workflow")
    else:
        ok(f"adoption.json {age} 天前更新，段落 {sorted(k for k in a if k != 'meta')}")


MKT_MAXAGE = 6          # 天。每交易日更新，連假 4–5 天是常態
MKT_CREDIT_MAXAGE = 10  # 天。FRED 的 ICE 序列本來就慢一個交易日


def check_mkt(repo, d):
    """軌跡圖的股價對照與市場標記（`mkt`，不計分，brief §4.7、MAINTENANCE §6.34）。

    一律只 WARN：它不影響任何分數，不該擋住泡沫溫度的發布。
    但也不能安靜地停更——股價線會停在舊日期，標記會一直顯示「未亮」。
    """
    m = (d or {}).get("mkt")
    miss = [k for k in ("rows", "hot", "panic", "credit", "stats", "asof") if m and k not in m]
    if miss: warn(f"mkt 缺鍵（頁面對應的部分不會畫）：{miss}")
    if not m:
        warn("data.json 還沒有 mkt（v2.6.0 首次自動更新後才會有）——軌跡圖只畫溫度")
        return
    try:
        age = (TODAY_TPE - dt.date.fromisoformat(m["built"])).days
        last = dt.date.fromisoformat(m["rows"][-1][0]); lag = (TODAY_TPE - last).days
    except Exception as e:
        warn(f"mkt 的日期解不出來：{e}"); return
    if m.get("fail"): warn(f"mkt 上一輪有項目抓取失敗或停更：{m['fail']}")
    if max(age, lag) > MKT_MAXAGE:
        warn(f"mkt 停更：{age} 天前更新、最後收盤 {last}（門檻 {MKT_MAXAGE} 天）")
    ca = (m.get("credit") or {}).get("asof")
    if not ca: warn("mkt 沒有信用背離（FRED 利差還沒抓成功過）")
    elif (days_ago(ca) or 0) > MKT_CREDIT_MAXAGE:
        warn(f"mkt 的利差停在 {ca}（門檻 {MKT_CREDIT_MAXAGE} 天）——信用背離標記不可信")
    # 頁面的成績單是 stats 的拷貝，正本在 backtest/temp_signals.json
    try:
        src = json.load(open(os.path.join(repo, "backtest", "temp_signals.json"), encoding="utf-8"))
        if m.get("stats") != src: warn("mkt.stats 與 backtest/temp_signals.json 不同——下一次自動更新會重灌")
    except Exception as e:
        warn(f"backtest/temp_signals.json 讀不到：{e}")
    bad_d = [r[0] for a, r in zip(m["rows"], m["rows"][1:]) if a[0] >= r[0]]
    if bad_d: warn(f"mkt.rows 日期沒有遞增：{bad_d[:3]}")
    if not (m.get("fail") or max(age, lag) > MKT_MAXAGE or bad_d):
        ok(f"mkt 最後收盤 {last}，{len(m['rows'])} 列；"
           f"過熱={(m.get('hot') or {}).get('on')} 恐慌={(m.get('panic') or {}).get('on')}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo")
    a = ap.parse_args()
    repo = find_repo(a.repo)
    if not repo:
        print("FAIL 找不到 ai-bubble-monitor（用 --repo 指定路徑）")
        sys.exit(2)
    # --repo 打錯字時原本會靜默退回別的候選，看起來像跑成功、其實驗的是另一份工作副本。
    if a.repo and os.path.abspath(repo) != os.path.abspath(os.path.expanduser(a.repo)):
        print(f"WARN --repo 指的 {a.repo} 不是本 repo（缺 data.json 或 index.html），改驗 {repo}")
    print(f"repo: {repo}\n" + "-" * 60)
    d = check_data(repo)
    print("-" * 60)
    check_brief(repo, d)
    print("-" * 60)
    check_code(repo, d)
    print("-" * 60)
    check_adoption(repo)
    print("-" * 60)
    check_mkt(repo, d)
    print("-" * 60)
    print(f"總計  PASS {R['pass']}　WARN {R['warn']}　FAIL {R['fail']}")
    sys.exit(1 if R["fail"] else 0)


if __name__ == "__main__":
    main()

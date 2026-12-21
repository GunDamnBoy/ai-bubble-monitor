#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mac 端抓「擋雲端 IP」的來源，寫 feeds/*.json 並推上 GitHub（MAINTENANCE §6.29、§6.32）。

目前兩份：
- feeds/tw_export.json：關務署海關出口（§6.29，2026-12-02 起）。只在月份或數值改變時才改寫。
- feeds/fred.json：引擎用到的全部 FRED 序列（§6.32，2026-12-21 起）。只在環境變數有 FRED_API_KEY 時才抓（v2.5.4），每天改寫。

為什麼在 Mac 跑：這兩個來源擋 GitHub Actions 的 IP，同一支函式在 Mac 上成功、在 Actions 上失敗。
為什麼 import 引擎：抓取直接用 update_data 的 tw_customs_export_yoy() 與 fred_direct()，保證同一把尺。
引擎那邊一律「先直連、失敗才讀檔」，所以哪天解封了這支停掉也不會有事
（healthcheck 的 feed 年紀 WARN 只在 FRED 真的用到 feed 或有失敗時才報；退場時 feeds/fred.json 留著也無妨）。

用法：  ~/.venvs/bubble/bin/python scripts/fetch_feeds.py            # 抓、寫、推
        ~/.venvs/bubble/bin/python scripts/fetch_feeds.py --no-push  # 只抓、只寫，不碰 git
**`--no-push` 不要在發布器的工作區 ~/Projects/ai-bubble-monitor 跑**：它會留下沒 commit 的 feeds/*.json，
發布器看到就回 exit 4（dirty），每週覆核跟著卡住。要試跑就在另一個 clone 裡跑。
退出碼：0＝全部成功（有更新或無變化）／1＝至少一個來源抓取失敗（成功的照樣寫、照樣推）
        ／2＝git 步驟失敗或不在 main 上

launchd `com.kenny.bubble.twexport` 跑的是 scripts/fetch_tw_export.py，那支現在只是轉呼叫這裡——
plist 不用改、不用重新 load。推送前先 pull --rebase；只提交 feeds/ 底下這兩個檔，不碰工作目錄裡其他改動。
"""
import json, subprocess, sys, time, datetime as dt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_data as U   # noqa: E402

ROOT = U.ROOT
TWX, TWX_REL = ROOT / "feeds" / "tw_export.json", "feeds/tw_export.json"
FRD, FRD_REL = ROOT / "feeds" / "fred.json", "feeds/fred.json"


def git(*args):
    # 發布器每 60 秒在同一個工作區做 git 操作，撞到 index.lock 就等兩秒再試一次。
    for i in range(2):
        r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=120)
        if r.returncode == 0:
            return r.stdout.strip()
        err = (r.stderr or r.stdout).strip()
        if i == 0 and "index.lock" in err:
            time.sleep(2); continue
        raise RuntimeError(f"git {' '.join(args)}：{err[:300]}")


def stamp():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def say(tag, msg):
    print(f"{stamp()} [{tag}] {msg}", flush=True)


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception as e:
        say("WARN", f"{path.name} 讀不了（{e}），當作沒有舊檔")
        return {}


def step_tw_export():
    """回傳 (要寫的內容或 None, 是否失敗)。只算、不寫——兩個來源都抓完才一起落檔，縮短工作區 dirty 的時間。"""
    try:
        month, yoy = U.tw_customs_export_yoy()
    except Exception as e:
        say("FAIL", f"關務署抓取失敗：{e}")
        return None, True
    yoy = round(yoy, 2)
    old = load(TWX)
    if old.get("month") == month and old.get("yoy") == yoy:
        say("OK", f"tw_export 無變化：{month} {yoy:+.1f}%")
        return None, False
    say("OK", f"tw_export 新值：{month} {yoy:+.1f}%")
    return json.dumps({"month": month, "yoy": yoy, "fetched_at": stamp(),
                       "src": "https://opendata.customs.gov.tw/data/6053/csv.csv"},
                      ensure_ascii=False, indent=1) + "\n", False


def step_fred():
    """逐條抓；某條失敗就沿用那條的舊資料與舊抓取時間（引擎靠逐條的 fetched_at 判斷過期）。

    檔案格式：{"written_at", "src", "series": {序列: {"fetched_at": ISO, "obs": [["YYYY-MM-DD", 值], ...]}}}

    **沒有 FRED_API_KEY 就整步跳過**（v2.5.4）：fredgraph.csv 連 Mac 本機也 403，沒金鑰只會每天印九行 FAIL、
    寫不出任何東西。Actions 那邊已經走官方 API，這一層只在 plist 也帶了金鑰時才有意義。
    """
    import os
    if not os.environ.get("FRED_API_KEY", "").strip():
        say("SKIP", "FRED：沒有 FRED_API_KEY，跳過（Actions 走官方 API；要啟用 Mac 端備援就在 plist 的 EnvironmentVariables 加金鑰）")
        return None, False
    series = dict(load(FRD).get("series") or {})
    failed = []
    for sid in U.FRED_SERIES:
        try:
            obs = U.fred_direct(sid, U.FRED_FEED_DAYS)
            series[sid] = {"fetched_at": stamp(), "obs": [[str(d), v] for d, v in obs]}
        except Exception as e:
            failed.append(sid)
            say("FAIL", f"FRED {sid}：{str(e)[:120]}")
        time.sleep(1)   # 一秒一條，不要對 FRED 連發
    if len(failed) == len(U.FRED_SERIES):
        return None, True    # 全掛就不改寫，免得只是把 written_at 往前推
    ok = len(U.FRED_SERIES) - len(failed)
    say("OK", f"FRED {ok}/{len(U.FRED_SERIES)} 條更新" + (f"（沿用舊值：{', '.join(failed)}）" if failed else ""))
    return json.dumps({"written_at": stamp(), "src": "https://fred.stlouisfed.org/graph/fredgraph.csv",
                       "series": series}, ensure_ascii=False, separators=(",", ":")) + "\n", bool(failed)


def rollback(changed):
    """git 步驟失敗時把 feed 檔還原，不要把發布器的工作區留成 dirty（那會讓每週覆核卡在 exit 4）。"""
    for rel in changed:
        try:
            git("checkout", "HEAD", "--", rel)  # 已追蹤的檔：索引與工作區都回到 HEAD（只 checkout -- 會留下已 add 的版本）
        except Exception:
            try: git("rm", "-q", "--cached", "--ignore-unmatch", rel)   # 第一次產生的檔：先退出索引
            except Exception: pass
            try: (ROOT / rel).unlink()          # 再刪掉（Mac 本機刪得掉）
            except Exception: pass
    say("WARN", f"已還原 {', '.join(changed)}，下一次排程重抓")


def main():
    push = "--no-push" not in sys.argv
    if push:
        try:
            if git("rev-parse", "--abbrev-ref", "HEAD") != "main":
                say("SKIP", "repo 不在 main 分支，不寫也不推（避免提交到工作中的分支）")
                return 2
            git("pull", "--rebase", "--autostash", "-q")
        except Exception as e:
            say("FAIL", str(e))
            return 2

    results, any_fail = [], False
    for path, rel, fn in ((TWX, TWX_REL, step_tw_export), (FRD, FRD_REL, step_fred)):
        body, failed = fn()
        any_fail = any_fail or failed
        if body is not None:
            results.append((path, rel, body))
    for path, rel, body in results:
        path.parent.mkdir(exist_ok=True)
        path.write_text(body, encoding="utf-8")
        say("OK", f"已寫入 {rel}")
    changed = [rel for _, rel, _ in results]
    if not push or not changed:
        return 1 if any_fail else 0

    try:
        git("add", *changed)
        git("commit", "-q", "-m", f"feed: {', '.join(Path(c).stem for c in changed)} {dt.date.today()}", "--", *changed)
    except Exception as e:
        say("FAIL", str(e)); rollback(changed)
        return 2
    try:
        for i in range(2):
            try:
                git("push", "-q"); break
            except RuntimeError:
                if i == 1: raise
                git("pull", "--rebase", "--autostash", "-q")
        say("OK", f"已推送 {git('rev-parse', '--short', 'HEAD')}")
    except Exception as e:
        # commit 已經在本地：工作區是乾淨的，下一次排程（或發布器的推送）會把它一起推上去
        say("FAIL", f"{e}（commit 留在本地，下次推送時帶上）")
        return 2
    return 1 if any_fail else 0


if __name__ == "__main__":
    sys.exit(main())

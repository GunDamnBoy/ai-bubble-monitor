#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mac 端抓關務署海關出口，寫 feeds/tw_export.json 並推上 GitHub（MAINTENANCE §6.29）。

為什麼在 Mac 跑：關務署擋 GitHub Actions 的 IP，同一支函式在 Mac 上成功、在 Actions 上失敗。
為什麼 import 引擎：抓取與年增計算直接用 update_data.tw_customs_export_yoy()，保證跟引擎同一把尺。

用法：  ~/.venvs/bubble/bin/python scripts/fetch_tw_export.py            # 抓、寫、推
        ~/.venvs/bubble/bin/python scripts/fetch_tw_export.py --no-push  # 只抓、只寫，不碰 git
退出碼：0＝成功（有更新或無變化）／1＝關務署抓取失敗／2＝git 步驟失敗或不在 main 上

只在月份或數值改變時才寫檔與推送（一個月一次），其餘日子安靜結束。
推送前先 pull --rebase；只提交 feeds/tw_export.json 這一個檔，不碰工作目錄裡其他改動。
"""
import json, subprocess, sys, datetime as dt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_data as U   # noqa: E402

ROOT = U.ROOT
FEED = ROOT / "feeds" / "tw_export.json"
REL = "feeds/tw_export.json"


def git(*args):
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}：{(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout.strip()


def stamp():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def main():
    push = "--no-push" not in sys.argv
    try:
        month, yoy = U.tw_customs_export_yoy()
    except Exception as e:
        print(f"{stamp()} [FAIL] 關務署抓取失敗：{e}", flush=True)
        return 1
    yoy = round(yoy, 2)

    if push:
        try:
            if git("rev-parse", "--abbrev-ref", "HEAD") != "main":
                print(f"{stamp()} [SKIP] repo 不在 main 分支，不寫也不推（避免提交到工作中的分支）", flush=True)
                return 2
            git("pull", "--rebase", "--autostash", "-q")
        except Exception as e:
            print(f"{stamp()} [FAIL] {e}", flush=True)
            return 2

    old = json.loads(FEED.read_text(encoding="utf-8")) if FEED.exists() else {}
    if old.get("month") == month and old.get("yoy") == yoy:
        print(f"{stamp()} [OK] 無變化：{month} {yoy:+.1f}%", flush=True)
        return 0

    FEED.parent.mkdir(exist_ok=True)
    FEED.write_text(json.dumps({"month": month, "yoy": yoy, "fetched_at": stamp(),
                                "src": "https://opendata.customs.gov.tw/data/6053/csv.csv"},
                               ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{stamp()} [OK] 已寫入 {REL}：{month} {yoy:+.1f}%", flush=True)
    if not push:
        return 0

    try:
        git("add", REL)
        git("commit", "-q", "-m", f"feed: tw_export {month}", "--", REL)
        for i in range(2):
            try:
                git("push", "-q"); break
            except RuntimeError:
                if i == 1: raise
                git("pull", "--rebase", "--autostash", "-q")
        print(f"{stamp()} [OK] 已推送 {git('rev-parse', '--short', 'HEAD')}", flush=True)
    except Exception as e:
        print(f"{stamp()} [FAIL] {e}", flush=True)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

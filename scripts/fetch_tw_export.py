#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""舊入口，保留給 launchd `com.kenny.bubble.twexport`（plist 指的是這個檔名）。

2026-12-21（v2.5.2）起 Mac 端除了關務署海關出口，也要替 FRED 寫 feed（MAINTENANCE §6.32），
邏輯搬到 scripts/fetch_feeds.py。這支只轉呼叫，這樣 plist 不用改、不用重新 load。
用法與退出碼見 fetch_feeds.py。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_feeds import main   # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

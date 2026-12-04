#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
巨鲸 BTC 持仓方向监控（Python 版，逻辑等价于网页 monitor.html）

功能对齐原网页：
  1) 轮询 Hyperliquid clearinghouseState，读取每个地址的 BTC 持仓 szi（正=多头，负=空头）
  2) 维护「上次有效方向」记忆：平仓到 0 不覆盖记忆，保证「多->0->空」「空->0->多」也能识别反手
  3) 方向发生 多<->空 翻转时，推送微信（PushPlus / Server酱 二选一），首次建立基线不报警
  4) 推送内容附带 Hyperliquid allMids 的 BTC 实时价（与持仓同源，价格一致）

两种运行模式：
  - 本地常驻：        python monitor.py
  - GitHub Actions：  python monitor.py --once   （每次跑一轮就退出，由 cron 定时拉起）

所有配置都可用环境变量覆盖，方便把密钥放进 GitHub Secrets，不写死在代码里。
"""

import os
import json
import time
import argparse
import requests

# ============ 配置区（可改文件，也可用同名环境变量覆盖）============
# 监控地址：改这里即可，支持任意多个
DEFAULT_ADDRESSES = [
    {"label": "巨鲸 A", "address": "0x7fdafde5cfb5465924316eced2d3715494c517d1"},
    {"label": "巨鲸 B", "address": "0xfc667adba8d4837586078f4fdcdc29804337ca06"},
]
TRACK_COIN = "BTC"          # 只监控 BTC
POLL_INTERVAL = 20          # 常驻模式轮询间隔（秒）；Actions 模式由 cron 控制，本值忽略
STATE_FILE = "state.json"   # 保存「上次方向」的文件；Actions 里靠把它 commit 回仓库实现跨次记忆

# 微信推送：provider 取 "pushplus" 或 "serverchan"，token 填对应的 PushPlus token / Server酱 SendKey
# 强烈建议用环境变量 PUSH_PROVIDER / PUSH_TOKEN，密钥不要写进公开仓库
PUSH_PROVIDER = "pushplus"
PUSH_TOKEN = ""

API = "https://api.hyperliquid.xyz/info"
TIMEOUT = 15


def env(name, default=None):
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def load_config():
    """环境变量优先，其次文件内默认值。"""
    addr_env = env("TRACKED_ADDRESSES")
    if addr_env:
        try:
            addrs = json.loads(addr_env)
            addrs = [a for a in addrs if a.get("address")]
            if addrs:
                DEFAULT_ADDRESSES[:] = addrs
        except Exception as e:
            print("[warn] TRACKED_ADDRESSES 解析失败，用默认地址: %s" % e)

    provider = (env("PUSH_PROVIDER") or PUSH_PROVIDER).strip().lower()
    token = env("PUSH_TOKEN") or PUSH_TOKEN or ""
    state_file = env("STATE_FILE") or STATE_FILE
    interval = int(env("POLL_INTERVAL") or POLL_INTERVAL)
    return provider, token, state_file, interval


def load_state(state_file):
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state_file, state):
    try:
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("[warn] 状态写入失败: %s" % e)


def hl_post(payload):
    """统一封装 Hyperliquid POST 请求，失败返回 None。"""
    try:
        r = requests.post(API, json=payload, timeout=TIMEOUT,
                          headers={"Content-Type": "application/json"})
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print("[warn] Hyperliquid 请求失败 %s: %s" % (payload.get("type"), e))
        return None


def get_btc_price():
    """allMids 取 BTC 实时中间价，失败返回 None。"""
    data = hl_post({"type": "allMids"})
    if data and data.get("BTC"):
        try:
            return float(data["BTC"])
        except Exception:
            return None
    return None


def get_position(addr):
    """返回该地址的 BTC 持仓 position 字典，无持仓/失败返回 None。"""
    data = hl_post({"type": "clearinghouseState", "user": addr})
    if not data:
        return None
    for x in (data.get("assetPositions") or []):
        pos = x.get("position")
        if pos and pos.get("coin") == TRACK_COIN:
            return pos
    return None


def push_wechat(provider, token, title, content):
    if not token:
        print("[info] 未配置 PUSH_TOKEN，跳过微信推送")
        return False
    try:
        if provider == "serverchan":
            url = "https://sctapi.ftqq.com/%s.send" % token
            r = requests.get(url, params={"title": title, "desp": content}, timeout=TIMEOUT)
        else:  # pushplus
            url = "https://www.pushplus.plus/send"
            r = requests.get(url, params={
                "token": token, "title": title, "content": content,
                "template": "txt", "channel": "wechat"}, timeout=TIMEOUT)
        print("[push] %s 返回: %s" % (provider, r.text[:200]))
        return True
    except Exception as e:
        print("[warn] 微信推送失败: %s" % e)
        return False


def run_once(provider, token, state_file):
    """执行一轮监控。返回本轮结束后状态是否变化。"""
    state = load_state(state_file)        # {address: 'long'/'short'}
    changed = False

    price = get_btc_price()
    price_txt = "$%s" % format(price, ",.2f") if price is not None else "获取失败"
    print("[%s] BTC 现价: %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), price_txt))

    for item in DEFAULT_ADDRESSES:
        addr = item["address"]
        label = item.get("label") or addr[:8]
        pos = get_position(addr)
        sz = float(pos["szi"]) if pos else 0.0

        cur_dir = "long" if sz > 0 else "short" if sz < 0 else None
        prev_dir = state.get(addr)

        # 方向翻转（多<->空）才报警；首次建基线(prev_dir 为空)不报
        if cur_dir and prev_dir and cur_dir != prev_dir:
            entry = float(pos.get("entryPx", 0)) if pos else 0
            dir_txt = "空头 转为 多头" if cur_dir == "long" else "多头 转为 空头"
            title = "巨鲸方向改变警报"
            content = (
                "%s BTC 持仓方向改变：%s\n" % (label, dir_txt) +
                "当前数量：%.4f BTC\n" % abs(sz) +
                "开仓均价：$%s\n" % format(entry, ",.2f") +
                "BTC 现价：%s\n" % price_txt +
                "地址：%s\n" % addr +
                "时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S")
            )
            print("[ALERT] %s" % content)
            push_wechat(provider, token, title, content)

        # 只记住「有仓」时的方向；平仓归零不覆盖，保证反向开仓能被识别
        if cur_dir and state.get(addr) != cur_dir:
            state[addr] = cur_dir
            changed = True

    if changed:
        save_state(state_file, state)
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="只跑一轮后退出（GitHub Actions 模式）")
    args = ap.parse_args()

    provider, token, state_file, interval = load_config()

    if not token:
        print("[warn] PUSH_TOKEN 为空，将只打印不推送。请配置环境变量 PUSH_TOKEN 或在脚本里填写。")
    print("[init] provider=%s | 监控地址 %d 个 | state=%s" % (provider, len(DEFAULT_ADDRESSES), state_file))

    if args.once:
        run_once(provider, token, state_file)
        return

    print("[init] 常驻模式，每 %ds 轮询一次，Ctrl+C 退出" % interval)
    while True:
        try:
            run_once(provider, token, state_file)
        except KeyboardInterrupt:
            print("[exit] 手动停止")
            break
        except Exception as e:
            print("[error] 本轮异常，稍后重试: %s" % e)
        time.sleep(interval)


if __name__ == "__main__":
    main()

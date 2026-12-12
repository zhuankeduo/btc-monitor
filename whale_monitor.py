#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""巨鲸 BTC 持仓监控 - GitHub Actions 版（Server酱推送）"""
import os
import json
import requests
from datetime import datetime

# ===== 配置区 =====
# 从 GitHub Secrets 读取 SendKey（不再写死在代码里）
SERVERCHAN_SENDKEY = os.environ.get("SERVERCHAN_SENDKEY", "")
SERVERCHAN_URL = f"https://sctapi.ftqq.com/{SERVERCHAN_SENDKEY}.send"

# 要监控的巨鲸地址
WATCH_ADDRESSES = [
    "0x7fdafde5cfb5465924316eced2d3715494c517d1",  # 巨鲸 A
    "0xfc667adba8d4837586078f4fdcdc29804337ca06",  # 巨鲸 B
    "0xecb63caa47c7c4e77f60f1ce858cf28dc2b82b00",  # 巨鲸 C
]

HYPERLIQUID_API = "https://api.hyperliquid.xyz/info"
STATE_FILE = "whale_state.json"


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def get_btc_price():
    """获取 BTC 现价"""
    try:
        r = requests.post(
            HYPERLIQUID_API,
            json={"type": "allMids"},
            timeout=15
        )
        data = r.json()
        price = data.get("BTC") or data.get("BTC:USDC")
        return float(price) if price else None
    except Exception as e:
        print(f"❌ 获取价格失败: {e}")
        return None


def get_position(address):
    """获取指定地址的 BTC 持仓"""
    try:
        r = requests.post(
            HYPERLIQUID_API,
            json={"type": "clearinghouseState", "user": address},
            timeout=15
        )
        data = r.json()
        positions = data.get("assetPositions", [])
        for pos in positions:
            detail = pos.get("position", {})
            if detail.get("coin") == "BTC":
                return {
                    "size": float(detail.get("szi", 0)),
                    "entry_price": float(detail.get("entryPx", 0)),
                    "unrealized_pnl": float(detail.get("unrealizedPnl", 0)),
                }
        return {"size": 0, "entry_price": 0, "unrealized_pnl": 0}
    except Exception as e:
        print(f"❌ 获取持仓失败 {address}: {e}")
        return None


def send_wechat(title, desp):
    """推送到微信（Server酱）"""
    if not SERVERCHAN_SENDKEY:
        print("⚠️ 未配置 SERVERCHAN_SENDKEY，跳过推送")
        return False
    try:
        payload = {"title": title, "desp": desp}
        r = requests.post(SERVERCHAN_URL, json=payload, timeout=30)
        res = r.json()
        if res.get("code") == 0:
            print("✅ 微信推送成功")
            return True
        else:
            print(f"❌ 推送失败: {res}")
            return False
    except Exception as e:
        print(f"❌ 推送异常: {e}")
        return False


def main():
    print(f"🚀 开始监控 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    price = get_btc_price()
    if price:
        print(f"💰 BTC 现价: ${price:,.2f}")
    else:
        price = 0

    state = load_state()
    alerts = []

    for addr in WATCH_ADDRESSES:
        pos = get_position(addr)
        if not pos:
            continue

        short_addr = addr[:8] + "..." + addr[-6:]
        old_size = state.get(addr, {}).get("size", 0)
        new_size = pos["size"]

        print(f"📊 {short_addr} 持仓: {new_size:.4f} BTC")

        # 判断是否发生翻转（多空转换）或新开仓
        if old_size != 0 and new_size != 0:
            if (old_size > 0 and new_size < 0) or (old_size < 0 and new_size > 0):
                direction = "做多 📈" if new_size > 0 else "做空 📉"
                old_dir = "多" if old_size > 0 else "空"
                alerts.append(
                    f"### 🚨 巨鲸翻转警报\n\n"
                    f"**地址**: `{short_addr}`\n\n"
                    f"**方向**: 从{old_dir}转为 **{direction}**\n\n"
                    f"**仓位**: {abs(new_size):.4f} BTC\n\n"
                    f"**BTC 现价**: ${price:,.2f}"
                )
        elif old_size == 0 and new_size != 0:
            direction = "做多 📈" if new_size > 0 else "做空 📉"
            alerts.append(
                f"### 🆕 巨鲸开仓警报\n\n"
                f"**地址**: `{short_addr}`\n\n"
                f"**方向**: **{direction}**\n\n"
                f"**仓位**: {abs(new_size):.4f} BTC\n\n"
                f"**BTC 现价**: ${price:,.2f}"
            )

        # 更新状态
        state[addr] = {"size": new_size, "time": datetime.now().isoformat()}

    # 推送警报
    if alerts:
        for alert in alerts:
            send_wechat("🐋 巨鲸异动", alert)
    else:
        print("✅ 无异动")

    save_state(state)
    print("🏁 监控完成")


if __name__ == "__main__":
    main()

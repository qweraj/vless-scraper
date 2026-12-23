#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import requests
from bs4 import BeautifulSoup
import re
from datetime import datetime, timezone
import os
import sys

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

def send_telegram(message: str):
    """发送 Telegram 消息"""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        print("未配置 TELEGRAM_BOT_TOKEN 或 TELEGRAM_CHAT_ID，跳过推送")
        return

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        if resp.status_code == 200:
            print("Telegram 推送成功")
        else:
            print(f"Telegram 推送失败: {resp.text}")
    except Exception as e:
        print(f"Telegram 推送异常: {e}")

def extract_vless_from_page(url: str) -> list[str]:
    """从列表页提取所有 vless:// 链接"""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        links = set()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.startswith("vless://"):
                links.add(href)

        # 正则兜底
        text_links = re.findall(r'vless://[^\s"\'<>]+', resp.text)
        for link in text_links:
            links.add(link)

        return sorted(links)
    except Exception as e:
        print(f"[错误] 抓取 {url} 失败: {e}")
        return []

def main():
    pages = {
        "usa": "https://outlinekeys.com/vless-usa/",
        # 需要其他国家可以继续加
        # "canada": "https://outlinekeys.com/vless-canada/",
        # "singapore": "https://outlinekeys.com/vless-singapore/",
    }

    os.makedirs("output", exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    results = {}
    all_nodes = []
    success = True

    for name, url in pages.items():
        print(f"正在抓取 {name} ...")
        nodes = extract_vless_from_page(url)
        results[name] = len(nodes)
        print(f"  → 找到 {len(nodes)} 个节点")

        if len(nodes) == 0:
            success = False

        filename = f"output/{name}_vless.txt"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(f"# Updated: {now}\n")
            f.write(f"# Source: {url}\n")
            f.write(f"# Count: {len(nodes)}\n\n")
            for node in nodes:
                f.write(node + "\n")

        all_nodes.extend(nodes)

    unique_nodes = sorted(set(all_nodes))
    with open("output/all_vless.txt", "w", encoding="utf-8") as f:
        f.write(f"# Updated: {now}\n")
        f.write(f"# Total unique nodes: {len(unique_nodes)}\n\n")
        for node in unique_nodes:
            f.write(node + "\n")

    print(f"\n完成！共保存 {len(unique_nodes)} 个去重节点")

    # ========== 构建 Telegram 消息 ==========
    status_emoji = "✅" if success and len(unique_nodes) > 0 else "⚠️"
    message = f"""{status_emoji} <b>VLESS 节点抓取完成</b>

🕒 时间：{now}
📦 总节点数：<b>{len(unique_nodes)}</b>

"""
    for name, count in results.items():
        message += f"• {name.upper()}: {count} 个\n"

    message += f"\n🔗 仓库：https://github.com/{os.getenv('GITHUB_REPOSITORY', 'your-repo')}"

    send_telegram(message)

    if not success or len(unique_nodes) == 0:
        sys.exit(1)  # 让 Action 标记为失败

if __name__ == "__main__":
    main()

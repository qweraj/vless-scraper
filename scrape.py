#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import requests
from bs4 import BeautifulSoup
import re
from datetime import datetime, timezone
import os

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

def extract_vless_from_page(url: str) -> list[str]:
    """从列表页提取所有 vless:// 链接"""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        links = set()
        # 匹配页面中所有 vless:// 开头的链接
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.startswith("vless://"):
                links.add(href)

        # 也从文本中正则匹配（保险）
        text_links = re.findall(r'vless://[^\s"\'<>]+', resp.text)
        for link in text_links:
            links.add(link)

        return sorted(links)
    except Exception as e:
        print(f"[错误] 抓取 {url} 失败: {e}")
        return []

def main():
    # 可以扩展更多国家
    pages = {
        "usa": "https://outlinekeys.com/vless-usa/",
        # "canada": "https://outlinekeys.com/vless-canada/",
        # "all": "https://outlinekeys.com/protocols/vless/",
    }

    os.makedirs("output", exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    all_nodes = []

    for name, url in pages.items():
        print(f"正在抓取 {name} ...")
        nodes = extract_vless_from_page(url)
        print(f"  → 找到 {len(nodes)} 个节点")

        # 保存单独国家文件
        filename = f"output/{name}_vless.txt"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(f"# Updated: {now}\n")
            f.write(f"# Source: {url}\n")
            f.write(f"# Count: {len(nodes)}\n\n")
            for node in nodes:
                f.write(node + "\n")

        all_nodes.extend(nodes)

    # 去重后保存总文件
    unique_nodes = sorted(set(all_nodes))
    with open("output/all_vless.txt", "w", encoding="utf-8") as f:
        f.write(f"# Updated: {now}\n")
        f.write(f"# Total unique nodes: {len(unique_nodes)}\n\n")
        for node in unique_nodes:
            f.write(node + "\n")

    print(f"\n完成！共保存 {len(unique_nodes)} 个去重节点")

if __name__ == "__main__":
    main()
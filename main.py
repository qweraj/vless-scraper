import os
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import quote
from typing import List, Dict, Any

# ================= 配置区 =================
TARGET_URL = "https://outlinekeys.com/country/usa/"
MIN_SPEED_MBPS = 20.0
COUNTRY_NAME = "USA"  # 命名前缀，可根据需要修改

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
# ==========================================

def fetch_page() -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    }
    # 如果遇到 403 Forbidden，请 pip install curl_cffi 并使用 from curl_cffi import requests
    response = requests.get(TARGET_URL, headers=headers, timeout=15)
    response.raise_for_status()
    return response.text

def parse_nodes(html: str) -> List[Dict[str, Any]]:
    soup = BeautifulSoup(html, 'html.parser')
    nodes = []
    
    # 查找所有包含 VLESS 关键字的文本节点
    for element in soup.find_all(string=re.compile(r'VLESS', re.IGNORECASE)):
        # 向上查找包含完整信息的容器 (通常是 div, article 或 li)
        container = element.parent
        for _ in range(5):
            if container.name in ['div', 'article', 'section', 'li', 'tr']:
                break
            if container.parent:
                container = container.parent
            else:
                break
                
        text_content = container.get_text(separator=' ', strip=True)
        
        # 匹配延迟 (如 "144 ms") 和 速度 (如 "28.1 Mbit/s")
        latency_match = re.search(r'(\d+)\s*ms', text_content, re.IGNORECASE)
        speed_match = re.search(r'([\d\.]+)\s*Mbit/s', text_content, re.IGNORECASE)
        
        if latency_match and speed_match:
            latency = int(latency_match.group(1))
            speed = float(speed_match.group(1))
            
            if speed >= MIN_SPEED_MBPS:
                vless_link = None
                
                # 策略 1: 检查 <a> 标签的 href
                link_elem = container.find('a', href=re.compile(r'^vless://', re.IGNORECASE))
                if link_elem:
                    vless_link = link_elem['href']
                
                # 策略 2: 检查常见的 data 属性 (如一键复制按钮)
                if not vless_link:
                    for tag in container.find_all(True):
                        for attr in ['data-clipboard-text', 'data-link', 'data-vless', 'data-url', 'data-config']:
                            if attr in tag.attrs and str(tag.attrs[attr]).lower().startswith('vless://'):
                                vless_link = tag.attrs[attr]
                                break
                        if vless_link:
                            break
                            
                # 策略 3: 直接在容器 HTML 源码中正则匹配
                if not vless_link:
                    matches = re.findall(r'vless://[^\s"\'<>]+', str(container), re.IGNORECASE)
                    if matches:
                        vless_link = matches[0]
                        
                if vless_link:
                    nodes.append({
                        'latency': latency,
                        'speed': speed,
                        'link': vless_link.strip()
                    })
                    
    # 去重
    unique_nodes = {node['link']: node for node in nodes}.values()
    return list(unique_nodes)

def rename_node(vless_link: str, country: str, latency: int, speed: float) -> str:
    try:
        # 分离原有的 remark (如果有)
        if '#' in vless_link:
            base_link, _ = vless_link.rsplit('#', 1)
        else:
            base_link = vless_link
            
        # 格式化新命名: 国家-延时-速度
        new_remark = f"{country}-{latency}ms-{speed}Mbps"
        new_remark_encoded = quote(new_remark)
        
        return f"{base_link}#{new_remark_encoded}"
    except Exception as e:
        print(f"Error parsing link: {e}")
        return vless_link

def send_to_telegram(nodes: List[Dict[str, Any]]):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("❌ Telegram 凭据未设置，请检查 GitHub Secrets。")
        return
        
    if not nodes:
        print(f"⚠️ 未找到速度大于 {MIN_SPEED_MBPS} Mbit/s 的节点。")
        return

    # 按速度降序排序
    nodes.sort(key=lambda x: x['speed'], reverse=True)
    
    # 限制推送数量，避免超过 Telegram 单条消息 4096 字符限制
    max_push = 10
    nodes_to_push = nodes[:max_push]

    message = f"🔥 发现 {len(nodes)} 个高质量 VLESS 节点 (速度 > {MIN_SPEED_MBPS} Mbit/s)\n"
    message += f"🏆 推送前 {len(nodes_to_push)} 个最佳节点 (点击代码块可一键复制):\n\n"
    
    for i, node in enumerate(nodes_to_push, 1):
        new_link = rename_node(node['link'], COUNTRY_NAME, node['latency'], node['speed'])
        message += f"{i}. \n`{new_link}`\n\n"
        
    if len(nodes) > max_push:
        message += f"ℹ️ ... 还有 {len(nodes) - max_push} 个达标节点未显示。"

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True
    }
    
    response = requests.post(url, json=payload)
    if response.status_code == 200:
        print("✅ 成功推送到 Telegram!")
    else:
        print(f"❌ 推送失败: {response.text}")

def main():
    print(f"🌐 正在获取页面: {TARGET_URL}")
    try:
        html = fetch_page()
        print("🔍 正在解析节点...")
        nodes = parse_nodes(html)
        print(f"📊 找到 {len(nodes)} 个符合条件的节点。")
        send_to_telegram(nodes)
    except Exception as e:
        print(f"❌ 运行出错: {e}")

if __name__ == "__main__":
    main()

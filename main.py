import os
import re
import html
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse, urlunparse, quote

# ================= 配置区 =================
TARGET_URL = "https://outlinekeys.com/country/usa/"
MIN_SPEED_MBPS = 20.0
COUNTRY_NAME = "USA"
OUTPUT_FILE = "subscription.txt"

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
# ==========================================

def fetch_page() -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    response = requests.get(TARGET_URL, headers=headers, timeout=15)
    response.raise_for_status()
    return response.text

def parse_nodes(page_html: str) -> list:
    soup = BeautifulSoup(page_html, 'html.parser')
    nodes = []
    seen_links = set()
    
    # 🌟 核心改进：直接收集页面上所有可能包含 vless 链接的元素
    candidate_elements = []
    
    # 1. 收集 <a> 标签中 href 以 vless:// 开头的元素
    for a_tag in soup.find_all('a', href=re.compile(r'^vless://', re.IGNORECASE)):
        candidate_elements.append((a_tag, a_tag['href']))
        
    # 2. 收集所有带有 data-* 属性且值以 vless:// 开头的元素 (常见于"点击复制"按钮)
    for tag in soup.find_all(True):
        for attr_name, attr_value in tag.attrs.items():
            if attr_name.startswith('data-') and isinstance(attr_value, str) and attr_value.lower().startswith('vless://'):
                candidate_elements.append((tag, attr_value))
                break # 当前标签找到一个匹配属性即可，跳出内层循环
                
    for elem, raw_link in candidate_elements:
        # 反转义 HTML 实体 (彻底修复 &amp; 问题)
        clean_link = html.unescape(raw_link).strip()
        
        # 去重
        if clean_link in seen_links:
            continue
        seen_links.add(clean_link)
        
        # 向上查找包含该链接的 UI 卡片容器 (最多向上追溯 8 层)
        container = elem
        for _ in range(8):
            if container.name in ['div', 'article', 'section', 'li', 'tr', 'td']:
                text_content = container.get_text(separator=' ', strip=True)
                
                # 验证是否为 VLESS 协议 (使用单词边界避免误匹配)
                if re.search(r'\bVLESS\b', text_content, re.IGNORECASE):
                    speed_match = re.search(r'([\d\.]+)\s*Mbit/s', text_content, re.IGNORECASE)
                    latency_match = re.search(r'(\d+)\s*ms', text_content, re.IGNORECASE)
                    
                    if speed_match and latency_match:
                        speed = float(speed_match.group(1))
                        latency = int(latency_match.group(1))
                        
                        if speed >= MIN_SPEED_MBPS:
                            nodes.append({
                                'latency': latency,
                                'speed': speed,
                                'link': clean_link
                            })
                            
                    # 无论是否满足速度要求，只要找到了对应的卡片容器，就停止向上查找
                    # 这能有效避免重复匹配到更外层的父级容器
                    break 
                    
            if container.parent:
                container = container.parent
            else:
                break
                
    return nodes

def rename_node(vless_link: str, country: str, latency: int, speed: float) -> str:
    try:
        parsed = urlparse(vless_link)
        new_remark = f"{country}-{latency}ms-{speed}Mbps"
        new_fragment = quote(new_remark, safe='')
        new_parsed = parsed._replace(fragment=new_fragment)
        return urlunparse(new_parsed)
    except Exception as e:
        print(f"⚠️ 解析链接失败: {e}")
        return vless_link

def send_to_telegram(count: int):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ Telegram 凭据未设置，跳过推送。")
        return
        
    message = f"✅ **VLESS 节点抓取任务完成**\n\n"
    message += f"📊 本次共获取并保存了 **{count}** 个\n"
    message += f"🚀 速度 > {MIN_SPEED_MBPS} Mbit/s 的优质节点。\n\n"
    message += f"📁 文件已自动更新至仓库的 `{OUTPUT_FILE}`，可直接用于订阅。"

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "Markdown"
    }
    
    response = requests.post(url, json=payload)
    if response.status_code == 200:
        print("✅ 成功推送到 Telegram!")
    else:
        print(f"❌ 推送失败: {response.text}")

def main():
    print(f"🌐 正在获取页面: {TARGET_URL}")
    try:
        page_html = fetch_page()
        print("🔍 正在解析节点...")
        nodes = parse_nodes(page_html)
        print(f"📊 找到 {len(nodes)} 个符合条件的节点。")
        
        final_links = []
        for node in nodes:
            renamed_link = rename_node(node['link'], COUNTRY_NAME, node['latency'], node['speed'])
            final_links.append(renamed_link)
            
        with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
            f.write('\n'.join(final_links))
        print(f"💾 已成功保存至 {OUTPUT_FILE}")
        
        send_to_telegram(len(nodes))
        
    except Exception as e:
        print(f"❌ 运行出错: {e}")
        raise e

if __name__ == "__main__":
    main()

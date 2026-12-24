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

# 🌟 修复：将参数名从 html 改为 page_html，避免与内置 html 模块冲突
def parse_nodes(page_html: str) -> list:
    soup = BeautifulSoup(page_html, 'html.parser')
    nodes = []
    
    # 查找所有包含 VLESS 关键字的文本节点
    for element in soup.find_all(string=re.compile(r'VLESS', re.IGNORECASE)):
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
                
                # 策略 2: 检查常见的 data 属性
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
                    # 🌟 核心修复：反转义 HTML 实体 (将 &amp; 还原为 &)
                    # 现在 html 指向的是正确的内置模块，而不是字符串参数
                    clean_link = html.unescape(vless_link).strip()
                    if clean_link.lower().startswith('vless://'):
                        nodes.append({
                            'latency': latency,
                            'speed': speed,
                            'link': clean_link
                        })
                        
    # 去重 (基于清理后的链接)
    unique_nodes = {node['link']: node for node in nodes}.values()
    return list(unique_nodes)

def rename_node(vless_link: str, country: str, latency: int, speed: float) -> str:
    try:
        parsed = urlparse(vless_link)
        # 格式化新命名: 国家-延时-速度
        new_remark = f"{country}-{latency}ms-{speed}Mbps"
        # URL 编码备注，确保特殊字符安全
        new_fragment = quote(new_remark, safe='')
        
        # 替换原有的 fragment (备注) 并重新组合 URL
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
        
        # 处理并重命名节点
        final_links = []
        for node in nodes:
            renamed_link = rename_node(node['link'], COUNTRY_NAME, node['latency'], node['speed'])
            final_links.append(renamed_link)
            
        # 保存到文件 (供 GitHub 订阅使用)
        with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
            f.write('\n'.join(final_links))
        print(f"💾 已成功保存至 {OUTPUT_FILE}")
        
        # Telegram 仅推送统计数量
        send_to_telegram(len(nodes))
        
    except Exception as e:
        print(f"❌ 运行出错: {e}")
        raise e

if __name__ == "__main__":
    main()

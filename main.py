import os
import re
import html
import ssl
import asyncio
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse, urlunparse, quote, parse_qs

# ================= 配置区 =================
TARGET_URL = "https://outlinekeys.com/country/usa/"
MIN_SPEED_MBPS = 20.0
# 🌟 修改：将国家名称改为中文
COUNTRY_NAME = "美国" 
OUTPUT_FILE = "subscription.txt"
TEST_TIMEOUT = 3  # 单个节点连通性测试超时时间（秒）
MAX_CONCURRENT_TESTS = 20  # 最大并发测试数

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
    
    candidate_elements = []
    for a_tag in soup.find_all('a', href=re.compile(r'^vless://', re.IGNORECASE)):
        candidate_elements.append((a_tag, a_tag['href']))
        
    for tag in soup.find_all(True):
        for attr_name, attr_value in tag.attrs.items():
            if attr_name.startswith('data-') and isinstance(attr_value, str) and attr_value.lower().startswith('vless://'):
                candidate_elements.append((tag, attr_value))
                break
                
    for elem, raw_link in candidate_elements:
        clean_link = html.unescape(raw_link).strip()
        if clean_link in seen_links:
            continue
        seen_links.add(clean_link)
        
        container = elem
        for _ in range(8):
            if container.name in ['div', 'article', 'section', 'li', 'tr', 'td']:
                text_content = container.get_text(separator=' ', strip=True)
                if re.search(r'\bVLESS\b', text_content, re.IGNORECASE):
                    speed_match = re.search(r'([\d\.]+)\s*Mbit/s', text_content, re.IGNORECASE)
                    latency_match = re.search(r'(\d+)\s*ms', text_content, re.IGNORECASE)
                    
                    if speed_match and latency_match:
                        speed = float(speed_match.group(1))
                        latency = int(latency_match.group(1))
                        if speed >= MIN_SPEED_MBPS:
                            nodes.append({'latency': latency, 'speed': speed, 'link': clean_link})
                    break 
            if container.parent:
                container = container.parent
            else:
                break
    return nodes

async def test_connectivity(vless_url: str) -> bool:
    try:
        parsed = urlparse(vless_url)
        address = parsed.hostname
        port = parsed.port or 443
        query = parse_qs(parsed.query)
        security = query.get('security', ['tls'])[0]
        sni = query.get('sni', [address])[0]
        
        if security in ['tls', 'reality']:
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(address, port, ssl=context, server_hostname=sni),
                timeout=TEST_TIMEOUT
            )
        else:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(address, port),
                timeout=TEST_TIMEOUT
            )
        
        writer.close()
        await writer.wait_closed()
        return True
    except Exception:
        return False

async def filter_alive_nodes(nodes: list) -> list:
    print(f"🔍 开始对 {len(nodes)} 个节点进行并发连通性测试 (超时 {TEST_TIMEOUT}s)...")
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_TESTS)
    
    async def bounded_test(node):
        async with semaphore:
            is_alive = await test_connectivity(node['link'])
            return node if is_alive else None

    tasks = [bounded_test(node) for node in nodes]
    results = await asyncio.gather(*tasks)
    
    alive_nodes = [node for node in results if node is not None]
    print(f"✅ 连通性测试完成！存活节点: {len(alive_nodes)} / {len(nodes)}")
    return alive_nodes

# 🌟 修改：重命名函数，使用 index 替代 latency 和 speed
def rename_node(vless_link: str, country: str, index: int) -> str:
    try:
        parsed = urlparse(vless_link)
        # 🌟 核心修改：格式化为 "国家-序号" (例如: 美国-01)
        # :02d 表示至少两位数，不足补零 (01, 02 ... 10, 11)
        new_remark = f"{country}-{index:02d}"
        new_fragment = quote(new_remark, safe='')
        new_parsed = parsed._replace(fragment=new_fragment)
        return urlunparse(new_parsed)
    except Exception as e:
        print(f"⚠️ 解析链接失败: {e}")
        return vless_link

def send_to_telegram(total_found: int, alive_count: int):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ Telegram 凭据未设置，跳过推送。")
        return
        
    message = f"✅ **VLESS 节点抓取与测活完成**\n\n"
    message += f"📊 页面共找到: **{total_found}** 个 (速度 > {MIN_SPEED_MBPS} Mbit/s)\n"
    message += f"💓 连通性测试后存活: **{alive_count}** 个\n\n"
    message += f"📁 有效节点已自动更新至仓库的 `{OUTPUT_FILE}`，可直接订阅使用。"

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
        print(f"📊 初步筛选出 {len(nodes)} 个符合速度要求的节点。")
        
        if not nodes:
            print("⚠️ 未找到符合条件的节点，任务结束。")
            send_to_telegram(0, 0)
            return

        alive_nodes = asyncio.run(filter_alive_nodes(nodes))
        
        final_links = []
        # 🌟 修改：使用 enumerate 获取序号，从 1 开始
        for i, node in enumerate(alive_nodes, start=1):
            renamed_link = rename_node(node['link'], COUNTRY_NAME, i)
            final_links.append(renamed_link)
            
        with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
            f.write('\n'.join(final_links))
        print(f"💾 已成功将 {len(final_links)} 个有效节点保存至 {OUTPUT_FILE}")
        
        send_to_telegram(len(nodes), len(alive_nodes))
        
    except Exception as e:
        print(f"❌ 运行出错: {e}")
        raise e

if __name__ == "__main__":
    main()

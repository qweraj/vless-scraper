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
COUNTRY_NAME = "美国"
OUTPUT_FILE = "subscription.txt"
CLASH_CONFIG_FILE = "Outlines.yaml"
TEST_TIMEOUT = 3
MAX_CONCURRENT_TESTS = 20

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

def rename_node(vless_link: str, country: str, index: int) -> str:
    try:
        parsed = urlparse(vless_link)
        new_remark = f"{country}-{index:02d}"
        new_fragment = quote(new_remark, safe='')
        new_parsed = parsed._replace(fragment=new_fragment)
        return urlunparse(new_parsed)
    except Exception as e:
        print(f"⚠️ 解析链接失败: {e}")
        return vless_link

# 🌟 新增：自动生成 Clash 配置文件
def generate_clash_config(subscription_url: str) -> str:
    return f"""# ==========================================
# Clash 配置文件 - 由 GitHub Action 自动生成
# 节点订阅源: {subscription_url}
# ==========================================

mixed-port: 7890
allow-lan: false
mode: rule
log-level: info
unified-delay: true
geodata-mode: true
tcp-concurrent: true
external-controller: 127.0.0.1:9090

find-process-mode: strict

profile:
  store-selected: true
  store-fake-ip: true

sniffer:
  enable: true
  sniff:
    TLS:
      ports: [443, 8443]
    HTTP:
      ports: [80, 8080-8880]
      override-destination: true

dns:
  enable: true
  listen: 0.0.0.0:1053
  ipv6: false
  enhanced-mode: fake-ip
  fake-ip-range: 198.18.0.1/16
  default-nameserver:
    - 223.5.5.5
    - 119.29.29.29
  nameserver:
    - https://dns.alidns.com/dns-query
    - https://doh.pub/dns-query
  fallback:
    - https://dns.cloudflare.com/dns-query
    - https://dns.google/dns-query
  fallback-filter:
    geoip: true
    ipcidr:
      - 240.0.0.0/4

# 🌟 核心：使用 proxy-providers 自动拉取节点
proxy-providers:
  my_nodes:
    type: http
    url: "{subscription_url}"
    interval: 3600
    path: ./proxy_providers/my_nodes.yaml
    health-check:
      enable: true
      interval: 600
      url: http://www.gstatic.com/generate_204

proxy-groups:
  - name: "🚀 节点选择"
    type: select
    proxies:
      - ♻️ 自动选择
      - ⚖️ 负载均衡
      - 🇺🇸 美国节点
      - DIRECT
    use:
      - my_nodes

  - name: "♻️ 自动选择"
    type: url-test
    include: ".*"
    use:
      - my_nodes
    url: http://www.gstatic.com/generate_204
    interval: 300
    tolerance: 50

  - name: "🇺🇸 美国节点"
    type: select
    include: ".*"
    use:
      - my_nodes

  - name: "⚖️ 负载均衡"
    type: load-balance
    strategy: consistent-hashing
    include: ".*"
    use:
      - my_nodes
    url: http://www.gstatic.com/generate_204
    interval: 300

  - name: "🛑 广告拦截"
    type: select
    proxies:
      - REJECT
      - DIRECT
      - 🚀 节点选择

  - name: "🧹 软件净化"
    type: select
    proxies:
      - REJECT
      - DIRECT
      - 🚀 节点选择

  - name: "🌍 国外代理"
    type: select
    proxies:
      - 🚀 节点选择
      - ♻️ 自动选择
      - DIRECT
    use:
      - my_nodes

  - name: "🎯 国内直连"
    type: select
    proxies:
      - DIRECT
      - 🚀 节点选择

  - name: "🐟 漏网之鱼"
    type: select
    proxies:
      - 🚀 节点选择
      - DIRECT

rules:
  # 1. 广告拦截 (REJECT)
  - DOMAIN-SUFFIX,ad.com,🛑 广告拦截
  - DOMAIN-KEYWORD,admarvel,🛑 广告拦截
  - DOMAIN-KEYWORD,admaster,🛑 广告拦截
  - DOMAIN-KEYWORD,adsage,🛑 广告拦截
  - DOMAIN-KEYWORD,adwords,🛑 广告拦截
  - DOMAIN-KEYWORD,analytics,🛑 广告拦截
  - DOMAIN-SUFFIX,appsflyer.com,🛑 广告拦截
  - DOMAIN-SUFFIX,adjust.com,🛑 广告拦截

  # 2. 软件净化 (拦截追踪器和崩溃日志)
  - DOMAIN-KEYWORD,tracker,🧹 软件净化
  - DOMAIN-SUFFIX,crashlytics.com,🧹 软件净化
  - DOMAIN-SUFFIX,firebaseio.com,🧹 软件净化
  - DOMAIN-SUFFIX,bugsnag.com,🧹 软件净化

  # 3. 国外代理 (常见被墙或国外网站)
  - DOMAIN-SUFFIX,google.com,🌍 国外代理
  - DOMAIN-SUFFIX,youtube.com,🌍 国外代理
  - DOMAIN-SUFFIX,github.com,🌍 国外代理
  - DOMAIN-SUFFIX,telegram.org,🌍 国外代理
  - DOMAIN-SUFFIX,twitter.com,🌍 国外代理
  - DOMAIN-SUFFIX,facebook.com,🌍 国外代理
  - DOMAIN-KEYWORD,google,🌍 国外代理
  - GEOIP,US,🌍 国外代理
  - GEOIP,JP,🌍 国外代理

  # 4. 国内直连 (DIRECT)
  - DOMAIN-SUFFIX,cn,🎯 国内直连
  - DOMAIN-SUFFIX,baidu.com,🎯 国内直连
  - DOMAIN-SUFFIX,qq.com,🎯 国内直连
  - DOMAIN-SUFFIX,weibo.com,🎯 国内直连
  - DOMAIN-SUFFIX,taobao.com,🎯 国内直连
  - DOMAIN-SUFFIX,jd.com,🎯 国内直连
  - DOMAIN-SUFFIX,bilibili.com,🎯 国内直连
  - GEOIP,CN,🎯 国内直连

  # 5. 漏网之鱼 (Final)
  - MATCH,🐟 漏网之鱼
"""

def send_to_telegram(total_found: int, alive_count: int):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ Telegram 凭据未设置，跳过推送。")
        return
        
    message = f"✅ **VLESS 节点抓取与测活完成**\n\n"
    message += f"📊 页面共找到: **{total_found}** 个 (速度 > {MIN_SPEED_MBPS} Mbit/s)\n"
    message += f"💓 连通性测试后存活: **{alive_count}** 个\n\n"
    message += f"📁 节点与 Clash 配置已自动更新至仓库。"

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
        for i, node in enumerate(alive_nodes, start=1):
            renamed_link = rename_node(node['link'], COUNTRY_NAME, i)
            final_links.append(renamed_link)
            
        # 保存节点文件
        with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
            f.write('\n'.join(final_links))
        print(f"💾 已成功将 {len(final_links)} 个有效节点保存至 {OUTPUT_FILE}")
        
        # 🌟 自动生成 Clash 配置文件
        repo = os.getenv("GITHUB_REPOSITORY", "username/repo")
        branch = os.getenv("GITHUB_REF_NAME", "main")
        sub_url = f"https://raw.githubusercontent.com/{repo}/{branch}/{OUTPUT_FILE}"
        
        clash_config = generate_clash_config(sub_url)
        with open(CLASH_CONFIG_FILE, 'w', encoding='utf-8') as f:
            f.write(clash_config)
        print(f"⚙️ 已自动生成 Clash 配置文件: {CLASH_CONFIG_FILE}")
        
        send_to_telegram(len(nodes), len(alive_nodes))
        
    except Exception as e:
        print(f"❌ 运行出错: {e}")
        raise e

if __name__ == "__main__":
    main()

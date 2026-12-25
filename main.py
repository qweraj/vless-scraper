import os
import re
import html
import ssl
import asyncio
import requests
import yaml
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
    print(f"🔍 开始并发连通性测试...")
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_TESTS)
    async def bounded_test(node):
        async with semaphore:
            return node if await test_connectivity(node['link']) else None
    tasks = [bounded_test(node) for node in nodes]
    results = await asyncio.gather(*tasks)
    alive_nodes = [node for node in results if node is not None]
    print(f"✅ 测试完成！存活: {len(alive_nodes)} / {len(nodes)}")
    return alive_nodes

def rename_node(vless_link: str, country: str, index: int) -> str:
    try:
        parsed = urlparse(vless_link)
        new_remark = f"{country}-{index:02d}"
        new_parsed = parsed._replace(fragment=quote(new_remark, safe=''))
        return urlunparse(new_parsed)
    except Exception:
        return vless_link

# 🌟 核心：将 VLESS 链接解析为 Clash 支持的 Proxy 字典
def parse_vless_to_clash(vless_url: str, name: str) -> dict:
    try:
        if not vless_url.startswith('vless://'): return None
        base = vless_url.split('#')[0] if '#' in vless_url else vless_url
        base, query_str = base.split('?', 1) if '?' in base else (base, "")
        uuid, address = base.replace('vless://', '').split('@', 1)
        server, port_str = address.rsplit(':', 1) if ':' in address else (address, "443")
        
        params = {k: v[0] for k, v in parse_qs(query_str).items()}
        proxy = {
            'name': name, 'type': 'vless', 'server': server, 
            'port': int(port_str), 'uuid': uuid, 'udp': True,
            'network': params.get('type', 'tcp')
        }
        
        security = params.get('security', 'none')
        proxy['tls'] = security in ['tls', 'reality']
        
        if 'flow' in params: proxy['flow'] = params['flow']
        if 'fp' in params: proxy['client-fingerprint'] = params['fp']
        if 'packetEncoding' in params: proxy['packet-encoding'] = params['packetEncoding']
        
        if security == 'tls':
            if 'sni' in params: proxy['servername'] = params['sni']
            elif 'host' in params: proxy['servername'] = params['host']
        elif security == 'reality':
            if 'sni' in params: proxy['servername'] = params['sni']
            if 'pbk' in params:
                proxy['reality-opts'] = {'public-key': params['pbk']}
                if 'sid' in params: proxy['reality-opts']['short-id'] = params['sid']
                
        if proxy['network'] == 'ws':
            ws_opts = {}
            if 'path' in params: ws_opts['path'] = params['path']
            if 'host' in params: ws_opts['headers'] = {'Host': params['host']}
            if ws_opts: proxy['ws-opts'] = ws_opts
        elif proxy['network'] == 'grpc':
            grpc_opts = {}
            if 'serviceName' in params: grpc_opts['grpc-service-name'] = params['serviceName']
            if grpc_opts: proxy['grpc-opts'] = grpc_opts
            
        return proxy
    except Exception as e:
        print(f"⚠️ 解析 VLESS 失败: {e}")
        return None

# 🌟 生成完整的 Clash YAML 配置
def generate_clash_config(proxies_list: list) -> str:
    proxy_names = [p['name'] for p in proxies_list]
    
    config = {
        'mixed-port': 7890, 'allow-lan': False, 'mode': 'rule', 'log-level': 'info',
        'unified-delay': True, 'geodata-mode': True, 'tcp-concurrent': True,
        'external-controller': '127.0.0.1:9090', 'find-process-mode': 'strict',
        'profile': {'store-selected': True, 'store-fake-ip': True},
        'sniffer': {'enable': True, 'sniff': {'TLS': {'ports': [443, 8443]}, 'HTTP': {'ports': [80, 8080-8880], 'override-destination': True}}},
        'dns': {
            'enable': True, 'listen': '0.0.0.0:1053', 'ipv6': False, 'enhanced-mode': 'fake-ip',
            'fake-ip-range': '198.18.0.1/16', 'default-nameserver': ['223.5.5.5', '119.29.29.29'],
            'nameserver': ['https://dns.alidns.com/dns-query', 'https://doh.pub/dns-query'],
            'fallback': ['https://dns.cloudflare.com/dns-query', 'https://dns.google/dns-query'],
            'fallback-filter': {'geoip': True, 'ipcidr': ['240.0.0.0/4']}
        },
        'proxies': proxies_list, # 🌟 直接嵌入所有节点
        'proxy-groups': [
            {'name': '🚀 节点选择', 'type': 'select', 'proxies': ['♻️ 自动选择', '⚖️ 负载均衡', '🇺🇸 美国节点', 'DIRECT'] + proxy_names},
            {'name': '♻️ 自动选择', 'type': 'url-test', 'proxies': proxy_names, 'url': 'http://www.gstatic.com/generate_204', 'interval': 300, 'tolerance': 50},
            {'name': '🇺🇸 美国节点', 'type': 'select', 'proxies': proxy_names},
            {'name': '⚖️ 负载均衡', 'type': 'load-balance', 'strategy': 'consistent-hashing', 'proxies': proxy_names, 'url': 'http://www.gstatic.com/generate_204', 'interval': 300},
            {'name': '🛑 广告拦截', 'type': 'select', 'proxies': ['REJECT', 'DIRECT', '🚀 节点选择']},
            {'name': '🧹 软件净化', 'type': 'select', 'proxies': ['REJECT', 'DIRECT', '🚀 节点选择']},
            {'name': '🌍 国外代理', 'type': 'select', 'proxies': ['🚀 节点选择', '♻️ 自动选择', 'DIRECT'] + proxy_names},
            {'name': '🎯 国内直连', 'type': 'select', 'proxies': ['DIRECT', '🚀 节点选择']},
            {'name': '🐟 漏网之鱼', 'type': 'select', 'proxies': ['🚀 节点选择', 'DIRECT']}
        ],
        'rules': [
            'DOMAIN-SUFFIX,ad.com,🛑 广告拦截', 'DOMAIN-KEYWORD,admarvel,🛑 广告拦截', 'DOMAIN-KEYWORD,admaster,🛑 广告拦截',
            'DOMAIN-KEYWORD,adsage,🛑 广告拦截', 'DOMAIN-KEYWORD,adwords,🛑 广告拦截', 'DOMAIN-KEYWORD,analytics,🛑 广告拦截',
            'DOMAIN-KEYWORD,tracker,🧹 软件净化', 'DOMAIN-SUFFIX,crashlytics.com,🧹 软件净化', 'DOMAIN-SUFFIX,firebaseio.com,🧹 软件净化',
            'DOMAIN-SUFFIX,google.com,🌍 国外代理', 'DOMAIN-SUFFIX,youtube.com,🌍 国外代理', 'DOMAIN-SUFFIX,github.com,🌍 国外代理',
            'DOMAIN-SUFFIX,telegram.org,🌍 国外代理', 'DOMAIN-SUFFIX,twitter.com,🌍 国外代理', 'DOMAIN-SUFFIX,facebook.com,🌍 国外代理',
            'DOMAIN-SUFFIX,cn,🎯 国内直连', 'DOMAIN-SUFFIX,baidu.com,🎯 国内直连', 'DOMAIN-SUFFIX,qq.com,🎯 国内直连',
            'DOMAIN-SUFFIX,taobao.com,🎯 国内直连', 'DOMAIN-SUFFIX,bilibili.com,🎯 国内直连', 'GEOIP,CN,🎯 国内直连',
            'MATCH,🐟 漏网之鱼'
        ]
    }
    # 使用 PyYAML 生成标准 YAML 格式，确保 FlClash 完美识别
    return yaml.dump(config, allow_unicode=True, sort_keys=False, default_flow_style=False)

def send_to_telegram(total_found: int, alive_count: int):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID: return
    message = f"✅ **VLESS 节点抓取与测活完成**\n\n"
    message += f"📊 页面找到: **{total_found}** 个 (速度 > {MIN_SPEED_MBPS} Mbit/s)\n"
    message += f"💓 测活后存活: **{alive_count}** 个\n\n"
    message += f"📁 节点与 Clash 配置已更新至仓库，FlClash 可直接订阅 `Outlines.yaml`。"
    
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": message, "parse_mode": "Markdown"})

def main():
    try:
        page_html = fetch_page()
        nodes = parse_nodes(page_html)
        if not nodes:
            send_to_telegram(0, 0)
            return

        alive_nodes = asyncio.run(filter_alive_nodes(nodes))
        
        final_links = []
        clash_proxies = []
        
        for i, node in enumerate(alive_nodes, start=1):
            renamed_link = rename_node(node['link'], COUNTRY_NAME, i)
            final_links.append(renamed_link)
            
            # 🌟 解析为 Clash 格式
            clash_proxy = parse_vless_to_clash(renamed_link, f"{COUNTRY_NAME}-{i:02d}")
            if clash_proxy:
                clash_proxies.append(clash_proxy)
            
        # 保存纯文本订阅 (供 v2rayN/Shadowrocket 使用)
        with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
            f.write('\n'.join(final_links))
            
        # 🌟 生成完整的 Clash YAML (供 FlClash 使用)
        clash_yaml = generate_clash_config(clash_proxies)
        with open(CLASH_CONFIG_FILE, 'w', encoding='utf-8') as f:
            f.write(clash_yaml)
            
        print(f"💾 成功保存 {len(final_links)} 个节点至 {OUTPUT_FILE} 和 {CLASH_CONFIG_FILE}")
        send_to_telegram(len(nodes), len(alive_nodes))
        
    except Exception as e:
        print(f"❌ 运行出错: {e}")
        raise e

if __name__ == "__main__":
    main()

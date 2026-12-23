# VLESS 节点自动抓取

每天自动从 [outlinekeys.com](https://outlinekeys.com) 抓取免费 VLESS 节点并保存。

## 使用方法

1. Fork 本仓库
2. 在仓库 Settings → Actions → General 中开启 **Read and write permissions**
3. 等待定时任务运行，或手动点击 Actions → 选择工作流 → Run workflow

## 文件说明

- `output/usa_vless.txt`：美国节点
- `output/all_vless.txt`：全部去重节点

直接复制文件内容导入 v2rayNG / Hiddify / Clash Meta 等客户端即可。

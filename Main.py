import os
import pandas as pd
import requests

# 从 GitHub Secrets 读取配置，不把密钥写死在代码里
WEBHOOK_URL = os.environ.get("WECHAT_WEBHOOK_URL")
STOCK_LIST = os.environ.get("STOCK_LIST", "600519,300750,002594").split(",")

def fetch_data(code):
    """占位函数：实际使用时替换为你的数据源调用。
    例如 easy_tdx 或 TickHub-CN，都能免注册获取 A 股行情。"""
    # 这里用假数据演示流程
    return {"code": code, "pe": 15.0, "change_5d": 2.3}

def screen(stocks):
    """简单的筛选逻辑：PE < 25 且 近5日涨幅 > 0"""
    results = []
    for code in stocks:
        data = fetch_data(code.strip())
        if data["pe"] < 25 and data["change_5d"] > 0:
            results.append(data)
    return results

def send_wechat(content):
    """通过企业微信群机器人 Webhook 推送消息"""
    if not WEBHOOK_URL:
        print("未配置 WEBHOOK_URL，跳过推送")
        return
    payload = {"msgtype": "markdown", "markdown": {"content": content}}
    requests.post(WEBHOOK_URL, json=payload)

if __name__ == "__main__":
    selected = screen(STOCK_LIST)
    if selected:
        md = "### 今日选股结果\n\n"
        for s in selected:
            md += f"- **{s['code']}**：PE {s['pe']}，近5日涨幅 {s['change_5d']}%\n"
    else:
        md = "今日无股票满足筛选条件。"
    send_wechat(md)

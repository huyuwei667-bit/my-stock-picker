import os
import akshare_proxy_patch
import akshare as ak
import pandas as pd
from datetime import datetime

# 从 Variable 读取自选股
STOCK_LIST = [s.strip() for s in os.environ.get("STOCK_LIST", "").split(",") if s.strip()]


def get_stock_data():
    """获取全市场实时行情，过滤出自选股"""
    df = ak.stock_zh_a_spot_em()
    df["代码"] = df["代码"].astype(str).str.zfill(6)
    selected = df[df["代码"].isin(STOCK_LIST)].copy()
    return selected


def screen(df):
    """筛选逻辑：PE 在 0~50 之间 且 今日上涨
    这里只是示例，你可以按需要改条件"""
    result = df[
        (df["市盈率-动态"] > 0) &
        (df["市盈率-动态"] < 50) &
        (df["涨跌幅"] > 0)
    ].copy()
    return result


def format_result(df):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    md = f"# 选股结果\n\n"
    md += f"更新时间：{now}\n\n"
    md += f"自选股总数：{len(STOCK_LIST)}，满足条件：{len(df)}\n\n"
    if df.empty:
        md += "今日无股票满足筛选条件。\n"
        return md
    md += "| 代码 | 名称 | 最新价 | 涨跌幅% | 市盈率 | 流通市值(亿) |\n"
    md += "|---|---|---|---|---|---|\n"
    for _, row in df.iterrows():
        md += (
            f"| {row['代码']} | {row['名称']} | {row['最新价']} | "
            f"{row['涨跌幅']} | {row['市盈率-动态']} | "
            f"{row['流通市值'] / 1e8:.2f} |\n"
        )
    return md


def save_result(content):
    """把结果写入仓库根目录的 result.md"""
    with open("result.md", "w", encoding="utf-8") as f:
        f.write(content)
    print("结果已写入 result.md")
    print(content)


if __name__ == "__main__":
    if not STOCK_LIST:
        print("STOCK_LIST 为空，请检查 Variables 配置")
        exit(1)
    try:
        df = get_stock_data()
        result = screen(df)
        md = format_result(result)
        save_result(md)
    except Exception as e:
        print(f"运行出错：{e}")
        raise

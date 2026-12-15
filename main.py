import os
from datetime import datetime, timedelta
import baostock as bs
import pandas as pd

# 从 Variable 读取自选股，例如 600519,300750,002594
STOCK_LIST = [s.strip() for s in os.environ.get("STOCK_LIST", "").split(",") if s.strip()]


def to_bs_code(code: str) -> str:
    """把 6 位股票代码转成 baostock 格式：sh.600519 / sz.000001"""
    code = code.strip()
    if code.startswith(("sh.", "sz.", "bj.")):
        return code
    if code.startswith(("6", "5", "9")):
        return f"sh.{code}"
    return f"sz.{code}"


def get_stock_name(bs_code: str) -> str:
    """获取股票简称，失败时退回代码"""
    try:
        rs = bs.query_stock_basic(code=bs_code)
        if rs.error_code == "0" and rs.next():
            return rs.get_row_data()[1]
    except Exception:
        pass
    return bs_code.split(".")[-1]


def fetch_latest_data() -> pd.DataFrame:
    """登录 baostock，逐个获取自选股最近交易日的数据"""
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError(f"baostock 登录失败: {lg.error_msg}")

    end_date = datetime.now().strftime("%Y-%m-%d")
    start_date = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
    fields = "date,code,close,pctChg,peTTM,turn,tradestatus"

    rows = []
    try:
        for raw_code in STOCK_LIST:
            bs_code = to_bs_code(raw_code)
            rs = bs.query_history_k_data_plus(
                bs_code,
                fields,
                start_date=start_date,
                end_date=end_date,
                frequency="d",
                adjustflag="3"
            )

            if rs.error_code != "0":
                print(f"[警告] {bs_code} 查询失败: {rs.error_msg}")
                continue

            stock_rows = []
            while rs.next():
                stock_rows.append(rs.get_row_data())

            if not stock_rows:
                print(f"[警告] {bs_code} 近期无行情数据")
                continue

            # 取最近一个交易日的数据
            latest = stock_rows[-1]
            name = get_stock_name(bs_code)

            rows.append({
                "代码": raw_code,
                "名称": name,
                "日期": latest[0],
                "最新价": latest[2],
                "涨跌幅%": latest[3],
                "市盈率TTM": latest[4],
                "换手率%": latest[5],
                "交易状态": latest[6],
            })
    finally:
        bs.logout()

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    for col in ["最新价", "涨跌幅%", "市盈率TTM", "换手率%"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["交易状态"] = pd.to_numeric(df["交易状态"], errors="coerce")
    return df


def screen(df: pd.DataFrame) -> pd.DataFrame:
    """筛选逻辑：正常交易、0 < PE(TTM) < 50、当日上涨"""
    if df.empty:
        return df
    result = df[
        (df["交易状态"] == 1) &
        (df["最新价"] > 0) &
        (df["市盈率TTM"] > 0) &
        (df["市盈率TTM"] < 50) &
        (df["涨跌幅%"] > 0)
    ].copy()
    return result


def format_result(all_df: pd.DataFrame, result_df: pd.DataFrame) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# 选股结果",
        "",
        f"更新时间：{now}",
        f"自选股总数：{len(STOCK_LIST)}，成功获取行情：{len(all_df)}，满足条件：{len(result_df)}",
        ""
    ]

    if result_df.empty:
        lines.append("今日无股票满足筛选条件。")
        lines.append("")
        lines.append("## 自选股行情明细")
        lines.append("")
        lines.append("| 代码 | 名称 | 日期 | 最新价 | 涨跌幅% | 市盈率TTM | 换手率% |")
        lines.append("|---|---|---|---|---|---|---|")
        for _, r in all_df.iterrows():
            pe = r["市盈率TTM"]
            pe_str = "-" if pd.isna(pe) else f"{pe:.2f}"
            lines.append(
                f"| {r['代码']} | {r['名称']} | {r['日期']} | {r['最新价']:.2f} | "
                f"{r['涨跌幅%']:.2f} | {pe_str} | {r['换手率%']:.2f} |"
            )
        return "\n".join(lines) + "\n"

    lines.append("## 满足条件股票")
    lines.append("")
    lines.append("| 代码 | 名称 | 日期 | 最新价 | 涨跌幅% | 市盈率TTM | 换手率% |")
    lines.append("|---|---|---|---|---|---|---|")
    for _, r in result_df.iterrows():
        lines.append(
            f"| {r['代码']} | {r['名称']} | {r['日期']} | {r['最新价']:.2f} | "
            f"{r['涨跌幅%']:.2f} | {r['市盈率TTM']:.2f} | {r['换手率%']:.2f} |"
        )
    return "\n".join(lines) + "\n"


def save_result(content: str) -> None:
    with open("result.md", "w", encoding="utf-8") as f:
        f.write(content)
    print("结果已写入 result.md")
    print(content)


if __name__ == "__main__":
    if not STOCK_LIST:
        print("STOCK_LIST 为空，请检查 Variables 配置")
        raise SystemExit(1)

    print(f"开始获取数据，自选股：{STOCK_LIST}")
    all_df = fetch_latest_data()
    result_df = screen(all_df)
    md = format_result(all_df, result_df)
    save_result(md)

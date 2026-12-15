import os
import time
from datetime import datetime, timedelta

import baostock as bs
import pandas as pd

# ===== 可调参数（也可以在 Variables 里通过环境变量覆盖） =====
POOL = (os.environ.get("POOL", "hs300").strip().lower() or "hs300")
TOP_N = int(os.environ.get("TOP_N", "20") or 20)
MAX_PE = float(os.environ.get("MAX_PE", "60"))
MAX_PB = float(os.environ.get("MAX_PB", "10"))
MIN_AVG_AMOUNT = float(os.environ.get("MIN_AVG_AMOUNT", "50000000"))
MAX_VOL20 = float(os.environ.get("MAX_VOL20", "5.0"))

STOCK_LIST = [s.strip() for s in os.environ.get("STOCK_LIST", "").split(",") if s.strip()]

HISTORY_FIELDS = "date,code,close,volume,amount,turn,tradestatus,pctChg,peTTM,pbMRQ"


def to_bs_code(code: str) -> str:
    code = code.strip()
    if code.startswith(("sh.", "sz.", "bj.")):
        return code
    if code.startswith(("6", "5", "9")):
        return f"sh.{code}"
    return f"sz.{code}"


def get_stock_pool() -> pd.DataFrame:
    """返回 columns: bs_code, name"""
    if POOL == "custom":
        if not STOCK_LIST:
            raise RuntimeError("POOL=custom 但 STOCK_LIST 为空")
        rows = []
        for raw in STOCK_LIST:
            bs_code = to_bs_code(raw)
            rs = bs.query_stock_basic(code=bs_code)
            name = raw
            status = "1"
            if rs.error_code == "0":
                while rs.next():
                    d = dict(zip(rs.fields, rs.get_row_data()))
                    name = d.get("code_name") or raw
                    status = d.get("status") or "1"
            if status == "1":
                rows.append({"bs_code": bs_code, "name": name})
        return pd.DataFrame(rows)

    if POOL == "zz500":
        rs = bs.query_zz500_stocks()
    else:
        rs = bs.query_hs300_stocks()

    if rs.error_code != "0":
        raise RuntimeError(f"获取股票池失败: {rs.error_msg}")

    rows = []
    while rs.next():
        d = dict(zip(rs.fields, rs.get_row_data()))
        rows.append({
            "bs_code": d.get("code"),
            "name": d.get("code_name", ""),
        })

    df = pd.DataFrame(rows).dropna(subset=["bs_code"])
    df = df[~df["name"].str.contains("ST|退", case=False, na=False)]
    return df


def fetch_history(bs_code: str, start_date: str, end_date: str):
    fields = HISTORY_FIELDS
    for attempt in range(2):
        rs = bs.query_history_k_data_plus(
            bs_code,
            fields,
            start_date=start_date,
            end_date=end_date,
            frequency="d",
            adjustflag="2",  # 前复权，技术指标更连续
        )
        if rs.error_code == "0":
            rows = []
            while rs.next():
                rows.append(rs.get_row_data())
            return rows
        time.sleep(1)
    return []


def calc_metrics(bs_code: str, name: str, rows) -> dict:
    if not rows:
        return {"ok": False, "reason": "无行情数据", "bs_code": bs_code, "name": name}

    df = pd.DataFrame(rows, columns=HISTORY_FIELDS.split(","))
    for col in ["close", "volume", "amount", "turn", "tradestatus", "pctChg", "peTTM", "pbMRQ"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("date")

    if len(df) < 60:
        return {"ok": False, "reason": "交易日不足60天", "bs_code": bs_code, "name": name}

    latest = df.iloc[-1]
    if int(latest["tradestatus"]) != 1:
        return {"ok": False, "reason": "停牌", "bs_code": bs_code, "name": name}

    close = df["close"]
    price = float(latest["close"])
    ma5 = close.rolling(5).mean().iloc[-1]
    ma10 = close.rolling(10).mean().iloc[-1]
    ma20 = close.rolling(20).mean().iloc[-1]
    ma60 = close.rolling(60).mean().iloc[-1]

    ret20 = price / close.iloc[-21] - 1
    ret60 = price / close.iloc[-61] - 1

    pct = pd.to_numeric(df["pctChg"], errors="coerce")
    vol20 = float(pct.iloc[-20:].std())  # 单位：%
    avg_amount20 = float(df["amount"].iloc[-20:].mean())
    turn20 = float(df["turn"].iloc[-20:].mean())
    high60 = float(close.iloc[-60:].max())
    drawdown60 = price / high60 - 1

    pe = float(latest["peTTM"]) if pd.notna(latest["peTTM"]) else None
    pb = float(latest["pbMRQ"]) if pd.notna(latest["pbMRQ"]) else None

    # ===== 第一层：硬过滤 =====
    reasons = []
    if not pe or pe <= 0 or pe >= MAX_PE:
        reasons.append(f"PE异常({pe})")
    if not pb or pb <= 0 or pb >= MAX_PB:
        reasons.append(f"PB异常({pb})")
    if avg_amount20 < MIN_AVG_AMOUNT:
        reasons.append("成交额不足")
    if not (price > ma20 > ma60):
        reasons.append("非多头趋势")
    if not (0 < ret20 < 0.30):
        reasons.append("20日动量不符")
    if drawdown60 < -0.15:
        reasons.append("距60日高点回撤过大")
    if vol20 > MAX_VOL20:
        reasons.append(f"波动率过高({vol20:.2f}%)")

    if reasons:
        return {
            "ok": False,
            "reason": ";".join(reasons),
            "bs_code": bs_code,
            "name": name,
        }

    return {
        "ok": True,
        "bs_code": bs_code,
        "name": name,
        "code": bs_code.split(".")[-1],
        "date": latest["date"],
        "price": price,
        "pe": pe,
        "pb": pb,
        "ma20": float(ma20),
        "ma60": float(ma60),
        "ret20": ret20 * 100,
        "ret60": ret60 * 100,
        "vol20": vol20,
        "avg_amount20": avg_amount20,
        "turn20": turn20,
        "drawdown60": drawdown60 * 100,
        "trend_strength": (price / ma60 - 1) * 100,
    }


def score_and_rank(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df

    # 默认 rank(pct=True) 数值越大得分越高
    # 对越小越好的因子用 ascending=False
    df["score_trend"] = df["trend_strength"].rank(pct=True, ascending=True)
    df["score_mom"] = df["ret20"].rank(pct=True, ascending=True)
    df["score_pe"] = df["pe"].rank(pct=True, ascending=False)
    df["score_pb"] = df["pb"].rank(pct=True, ascending=False)
    df["score_value"] = 0.6 * df["score_pe"] + 0.4 * df["score_pb"]
    df["score_liq"] = df["avg_amount20"].rank(pct=True, ascending=True)
    df["score_lowvol"] = df["vol20"].rank(pct=True, ascending=False)

    df["score"] = 100 * (
        0.25 * df["score_trend"]
        + 0.20 * df["score_mom"]
        + 0.25 * df["score_value"]
        + 0.15 * df["score_liq"]
        + 0.15 * df["score_lowvol"]
    )

    df = df.sort_values(["score", "ret20"], ascending=[False, False]).reset_index(drop=True)
    return df


def format_markdown(all_df: pd.DataFrame, passed_df: pd.DataFrame, fail_count: int, pool_size: int) -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# 量化选股结果",
        "",
        f"- 更新时间：{now}",
        f"- 股票池：{POOL}（{pool_size} 只）",
        f"- 通过硬过滤：{len(passed_df)} 只，淘汰：{fail_count} 只",
        f"- 输出 Top：{min(TOP_N, len(passed_df))} 只",
        "",
        "## 策略规则",
        f"- PE(TTM) ∈ (0, {MAX_PE:g})，PB ∈ (0, {MAX_PB:g})",
        f"- 20日日均成交额 ≥ {MIN_AVG_AMOUNT/1e8:.2f} 亿元",
        "- 多头趋势：收盘价 > MA20 > MA60",
        "- 20日涨幅 ∈ (0%, 30%)，距60日高点回撤 ≤ 15%",
        f"- 20日波动率 ≤ {MAX_VOL20:g}%",
        "- 打分：趋势25% + 动量20% + 估值25% + 流动性15% + 低波动15%",
        "",
    ]

    if passed_df.empty:
        lines.append("## 结果")
        lines.append("")
        lines.append("今日没有股票通过全部过滤条件。")
        lines.append("")
        return "\n".join(lines)

    top = passed_df.head(TOP_N)
    lines.append("## Top 选股")
    lines.append("")
    lines.append("| 排名 | 代码 | 名称 | 现价 | PE | PB | 20日涨幅% | 20日均额(亿) | 波动率% | 得分 |")
    lines.append("|---:|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for i, r in top.iterrows():
        lines.append(
            f"| {i+1} | {r['code']} | {r['name']} | {r['price']:.2f} | "
            f"{r['pe']:.1f} | {r['pb']:.2f} | {r['ret20']:.2f} | "
            f"{r['avg_amount20']/1e8:.2f} | {r['vol20']:.2f} | {r['score']:.1f} |"
        )
    lines.append("")
    lines.append("> 仅为量化筛选结果，不构成投资建议。")
    return "\n".join(lines)


def save_result(content: str) -> None:
    with open("result.md", "w", encoding="utf-8") as f:
        f.write(content)
    print("结果已写入 result.md")
    print(content)


if __name__ == "__main__":
    lg = bs.login()
    if lg.error_code != "0":
        raise RuntimeError(f"baostock 登录失败: {lg.error_msg}")

    try:
        pool_df = get_stock_pool()
        print(f"股票池 {POOL}，共 {len(pool_df)} 只")

        end_date = datetime.now().strftime("%Y-%m-%d")
        start_date = (datetime.now() - timedelta(days=220)).strftime("%Y-%m-%d")

        passed = []
        fail_count = 0
        fail_reasons = {}

        for idx, row in pool_df.iterrows():
            bs_code = row["bs_code"]
            name = row["name"]
            rows = fetch_history(bs_code, start_date, end_date)
            m = calc_metrics(bs_code, name, rows)
            if m.get("ok"):
                passed.append(m)
            else:
                fail_count += 1
                reason = m.get("reason", "未知")
                fail_reasons[reason] = fail_reasons.get(reason, 0) + 1

            if (idx + 1) % 50 == 0:
                print(f"已处理 {idx+1}/{len(pool_df)}")
            time.sleep(0.05)

        passed_df = pd.DataFrame(passed)
        if not passed_df.empty:
            passed_df = score_and_rank(passed_df)

        md = format_markdown(passed_df, passed_df, fail_count, len(pool_df))
        save_result(md)

        print("淘汰原因统计（部分）：")
        for k, v in sorted(fail_reasons.items(), key=lambda x: -x[1])[:10]:
            print(f"  {k}: {v}")

    finally:
        bs.logout()

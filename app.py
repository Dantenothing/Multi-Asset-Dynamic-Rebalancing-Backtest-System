import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timedelta

# --- Page Config ---
st.set_page_config(page_title="多资产动态再平衡回测系统", layout="wide")
st.title("多资产动态再平衡回测系统")

# --- Predefined Tickers ---
TICKER_OPTIONS = [
    "BTC-USD", "ETH-USD", "SOL-USD", 
    "SPY", "QQQ", "TLT", "BIL", 
    "GLD", "PAXG-USD"
]

def get_ticker_input(asset_name, default_ticker):
    # Determine default index
    idx = TICKER_OPTIONS.index(default_ticker) if default_ticker in TICKER_OPTIONS else 0
    choice = st.sidebar.selectbox(f"代码 ({asset_name})", TICKER_OPTIONS, index=idx)
    return choice

# --- Sidebar ---
st.sidebar.header("全局设置 (Global Settings)")

rebalance_mode = st.sidebar.radio(
    "再平衡模式 (Rebalance Mode)",
    (
        "模式 A：动态复利独立锚定 (Dynamic Independent)", 
        "模式 B：全局再平衡 (Constant Mix)",
        "模式 C：定时全局再平衡 (Time-based)"
    )
)

if rebalance_mode.startswith("模式 C"):
    rebalance_freq = st.sidebar.selectbox("选择再平衡周期 (Rebalance Frequency)", ["按周 (Weekly)", "按月 (Monthly)", "按季 (Quarterly)"])
else:
    rebalance_freq = None

initial_capital = st.sidebar.number_input("初始本金 (Initial Capital, USD)", value=100000.0, step=1000.0)

# Default to last 5 years
end_date_default = datetime.today()
start_date_default = end_date_default - timedelta(days=365*5)

start_date = st.sidebar.date_input("开始日期 (Start Date)", value=start_date_default)
end_date = st.sidebar.date_input("结束日期 (End Date)", value=end_date_default)

cash_yield_pct = st.sidebar.number_input("现金池年化收益率 (Cash Yield, %)", value=4.0, step=0.1) / 100.0
friction_cost_pct = st.sidebar.number_input("交易滑点与手续费 (Friction Cost, %)", value=0.15, step=0.01) / 100.0

st.sidebar.header("资产配置与阈值 (Asset Allocation)")

with st.sidebar.expander("📖 查看再平衡触发规则"):
    st.markdown("""
    **模式 A：动态复利独立锚定 (Dynamic Independent)**
    本策略不再锚定初始金额，而是将各资产的基准目标设定为“当前总净值的 X%”。
    - 当某资产的市值偏离该动态目标金额达到设定的阈值（如 ±15%）时，独立触发止盈或补仓，资金进出依然走现金池。
    - 各资产独立触发，互不干扰，但目标金额会随整个组合总规模动态变化。

    **模式 B：恒定比例 / 全局洗牌 (Constant Mix)**
    牵一发而动全身。以资产占总组合净值的目标百分比（如 94% / 2% / 2% / 2%）为基准。
    - 触发条件：实时监控所有资产的权重。如果某一项资产的当前实际权重与目标权重的相对偏离度达到了设定的阈值，则触发全局再平衡。
    - 执行：强制将所有资产（包括现金池）重新买卖，整体对齐到初始设定的目标比例。

    **模式 C：定时全局再平衡 (Time-based Rebalance)**
    无视偏离度阈值。
    - 仅在固定的时间周期末（按周、按月、按季）触发。
    - 强制将所有资产和现金按照初始权重进行一次全局调仓洗牌。
    """)

st.sidebar.subheader("资产 A (Asset A)")
asset_a_ticker = get_ticker_input("Ticker A", "BTC-USD")
asset_a_weight = st.sidebar.number_input("初始仓位占比 (Weight A, %)", value=2.0, step=0.1) / 100.0
asset_a_threshold = st.sidebar.number_input("再平衡阈值 (Threshold A, ±%)", value=15.0, step=1.0, disabled=rebalance_mode.startswith("模式 C")) / 100.0

st.sidebar.subheader("资产 B (Asset B)")
asset_b_ticker = get_ticker_input("Ticker B", "ETH-USD")
asset_b_weight = st.sidebar.number_input("初始仓位占比 (Weight B, %)", value=2.0, step=0.1) / 100.0
asset_b_threshold = st.sidebar.number_input("再平衡阈值 (Threshold B, ±%)", value=15.0, step=1.0, disabled=rebalance_mode.startswith("模式 C")) / 100.0

st.sidebar.subheader("资产 C (Asset C)")
asset_c_ticker = get_ticker_input("Ticker C", "PAXG-USD")
asset_c_weight = st.sidebar.number_input("初始仓位占比 (Weight C, %)", value=2.0, step=0.1) / 100.0
asset_c_threshold = st.sidebar.number_input("再平衡阈值 (Threshold C, ±%)", value=5.0, step=1.0, disabled=rebalance_mode.startswith("模式 C")) / 100.0

total_asset_weight = asset_a_weight + asset_b_weight + asset_c_weight
cash_weight = 1.0 - total_asset_weight

st.sidebar.write(f"**现金池占比:** {cash_weight*100:.2f}%")
if total_asset_weight > 1.0:
    st.sidebar.error("错误: 资产占比总和超过 100%！(Error: Total asset weight > 100%)")
    st.stop()
if cash_weight < 0:
    st.sidebar.error("错误: 现金占比不能为负！(Error: Cash weight cannot be negative!)")
    st.stop()

run_button = st.sidebar.button("▶ 开始回测 (Run Backtest)")

# --- Main Logic ---
@st.cache_data(show_spinner=False)
def fetch_data(tickers, start, end):
    try:
        data = pd.read_csv('historical_data.csv', index_col=0, parse_dates=True)
    except FileNotFoundError:
        st.cache_data.clear()
        raise ValueError("本地数据库 historical_data.csv 未找到。")
        
    if data.index.tz is not None:
        data.index = data.index.tz_localize(None)
        
    start_dt = pd.to_datetime(start)
    end_dt = pd.to_datetime(end)
    
    # Filter by date
    data = data.loc[start_dt:end_dt]
    
    # Check if requested tickers exist in local db
    missing_tickers = [t for t in tickers if t not in data.columns]
    if missing_tickers:
        st.cache_data.clear()
        raise ValueError(f"本地数据库缺少以下资产数据: {missing_tickers}")
        
    data = data[tickers]
    data.ffill(inplace=True)
    data.dropna(inplace=True)
    
    if data.empty:
        st.cache_data.clear()
        raise ValueError("在此日期范围内没有足够的价格数据，请尝试调整回测区间。")
    return data

if run_button:
    tickers = [asset_a_ticker, asset_b_ticker, asset_c_ticker]
    weights = [asset_a_weight, asset_b_weight, asset_c_weight]
    thresholds = [asset_a_threshold, asset_b_threshold, asset_c_threshold]
    
    # Check for empty tickers
    if not all(tickers):
        st.error("请输入有效的资产代码。(Please enter valid tickers.)")
        st.stop()

    with st.spinner("正在获取数据并执行回测... (Fetching data and running backtest...)"):
        try:
            df_prices = fetch_data(tickers, start_date, end_date)
        except Exception as e:
            st.error(f"数据获取失败: {e}")
            st.stop()
        
        if df_prices.empty:
            st.error("未获取到价格数据，请检查日期或代码。 (No price data found, please check dates or tickers.)")
            st.stop()
            
        # Initialize initial fiat allocations for the first day calculation
        target_fiat = [initial_capital * w for w in weights]
        
        # Ensure all columns exist
        for ticker in tickers:
            if ticker not in df_prices.columns:
                st.error(f"无法获取 {ticker} 的数据。(Cannot fetch data for {ticker}.)")
                st.stop()
                
        initial_prices = df_prices.iloc[0]
        shares = [t / initial_prices[ticker] for t, ticker in zip(target_fiat, tickers)]
        cash_pool = initial_capital * cash_weight
        
        bnh_shares = list(shares)
        bnh_cash = cash_pool
        
        daily_yield = (1 + cash_yield_pct) ** (1/365) - 1
        
        portfolio_history = []
        trade_log = []
        
        prev_date = None
        
        for date, row in df_prices.iterrows():
            prices = [row[ticker] for ticker in tickers]
            
            # 1. Update cash pool with daily interest
            cash_pool *= (1 + daily_yield)
            bnh_cash *= (1 + daily_yield)
            
            current_asset_values = [shares[i] * prices[i] for i in range(len(tickers))]
            current_portfolio_value = cash_pool + sum(current_asset_values)
            
            # Check for Mode C Trigger condition
            mode_c_trigger = False
            if rebalance_mode.startswith("模式 C") and prev_date is not None:
                if rebalance_freq == "按周 (Weekly)" and date.isocalendar()[1] != prev_date.isocalendar()[1]:
                    mode_c_trigger = True
                elif rebalance_freq == "按月 (Monthly)" and date.month != prev_date.month:
                    mode_c_trigger = True
                elif rebalance_freq == "按季 (Quarterly)" and date.quarter != prev_date.quarter:
                    mode_c_trigger = True
            
            # 2 & 3. Check rebalance
            if rebalance_mode.startswith("模式 A"):
                # --- Mode A: Dynamic Independent ---
                for i, ticker in enumerate(tickers):
                    current_val = current_asset_values[i]
                    # 锚定目标变为：当前投资组合总净值的 X%
                    target_val = current_portfolio_value * weights[i]
                    
                    if target_val > 0:
                        deviation = (current_val - target_val) / target_val
                        deviation_pct = deviation * 100
                        
                        if deviation >= thresholds[i]:
                            excess = current_val - target_val
                            trade_amount = excess
                            friction = trade_amount * friction_cost_pct
                            
                            realized_pnl = trade_amount - friction
                            cash_pool += realized_pnl
                            shares[i] = target_val / prices[i]
                            
                            trade_log.append({
                                "日期": date.strftime("%Y-%m-%d"),
                                "资产": ticker,
                                "动作": "🟢 止盈高抛",
                                "触发价格": f"${prices[i]:,.2f}",
                                "本次实现利润 (Realized PnL)": f"+${realized_pnl:,.2f}",
                                "触发时偏离度": f"+{deviation_pct:.2f}%",
                                "交易后现金池余额": f"${cash_pool:,.2f}"
                            })
                            
                        elif deviation <= -thresholds[i]:
                            shortfall = target_val - current_val
                            required_cash = shortfall * (1 + friction_cost_pct)
                            
                            if cash_pool >= required_cash:
                                trade_amount = shortfall
                                cash_pool -= required_cash
                                shares[i] = target_val / prices[i]
                                
                                trade_log.append({
                                    "日期": date.strftime("%Y-%m-%d"),
                                    "资产": ticker,
                                    "动作": "🔴 低吸补仓",
                                    "触发价格": f"${prices[i]:,.2f}",
                                    "本次实现利润 (Realized PnL)": f"-${required_cash:,.2f}",
                                    "触发时偏离度": f"{deviation_pct:.2f}%",
                                    "交易后现金池余额": f"${cash_pool:,.2f}"
                                })
                            elif cash_pool > 0:
                                trade_amount = cash_pool / (1 + friction_cost_pct)
                                cash_drawn = cash_pool
                                cash_pool = 0
                                shares[i] += trade_amount / prices[i]
                                
                                trade_log.append({
                                    "日期": date.strftime("%Y-%m-%d"),
                                    "资产": ticker,
                                    "动作": "🔴 低吸补仓 (耗尽现金)",
                                    "触发价格": f"${prices[i]:,.2f}",
                                    "本次实现利润 (Realized PnL)": f"-${cash_drawn:,.2f}",
                                    "触发时偏离度": f"{deviation_pct:.2f}%",
                                    "交易后现金池余额": f"${cash_pool:,.2f}"
                                })
            elif rebalance_mode.startswith("模式 B"):
                # --- Mode B: Constant Mix ---
                trigger_idx = -1
                trigger_dev = 0.0
                trigger_type = ""
                
                for i, ticker in enumerate(tickers):
                    target_w = weights[i]
                    if target_w > 0:
                        current_w = current_asset_values[i] / current_portfolio_value
                        deviation = (current_w - target_w) / target_w
                        
                        if deviation >= thresholds[i] or deviation <= -thresholds[i]:
                            trigger_idx = i
                            trigger_dev = deviation
                            trigger_type = "🟢 权重偏高" if deviation > 0 else "🔴 权重偏低"
                            break # Once one triggers, reshuffle entire portfolio
                            
                if trigger_idx != -1:
                    # Calculate friction first to deduce true new portfolio value
                    total_friction = 0
                    for i, ticker in enumerate(tickers):
                        target_val = current_portfolio_value * weights[i]
                        trade_amount = target_val - current_asset_values[i]
                        friction = abs(trade_amount) * friction_cost_pct
                        total_friction += friction
                    
                    new_portfolio_value = current_portfolio_value - total_friction
                    
                    # Reallocate
                    for i, ticker in enumerate(tickers):
                        target_val = new_portfolio_value * weights[i]
                        shares[i] = target_val / prices[i]
                        
                    cash_pool = new_portfolio_value * cash_weight
                    
                    trade_log.append({
                        "日期": date.strftime("%Y-%m-%d"),
                        "资产": f"全部 (由 {tickers[trigger_idx]} 触发)",
                        "动作": f"🔄 全局洗牌 ({trigger_type})",
                        "触发价格": f"${prices[trigger_idx]:,.2f}",
                        "本次实现利润 (Realized PnL)": f"总手续费: -${total_friction:,.2f}",
                        "触发时偏离度": f"{trigger_dev*100:+.2f}%",
                        "交易后现金池余额": f"${cash_pool:,.2f}"
                    })
            elif rebalance_mode.startswith("模式 C"):
                # --- Mode C: Time-based Rebalance ---
                if mode_c_trigger:
                    total_friction = 0
                    for i, ticker in enumerate(tickers):
                        target_val = current_portfolio_value * weights[i]
                        trade_amount = target_val - current_asset_values[i]
                        friction = abs(trade_amount) * friction_cost_pct
                        total_friction += friction
                    
                    new_portfolio_value = current_portfolio_value - total_friction
                    
                    # Reallocate
                    for i, ticker in enumerate(tickers):
                        target_val = new_portfolio_value * weights[i]
                        shares[i] = target_val / prices[i]
                        
                    cash_pool = new_portfolio_value * cash_weight
                    
                    freq_label = rebalance_freq.split(" ")[0]
                    trade_log.append({
                        "日期": date.strftime("%Y-%m-%d"),
                        "资产": "全部",
                        "动作": f"⏱️ 定时洗牌 ({freq_label})",
                        "触发价格": "N/A",
                        "本次实现利润 (Realized PnL)": f"总手续费: -${total_friction:,.2f}",
                        "触发时偏离度": "周期触发",
                        "交易后现金池余额": f"${cash_pool:,.2f}"
                    })
                            
            # 4. Record daily state (re-calculate after possible rebalance)
            current_portfolio_value = cash_pool + sum(shares[i] * prices[i] for i in range(len(tickers)))
            bnh_portfolio_value = bnh_cash + sum(bnh_shares[i] * prices[i] for i in range(len(tickers)))
            
            portfolio_history.append({
                "Date": date,
                "Strategy Value": current_portfolio_value,
                "Cash Pool": cash_pool,
                "B&H Value": bnh_portfolio_value
            })
            
            prev_date = date
            
        df_history = pd.DataFrame(portfolio_history).set_index("Date")
        df_trades = pd.DataFrame(trade_log)
        
        # Calculate KPIs
        final_value = df_history["Strategy Value"].iloc[-1]
        total_return = (final_value / initial_capital) - 1
        
        bnh_final_value = df_history["B&H Value"].iloc[-1]
        bnh_total_return = (bnh_final_value / initial_capital) - 1
        strategy_outperformance = total_return - bnh_total_return
        
        days_passed = (df_history.index[-1] - df_history.index[0]).days
        years_passed = days_passed / 365.25
        cagr = (final_value / initial_capital) ** (1 / years_passed) - 1 if years_passed > 0 else 0
        
        running_max = df_history["Strategy Value"].cummax()
        drawdown = (df_history["Strategy Value"] - running_max) / running_max
        max_drawdown = drawdown.min()
        
        # Sharpe Ratio Calculation
        df_history['Daily Return'] = df_history['Strategy Value'].pct_change()
        daily_rf = (1 + cash_yield_pct) ** (1/365.25) - 1
        excess_returns = df_history['Daily Return'] - daily_rf
        if df_history['Daily Return'].std() != 0:
            sharpe_ratio = (excess_returns.mean() / df_history['Daily Return'].std()) * np.sqrt(365.25)
        else:
            sharpe_ratio = 0.0
        
        # Trade Counting
        total_trades = len(df_trades)
        if rebalance_mode.startswith("模式 A"):
            tp_count = len([t for t in trade_log if "🟢" in t.get("动作", "")])
            dip_count = len([t for t in trade_log if "🔴" in t.get("动作", "")])
            trade_metric_label = "止盈 / 补仓次数 (TP / Buy)"
            trade_metric_val = f"{tp_count} / {dip_count}"
        else:
            trade_metric_label = "全局再平衡次数 (Rebalances)"
            trade_metric_val = f"{total_trades}"
            
        final_cash = df_history["Cash Pool"].iloc[-1]
        
        # --- UI Modules ---
        
        st.header("回测结果 (Backtest Results)")
        
        # Module 1: KPIs
        st.subheader("核心 KPI 看板 (Key Metrics)")
        col1, col2, col3, col4 = st.columns(4)
        col5, col6, col7, col8 = st.columns(4)
        
        col1.metric("期末总资产 (Final Value)", f"${final_value:,.2f}")
        col2.metric("绝对收益率 (Total Return)", f"{total_return*100:.2f}%", delta=f"{strategy_outperformance*100:.2f}% vs B&H")
        col3.metric("年化收益率 (CAGR)", f"{cagr*100:.2f}%")
        col4.metric("夏普比率 (Sharpe Ratio)", f"{sharpe_ratio:.2f}")
        
        col5.metric("最大回撤 (Max Drawdown)", f"{max_drawdown*100:.2f}%")
        col6.metric("总交易日志数 (Total Logs)", f"{total_trades}")
        col7.metric(trade_metric_label, trade_metric_val)
        col8.metric("期末现金池余额 (Final Cash Pool)", f"${final_cash:,.2f}")
        
        # Module 2: Equity Curve
        st.subheader("交互式资金曲线图 (Equity Curve)")
        
        title_suffix = ""
        if rebalance_mode.startswith('模式 A'):
            title_suffix = "动态复利独立锚定"
        elif rebalance_mode.startswith('模式 B'):
            title_suffix = "全局洗牌"
        else:
            title_suffix = "定时洗牌"
            
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=df_history.index, y=df_history["Strategy Value"], mode='lines', name='策略总净值 (Strategy Value)'))
        fig.add_trace(go.Scatter(x=df_history.index, y=df_history["Cash Pool"], mode='lines', name='现金池累积 (Cash Pool)', line=dict(dash='dot')))
        fig.add_trace(go.Scatter(x=df_history.index, y=df_history["B&H Value"], mode='lines', name='买入并持有 (Buy & Hold Baseline)', opacity=0.6))
        
        fig.update_layout(
            title=f"资金净值对比曲线 ({title_suffix})",
            xaxis_title="日期 (Date)",
            yaxis_title="价值 (Value in USD)",
            hovermode="x unified",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
        )
        st.plotly_chart(fig, use_container_width=True)
        
        # Module 3: Trade Log
        st.subheader("详细交易日志 (Trade Log)")
        if not df_trades.empty:
            st.dataframe(df_trades, use_container_width=True)
        else:
            st.info("区间内无触发再平衡交易。(No rebalance trades triggered during the period.)")
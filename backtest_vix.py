# -*- coding: utf-8 -*-
"""
VIX 擇時回測：網傳「VIX 30 買、40 加買、14 賣，年年贏標普」是否屬實
═══════════════════════════════════════════════════════════════
資料：^VIX、^GSPC（價格指數，1990 起）、SPY（含息調整價，1993 起）、^IRX（3 個月 T-bill，現金利息）
執行：訊號以收盤判定，隔日收盤成交（避免看未來）。
變體：
  L_literal  : VIX≥30 投入 50%；VIX≥40 再投入剩餘；VIX≤14 全賣（原文）
  A_allin30  : VIX≥30 全投；VIX≤14 全賣
  B_only40   : VIX≥40 全投；VIX≤14 全賣
  S_25_35_15 : 門檻 25/35 買、15 賣（敏感度）
  S_30_40_12 : 30/40 買、12 賣（敏感度）
  BH         : 買進持有（對照）
每個變體各跑「現金 0%」與「現金領 T-bill」。另附事件研究：VIX 首次 ≥30/≥40 後、首次 ≤14 後的 3/6/12 個月報酬。
"""
import sys, io, json, datetime as dt
import numpy as np, pandas as pd, yfinance as yf
if not isinstance(sys.stdout, io.TextIOWrapper) or (sys.stdout.encoding or "").lower() != "utf-8":
    try: sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)
    except Exception: pass

def dl(sym, start):
    d = yf.download(sym, start=start, auto_adjust=False, progress=False, threads=False)
    if hasattr(d.columns, "levels"): d.columns = [c[0] if isinstance(c, tuple) else c for c in d.columns]
    return d

START = "1990-01-01"
vix = dl("^VIX", START)["Close"].rename("vix")
spx = dl("^GSPC", START)["Close"].rename("spx")
spy = dl("SPY", START)["Adj Close"].rename("spy")
try:
    irx = dl("^IRX", START)["Close"].rename("irx") / 100.0
except Exception:
    irx = pd.Series(dtype=float, name="irx")

def run(px, vix, buy1, buy2, sell, w1, cash_rate=None, trade_lag=1):
    df = pd.concat([px, vix], axis=1).dropna()
    if cash_rate is not None:
        df = df.join(cash_rate.reindex(df.index).ffill().fillna(0.0))
    else:
        df["irx"] = 0.0
    p = df.iloc[:, 0].values; v = df["vix"].values; r = df["irx"].values
    n = len(df)
    inv = 0.0          # 目前投入比例（0, w1, 1）
    units = 0.0; cash = 1.0
    eq = np.zeros(n); pend = []  # 隔日執行佇列
    trades = []; days_in = 0
    for i in range(n):
        # 執行昨天的訊號
        for act in pend:
            if act == "buy1" and inv == 0.0:
                amt = cash * w1; units += amt / p[i]; cash -= amt; inv = w1; trades.append(("buy1", str(df.index[i].date()), p[i]))
            elif act == "buy2" and inv < 1.0:
                units += cash / p[i]; cash = 0.0; inv = 1.0; trades.append(("buy2", str(df.index[i].date()), p[i]))
            elif act == "sell" and inv > 0.0:
                cash += units * p[i]; units = 0.0; inv = 0.0; trades.append(("sell", str(df.index[i].date()), p[i]))
        pend = []
        if cash > 0: cash *= (1 + r[i] / 252.0)
        eq[i] = cash + units * p[i]
        if inv > 0: days_in += 1
        # 今天收盤產生訊號
        if inv == 0.0 and v[i] >= buy2: pend = ["buy1", "buy2"]
        elif inv == 0.0 and v[i] >= buy1: pend = ["buy1"]
        elif 0.0 < inv < 1.0 and v[i] >= buy2: pend = ["buy2"]
        elif inv > 0.0 and v[i] <= sell: pend = ["sell"]
    s = pd.Series(eq, index=df.index)
    return s, trades, days_in / n

def bh(px, vix):
    df = pd.concat([px, vix], axis=1).dropna()
    s = df.iloc[:, 0] / df.iloc[0, 0]
    return s

def stats(s):
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    tot = s.iloc[-1] / s.iloc[0] - 1
    cagr = (s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1
    dd = (s / s.cummax() - 1).min()
    dr = s.pct_change().dropna()
    vol = dr.std() * np.sqrt(252)
    sharpe = (dr.mean() * 252) / vol if vol > 0 else 0
    return {"total_pct": round(tot * 100, 1), "cagr_pct": round(cagr * 100, 2), "mdd_pct": round(dd * 100, 1),
            "vol_pct": round(vol * 100, 1), "sharpe": round(sharpe, 2), "years": round(yrs, 1),
            "start": str(s.index[0].date()), "end": str(s.index[-1].date())}

def yearly(s):
    y = s.resample("YE").last(); y0 = s.resample("YE").first()
    out = (y / y0 - 1) * 100
    out.index = out.index.year
    return out.round(1)

def events(px, vix, level, op, horizons=(63, 126, 252)):
    df = pd.concat([px, vix], axis=1).dropna(); v = df["vix"].values; p = df.iloc[:, 0].values
    hits = []; armed = True
    for i in range(1, len(df)):
        cond = v[i] >= level if op == ">=" else v[i] <= level
        prev = v[i-1] >= level if op == ">=" else v[i-1] <= level
        if cond and not prev: hits.append(i)
    res = {}
    for h in horizons:
        rets = [(p[min(i + h, len(p) - 1)] / p[i] - 1) * 100 for i in hits if i + h < len(p)]
        if rets:
            res[f"{h}d"] = {"n": len(rets), "median_pct": round(float(np.median(rets)), 1), "mean_pct": round(float(np.mean(rets)), 1),
                            "win_rate_pct": round(100 * sum(1 for x in rets if x > 0) / len(rets), 0)}
    res["dates"] = [str(df.index[i].date()) for i in hits]
    return res

VARIANTS = {
    "L_literal": (30, 40, 14, 0.5), "A_allin30": (30, 40, 14, 1.0), "B_only40": (40, 40, 14, 1.0),
    "S_25_35_15": (25, 35, 15, 0.5), "S_30_40_12": (30, 40, 12, 0.5),
}
out = {"asof": str(dt.date.today()), "series": {}}
L = [f"# VIX 擇時回測（{dt.date.today()}）", "",
     "> 規則：收盤 VIX 觸發，隔日收盤成交。L_literal = 原文（30 買半、40 補滿、14 全賣）。BH = 買進持有。",
     "> 兩組資料：^GSPC 價格指數 1990 起（不含股息）、SPY 含息 1993 起。現金分「0%」與「領 3 個月 T-bill」。", ""]
for label, px in (("GSPC_1990", spx), ("SPY_TR_1993", spy)):
    res = {}; bhs = bh(px, vix); res["BH"] = stats(bhs); yb = yearly(bhs)
    L += [f"## {label}", "", "| 變體 | 現金 | 總報酬 | 年化 | 最大回撤 | 波動 | Sharpe | 在市場時間 | 交易次數 | 年度贏 BH |", "|---|---|---|---|---|---|---|---|---|---|"]
    s = res["BH"]; L.append(f"| BH 買進持有 | - | {s['total_pct']:+.0f}% | {s['cagr_pct']:.2f}% | {s['mdd_pct']:.1f}% | {s['vol_pct']:.1f}% | {s['sharpe']} | 100% | 0 | - |")
    for name, (b1, b2, se, w1) in VARIANTS.items():
        for cash_label, cr in (("0%", None), ("T-bill", irx if len(irx) else None)):
            if cash_label == "T-bill" and cr is None: continue
            ser, tr, tim = run(px, vix, b1, b2, se, w1, cr)
            st = stats(ser); ys = yearly(ser)
            beat = int((ys > yb.reindex(ys.index)).sum()); tot_y = int(len(ys))
            key = f"{name}|{cash_label}"; res[key] = {**st, "time_in_market_pct": round(tim * 100, 1), "trades": len(tr),
                                                        "years_beat_bh": f"{beat}/{tot_y}", "trade_log": tr}
            L.append(f"| {name} | {cash_label} | {st['total_pct']:+.0f}% | {st['cagr_pct']:.2f}% | {st['mdd_pct']:.1f}% | {st['vol_pct']:.1f}% | {st['sharpe']} | {tim*100:.0f}% | {len(tr)} | {beat}/{tot_y} |")
    # 年度表（原文變體 vs BH）
    ser, tr, _ = run(px, vix, 30, 40, 14, 0.5, irx if len(irx) else None)
    ys = yearly(ser); comp = pd.DataFrame({"L_literal": ys, "BH": yb.reindex(ys.index)}); comp["diff"] = (comp["L_literal"] - comp["BH"]).round(1)
    L += ["", f"年度報酬（{label}，L_literal 領 T-bill vs BH）：", "", "| 年 | L_literal | BH | 差 |", "|---|---|---|---|"]
    for yr, row in comp.iterrows(): L.append(f"| {yr} | {row['L_literal']:+.1f}% | {row['BH']:+.1f}% | {row['diff']:+.1f} |")
    L += ["", "原文變體交易紀錄：", "", "| 動作 | 日期 | 價格 |", "|---|---|---|"] + [f"| {a} | {d} | {p:,.0f} |" for a, d, p in tr] + [""]
    out["series"][label] = res
ev = {"VIX>=30": events(spx, vix, 30, ">="), "VIX>=40": events(spx, vix, 40, ">="), "VIX<=14": events(spx, vix, 14, "<=")}
out["events"] = ev
L += ["## 事件研究（^GSPC，首次穿越當天起算）", "", "| 事件 | n | 3 個月中位 | 6 個月中位 | 12 個月中位 | 12 個月勝率 |", "|---|---|---|---|---|---|"]
for k, e in ev.items():
    L.append(f"| {k} | {e.get('252d',{}).get('n','-')} | {e.get('63d',{}).get('median_pct','-')}% | {e.get('126d',{}).get('median_pct','-')}% | {e.get('252d',{}).get('median_pct','-')}% | {e.get('252d',{}).get('win_rate_pct','-')}% |")
L.append("")
json.dump(out, io.open("backtest_vix.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
io.open("backtest_vix.md", "w", encoding="utf-8").write("\n".join(L))
print("\n".join(L))

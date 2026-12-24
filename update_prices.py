#!/usr/bin/env python3
"""
Fetch live stock prices and write data.json for the BBD dashboard.
Runs locally or via GitHub Actions on a schedule.
"""

import json
import sys
import time
from zoneinfo import ZoneInfo
from datetime import datetime

try:
    import yfinance as yf
except ImportError:
    print("ERROR: yfinance required. Install with: pip install yfinance")
    sys.exit(1)

# ─── PORTFOLIO DATA ──────────────────────────────────────────────────────────
PORTFOLIO_START_DATE = "2025-08-18"
RESHUFFLE_DATE = "2026-12-24"
ORIGINAL_CAPITAL = 85187.00

QUALITY_SCORES = {
    'NVDA': 85.1, 'V': 79.3, 'LLY': 79.1, 'MA': 78.7, 'NOW': 78.4,
    'AVGO': 73.9, 'ADBE': 73.8, 'MSFT': 71.9, 'GOOGL': 71.5, 'META': 71.2,
    'CRM': 69.1, 'AAPL': 66.9, 'NFLX': 66.7, 'AMZN': 63.3,
}

# 2026-12-24: the 14 earlier stocks were sold and these accounts now hold the
# Legacy fund's individual stocks. Source: Fidelity positions pages, 2026-12-24.
POSITIONS = {
    ('TSLA', '2797'): {'shares': 67,  'avg_cost': 394.53, 'cost_basis': 26433.51},
    ('SPCX', '0309'): {'shares': 173, 'avg_cost': 156.45, 'cost_basis': 27065.85},
    ('AMZN', '0309'): {'shares': 18,  'avg_cost': 209.28, 'cost_basis': 3766.95},
    ('META', '0309'): {'shares': 6,   'avg_cost': 727.86, 'cost_basis': 4367.14},
    ('ANT', '2667'):  {'shares': 233, 'avg_cost': 159.55, 'cost_basis': 37175.15},
    ('SPCX', '2667'): {'shares': 45,  'avg_cost': 156.38, 'cost_basis': 7037.10},
    ('TSLA', '2667'): {'shares': 17,  'avg_cost': 394.57, 'cost_basis': 6707.69},
    ('AAPL', '2667'): {'shares': 14,  'avg_cost': 273.90, 'cost_basis': 3834.60},
    ('GOOGL', '2667'):{'shares': 17,  'avg_cost': 234.63, 'cost_basis': 3988.64},
    ('MSFT', '2667'): {'shares': 10,  'avg_cost': 515.99, 'cost_basis': 5159.94},
}


# Legacy Fund (never-sell holdings). Source: broker positions pages, 2026-12-22.
# One entry per position per broker, so the same ticker can appear at two brokers.
LEGACY_START_DATE = "2026-12-22"
IBKR = 'Interactive Brokers'
SCHWAB = 'Schwab'
# "At 85" projection on the Legacy tab. Rates are a year, after inflation, so
# the results are in today's dollars. No further contributions are assumed.
LEGACY_AT_85_YEAR = 2075
LEGACY_SCENARIOS = [
    ('Cautious', 5.0),
    ('Stock market long run', 7.0),
    ('This mix since 1985', 11.5),
]
LEGACY_AT_85_NOTE = (
    "Projection from past returns, not a forecast. 'This mix since 1985' is what 73.5% Nasdaq 100, "
    "15% S&P 500 and 11.5% Berkshire returned from Oct 1985 to Dec 2026 (about 14.6% a year, or 11.5% "
    "after 2.8% inflation). That period was unusually strong and included a 64% fall. No new money is added. "
    "Income is 4% of the value at 85, taken each year."
)

FID401K = 'Fidelity 401(k)'
FIDIRA = 'Fidelity IRA'
# Lifetime money put in, by sleeve. Discretionary began as the Fidelity accounts ($85,187 from
# 2025-08-18) plus $98,446.51 bought at Interactive Brokers on 2026-12-22. On 2026-12-24 those
# Interactive Brokers stocks were sold for $105,290.74 and the proceeds went into Core, so that
# amount moved from Discretionary's figure to Core's. The two always sum to the cash put in.
LEGACY_PUT_IN = {'Core': 646455.42, 'Discretionary': 78342.77}
# Which sleeve each broker's cash belongs to.
LEGACY_CASH_SLEEVE = {'Interactive Brokers': 'Core', 'Schwab': 'Core',
                      'Fidelity 401(k)': 'Discretionary', 'Fidelity IRA': 'Discretionary'}
# Each child was given two ounces of silver. The date is approximate ("about a month ago").
KID_SILVER = {'ounces': 2, 'date': '2026-11-24', 'ticker': 'SI=F'}
# Cash by broker. A negative figure is a margin loan and is taken off the fund's value.
LEGACY_CASH = {IBKR: 270.47, FID401K: 435.62, FIDIRA: 296.29}
# 2026-12-24: the individual stocks moved from Interactive Brokers to Fidelity.
# The two Fidelity solo 401(k) accounts are confirmed from their positions pages.
# The IRA is confirmed from its positions page too.
# The other Fidelity rows are older shares kept at their original cost basis.
LEGACY_POSITIONS = [
    {'ticker': 'QQQM',  'account': IBKR,   'shares': 1608, 'cost_basis': 443752.00, 'sleeve': 'Core', 'name': 'Invesco Nasdaq 100 ETF'},
    {'ticker': 'QQQM',  'account': SCHWAB, 'shares': 108,  'cost_basis': 29695.68,  'sleeve': 'Core', 'name': 'Invesco Nasdaq 100 ETF'},
    {'ticker': 'VOO',   'account': IBKR,   'shares': 148,  'cost_basis': 98782.00,  'sleeve': 'Core', 'name': 'Vanguard S&P 500 ETF'},
    {'ticker': 'BRK-B', 'account': IBKR,   'shares': 127,  'cost_basis': 74040.00,  'sleeve': 'Core', 'name': 'Berkshire Hathaway B'},
    {'ticker': 'ANT',   'account': FID401K, 'shares': 233, 'cost_basis': 37175.15, 'sleeve': 'Discretionary', 'name': 'Anthropic'},
    {'ticker': 'SPCX',  'account': FID401K, 'shares': 218, 'cost_basis': 34102.95, 'sleeve': 'Discretionary', 'name': 'SpaceX'},
    {'ticker': 'TSLA',  'account': FID401K, 'shares': 17,  'cost_basis': 6707.69,  'sleeve': 'Discretionary', 'name': 'Tesla'},
    {'ticker': 'TSLA',  'account': FIDIRA,  'shares': 67,  'cost_basis': 26433.51, 'sleeve': 'Discretionary', 'name': 'Tesla'},
    {'ticker': 'AAPL',  'account': FID401K, 'shares': 14,  'cost_basis': 3834.60,  'sleeve': 'Discretionary', 'name': 'Apple'},
    {'ticker': 'MSFT',  'account': FID401K, 'shares': 10,  'cost_basis': 5159.94,  'sleeve': 'Discretionary', 'name': 'Microsoft'},
    {'ticker': 'AMZN',  'account': FID401K, 'shares': 18,  'cost_basis': 3766.95,  'sleeve': 'Discretionary', 'name': 'Amazon'},
    {'ticker': 'GOOGL', 'account': FID401K, 'shares': 17,  'cost_basis': 3988.64,  'sleeve': 'Discretionary', 'name': 'Alphabet'},
    {'ticker': 'META',  'account': FID401K, 'shares': 6,   'cost_basis': 4367.14,  'sleeve': 'Discretionary', 'name': 'Meta'},
]


# ---------------------------------------------------------------------------
# Kids tab: each child's custodial (UTMA) account. Update shares, cost_basis
# and cash from a new positions screenshot whenever money is added.
# ---------------------------------------------------------------------------
KIDS_START_DATE = "2026-12-23"
KID_COMPANIES = {
    'AAPL': 'Apple', 'CMG': 'Chipotle', 'F': 'Ford',
    'GOOG': 'Google', 'SBUX': 'Starbucks', 'TSLA': 'Tesla',
    'QQQM': '100 Top Companies', 'VOO': '500 Top Companies',
}
# Funds are drawn as a circle full of small company logos instead of one logo.
KID_FUNDS = {'QQQM': 100, 'VOO': 500}
# "25 years from now" picture: growth a year after inflation, so the answer is in today's money.
KID_FUTURE_YEARS = 25
KID_FUTURE_REAL_RATE = 0.07
KIDS = [
    {'name': 'Levi', 'color': '#ff9f43', 'icon': 'bus', 'cash': 1.05, 'positions': [
        {'ticker': 'AAPL', 'shares': 0.029, 'cost_basis': 9.79},
        {'ticker': 'CMG',  'shares': 0.693, 'cost_basis': 24.98},
        {'ticker': 'F',    'shares': 0.843, 'cost_basis': 9.99},
        {'ticker': 'GOOG', 'shares': 0.035, 'cost_basis': 9.74},
        {'ticker': 'SBUX', 'shares': 0.095, 'cost_basis': 9.99},
        {'ticker': 'TSLA', 'shares': 0.089, 'cost_basis': 34.66},
        {'ticker': 'QQQM', 'shares': 0.18,  'cost_basis': 49.99},
        {'ticker': 'VOO',  'shares': 0.074, 'cost_basis': 49.81},
    ]},
    {'name': 'Sadie', 'color': '#c792ea', 'icon': 'pacifier', 'cash': 0.49, 'positions': [
        {'ticker': 'AAPL', 'shares': 0.074, 'cost_basis': 24.99},
        {'ticker': 'CMG',  'shares': 0.554, 'cost_basis': 19.98},
        {'ticker': 'F',    'shares': 0.421, 'cost_basis': 4.99},
        {'ticker': 'GOOG', 'shares': 0.071, 'cost_basis': 19.76},
        {'ticker': 'TSLA', 'shares': 0.077, 'cost_basis': 30.00},
        {'ticker': 'QQQM', 'shares': 0.18,  'cost_basis': 49.98},
        {'ticker': 'VOO',  'shares': 0.074, 'cost_basis': 49.81},
    ]},
    {'name': 'Gavin', 'color': '#2dd4bf', 'icon': 'liberty', 'cash': 0.48, 'positions': [
        {'ticker': 'AAPL', 'shares': 0.074, 'cost_basis': 24.99},
        {'ticker': 'CMG',  'shares': 0.277, 'cost_basis': 10.00},
        {'ticker': 'F',    'shares': 0.421, 'cost_basis': 4.99},
        {'ticker': 'GOOG', 'shares': 0.071, 'cost_basis': 19.76},
        {'ticker': 'SBUX', 'shares': 0.095, 'cost_basis': 9.99},
        {'ticker': 'TSLA', 'shares': 0.077, 'cost_basis': 30.00},
        {'ticker': 'QQQM', 'shares': 0.18,  'cost_basis': 49.98},
        {'ticker': 'VOO',  'shares': 0.074, 'cost_basis': 49.81},
    ]},
]


def aggregate_positions():
    tickers = {}
    for (ticker, acct), pos in POSITIONS.items():
        if ticker not in tickers:
            tickers[ticker] = {'shares': 0, 'cost_basis': 0, 'score': QUALITY_SCORES.get(ticker, 0)}
        tickers[ticker]['shares'] += pos['shares']
        tickers[ticker]['cost_basis'] += pos['cost_basis']
    for ticker, data in tickers.items():
        data['avg_cost'] = data['cost_basis'] / data['shares'] if data['shares'] > 0 else 0
    return tickers


def fetch_prices(tickers):
    # threads=False avoids yfinance's cache lock errors when many tickers download at once.
    data = yf.download(tickers, period='1d', progress=False, threads=False)
    prices = {}
    for t in tickers:
        try:
            series = data['Close'][t].dropna()
            prices[t] = float(series.iloc[-1]) if len(series) else None
        except (KeyError, IndexError):
            prices[t] = None
    # Retry any ticker the batch missed, one at a time, so a transient failure
    # does not silently drop a holding from the totals.
    for t in tickers:
        for _ in range(3):
            if prices.get(t) is not None:
                break
            try:
                series = yf.Ticker(t).history(period='5d')['Close'].dropna()
                prices[t] = float(series.iloc[-1]) if len(series) else None
            except Exception:
                prices[t] = None
            if prices.get(t) is None:
                time.sleep(2)
    return prices


def build_portfolio_data():
    agg = aggregate_positions()
    total_basis = sum(d['cost_basis'] for d in agg.values())
    prices = fetch_prices(sorted(agg.keys()))

    holdings = []
    total_value = 0
    sorted_tickers = sorted(agg.keys(), key=lambda t: agg[t]['cost_basis'], reverse=True)

    for ticker in sorted_tickers:
        data = agg[ticker]
        price = prices.get(ticker)
        if price is None:
            continue
        current_value = data['shares'] * price
        cost_basis = data['cost_basis']
        gain_loss = current_value - cost_basis
        gain_pct = (gain_loss / cost_basis * 100) if cost_basis > 0 else 0
        total_value += current_value
        holdings.append({
            'ticker': ticker, 'score': data['score'], 'shares': data['shares'],
            'avg_cost': round(data['avg_cost'], 2), 'cost_basis': round(cost_basis, 2),
            'current_price': round(price, 2), 'current_value': round(current_value, 2),
            'gain_loss': round(gain_loss, 2), 'gain_pct': round(gain_pct, 2),
        })

    total_gain = total_value - ORIGINAL_CAPITAL
    total_gain_pct = (total_gain / ORIGINAL_CAPITAL * 100) if ORIGINAL_CAPITAL > 0 else 0
    gain_vs_basis = total_value - total_basis
    gain_vs_basis_pct = (gain_vs_basis / total_basis * 100) if total_basis > 0 else 0

    days_held = (datetime.now() - datetime(2025, 8, 18)).days
    years_held = days_held / 365.25
    cagr = ((total_value / ORIGINAL_CAPITAL) ** (1 / years_held) - 1) * 100 if years_held > 0 else 0

    n_stocks = len(holdings)
    target_weight = 100.0 / n_stocks if n_stocks > 0 else 0
    for h in holdings:
        h['weight'] = round(h['current_value'] / total_value * 100, 2) if total_value > 0 else 0
        h['target_weight'] = round(target_weight, 2)

    return {
        'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'portfolio_start': PORTFOLIO_START_DATE,
        'reshuffle_date': RESHUFFLE_DATE,
        'days_held': days_held,
        'years_held': round(years_held, 2),
        'original_capital': ORIGINAL_CAPITAL,
        'total_cost_basis': round(total_basis, 2),
        'total_value': round(total_value, 2),
        'total_gain': round(total_gain, 2),
        'total_gain_pct': round(total_gain_pct, 2),
        'gain_vs_basis': round(gain_vs_basis, 2),
        'gain_vs_basis_pct': round(gain_vs_basis_pct, 2),
        'cagr': round(cagr, 2),
        'num_stocks': n_stocks,
        'holdings': holdings,
    }


def build_at_85(total_value):
    now = datetime.now()
    years = max(LEGACY_AT_85_YEAR - (now.year + (now.timetuple().tm_yday - 1) / 365.25), 0)
    scenarios = []
    for label, rate in LEGACY_SCENARIOS:
        multiple = (1 + rate / 100) ** years
        scenarios.append({'label': label, 'real_rate': rate, 'multiple': round(multiple, 1),
                          'value': round(total_value * multiple, 0)})
    return {'years': round(years, 1), 'scenarios': scenarios, 'note': LEGACY_AT_85_NOTE}


def build_legacy_data():
    legacy_tickers = sorted({pos['ticker'] for pos in LEGACY_POSITIONS})
    prices = fetch_prices(legacy_tickers)
    holdings = []
    total_value = 0
    total_basis = 0
    for pos in LEGACY_POSITIONS:
        ticker = pos['ticker']
        price = prices.get(ticker)
        if price is None:
            continue
        current_value = pos['shares'] * price
        cost_basis = pos['cost_basis']
        gain_loss = current_value - cost_basis
        total_value += current_value
        total_basis += cost_basis
        holdings.append({
            'ticker': ticker.replace('-', '.'), 'name': pos['name'], 'sleeve': pos['sleeve'],
            'account': pos['account'], 'estimated': bool(pos.get('estimated')),
            'shares': pos['shares'], 'avg_cost': round(cost_basis / pos['shares'], 2),
            'cost_basis': round(cost_basis, 2), 'current_price': round(price, 2),
            'current_value': round(current_value, 2), 'gain_loss': round(gain_loss, 2),
            'gain_pct': round(gain_loss / cost_basis * 100, 2) if cost_basis > 0 else 0,
        })
    for h in holdings:
        h['weight'] = round(h['current_value'] / total_value * 100, 2) if total_value > 0 else 0

    # Weights above are shares of the invested holdings. Cash (a loan when negative)
    # then comes off the fund's value and off the broker that holds it.
    holdings_value = total_value
    cash_total = sum(LEGACY_CASH.values())
    total_value += cash_total

    sleeves = {}
    for h in holdings:
        sl = sleeves.setdefault(h['sleeve'], {'value': 0, 'cost_basis': 0})
        sl['value'] += h['current_value']
        sl['cost_basis'] += h['cost_basis']
    for sl in sleeves.values():
        sl['weight'] = round(sl['value'] / holdings_value * 100, 2) if holdings_value > 0 else 0
        sl['gain_loss'] = round(sl['value'] - sl['cost_basis'], 2)
        sl['value'] = round(sl['value'], 2)
        sl['cost_basis'] = round(sl['cost_basis'], 2)

    accounts = {}
    for h in holdings:
        ac = accounts.setdefault(h['account'], {'value': 0, 'cost_basis': 0})
        ac['value'] += h['current_value']
        ac['cost_basis'] += h['cost_basis']
    for name, ac in accounts.items():
        ac['cash'] = round(LEGACY_CASH.get(name, 0), 2)
        ac['value'] += ac['cash']
    for ac in accounts.values():
        ac['weight'] = round(ac['value'] / total_value * 100, 2) if total_value > 0 else 0
        ac['gain_loss'] = round(ac['value'] - ac['cash'] - ac['cost_basis'], 2)
        ac['value'] = round(ac['value'], 2)
        ac['cost_basis'] = round(ac['cost_basis'], 2)

    start = datetime.strptime(LEGACY_START_DATE, '%Y-%m-%d')
    days_held = max((datetime.now() - start).days, 0)
    years_held = days_held / 365.25
    total_gain = holdings_value - total_basis
    total_gain_pct = (total_gain / total_basis * 100) if total_basis > 0 else 0
    # An annualized rate is not meaningful over a few weeks, so it is withheld for the first 90 days.
    cagr = None
    if days_held >= 90 and total_basis > 0:
        cagr = round(((holdings_value / total_basis) ** (1 / years_held) - 1) * 100, 2)

    # The Fidelity accounts were funded with ORIGINAL_CAPITAL from PORTFOLIO_START_DATE and
    # held other stocks until 2026-12-24, so their gain since then is shown separately.
    fid_value = sum(ac['value'] for name, ac in accounts.items() if name in (FID401K, FIDIRA))
    fid_years = (datetime.now() - datetime.strptime(PORTFOLIO_START_DATE, '%Y-%m-%d')).days / 365.25
    fid_gain = fid_value - ORIGINAL_CAPITAL
    fidelity_history = {
        'start': PORTFOLIO_START_DATE, 'put_in': ORIGINAL_CAPITAL, 'value': round(fid_value, 2),
        'gain': round(fid_gain, 2), 'gain_pct': round(fid_gain / ORIGINAL_CAPITAL * 100, 2),
        'cagr': round(((fid_value / ORIGINAL_CAPITAL) ** (1 / fid_years) - 1) * 100, 2) if fid_years > 0 else None,
    }

    # Lifetime view: value now (with cash) against the money put in, for each sleeve and in total.
    lifetime = {}
    for name, put in LEGACY_PUT_IN.items():
        val = sleeves.get(name, {}).get('value', 0) + sum(
            c for acct, c in LEGACY_CASH.items() if LEGACY_CASH_SLEEVE.get(acct) == name)
        lifetime[name] = {'value': round(val, 2), 'put_in': put, 'gain': round(val - put, 2)}
    put_total = sum(LEGACY_PUT_IN.values())
    lifetime['total'] = {'value': round(total_value, 2), 'put_in': round(put_total, 2),
                         'gain': round(total_value - put_total, 2),
                         'gain_pct': round((total_value - put_total) / put_total * 100, 2)}

    # One snapshot a day, kept inside data.json and read back before the file is rewritten.
    history = {}
    try:
        with open('data.json') as f:
            for point in json.load(f).get('legacy', {}).get('history', []):
                history[point['date']] = point
    except (FileNotFoundError, ValueError, AttributeError, KeyError, TypeError):
        history = {}
    missing = [t for t in legacy_tickers if prices.get(t) is None]
    if not missing:
        today = datetime.now().strftime('%Y-%m-%d')
        history[today] = {'date': today,
                          'core': {'value': lifetime['Core']['value'], 'put_in': lifetime['Core']['put_in']},
                          'disc': {'value': lifetime['Discretionary']['value'], 'put_in': lifetime['Discretionary']['put_in']}}

    # Time-weighted return: each day's growth is measured on the money already there, with
    # any new money counted from the start of the day it arrived, then the days are chained.
    # Adding money therefore does not dilute it.
    def time_weighted(series):
        # Keep the last empty day before money arrived, so the first day's move is counted.
        funded = [i for i, x in enumerate(series) if x[2] > 0]
        if not funded:
            return None, None
        series = series[max(funded[0] - 1, 0):]
        if len(series) < 2:
            return None, None
        growth = 1.0
        for (d0, v0, p0), (d1, v1, p1) in zip(series, series[1:]):
            base = v0 + (p1 - p0)
            if base > 0:
                growth *= v1 / base
        span = (datetime.strptime(series[-1][0], '%Y-%m-%d') - datetime.strptime(series[0][0], '%Y-%m-%d')).days / 365.25
        return round((growth - 1) * 100, 2), (round((growth ** (1 / span) - 1) * 100, 2) if span >= 0.25 else None)

    days = sorted(history)
    for key, name in (('core', 'Core'), ('disc', 'Discretionary')):
        pct, annual = time_weighted([(d, history[d][key]['value'], history[d][key]['put_in']) for d in days])
        lifetime[name]['twr_pct'], lifetime[name]['twr_annual'] = pct, annual
        first = [d for d in days if history[d][key]['put_in'] > 0]
        lifetime[name]['since'] = first[0] if first else None
    pct, annual = time_weighted([(d, history[d]['core']['value'] + history[d]['disc']['value'],
                                 history[d]['core']['put_in'] + history[d]['disc']['put_in']) for d in days])
    lifetime['total']['twr_pct'], lifetime['total']['twr_annual'] = pct, annual

    return {
        'portfolio_start': LEGACY_START_DATE,
        'days_held': days_held,
        'years_held': round(years_held, 2),
        'total_cost_basis': round(total_basis, 2),
        'total_value': round(total_value, 2),
        'holdings_value': round(holdings_value, 2),
        'cash': {k: round(v, 2) for k, v in LEGACY_CASH.items() if v},
        'total_gain': round(total_gain, 2),
        'total_gain_pct': round(total_gain_pct, 2),
        'cagr': cagr,
        'num_positions': len(holdings),
        'missing': [t for t in legacy_tickers if prices.get(t) is None],
        'at_85': build_at_85(total_value),
        'fidelity_history': fidelity_history,
        'lifetime': lifetime,
        'history': [history[d] for d in sorted(history)],
        'today': build_legacy_today(legacy_tickers),
        'sleeves': sleeves,
        'accounts': accounts,
        'holdings': holdings,
    }


def build_kids_data():
    tickers = sorted({p['ticker'] for k in KIDS for p in k['positions']})
    prices = fetch_prices(tickers)
    prev_close, dividends = fetch_kids_extras(tickers)
    silver = fetch_silver()
    kids = []
    for k in KIDS:
        holdings = []
        paid = []
        value = k['cash']
        put_in = k['cash']
        for p in k['positions']:
            price = prices.get(p['ticker'])
            if price is None:
                continue
            cur = p['shares'] * price
            gain = cur - p['cost_basis']
            value += cur
            put_in += p['cost_basis']
            holdings.append({
                'ticker': p['ticker'], 'name': KID_COMPANIES.get(p['ticker'], p['ticker']),
                'fund': KID_FUNDS.get(p['ticker']),
                'day_change': round(p['shares'] * (price - prev_close[p['ticker']]), 4)
                              if prev_close.get(p['ticker']) else 0,
                'shares': p['shares'], 'cost_basis': round(p['cost_basis'], 2),
                'current_price': round(price, 2), 'current_value': round(cur, 2),
                'gain_loss': round(gain, 2),
                'gain_pct': round(gain / p['cost_basis'] * 100, 2) if p['cost_basis'] > 0 else 0,
            })
            # Estimated from the shares held now; the broker statement is the record.
            for date, per_share in dividends.get(p['ticker'], []):
                paid.append({'date': date, 'ticker': p['ticker'],
                             'name': KID_COMPANIES.get(p['ticker'], p['ticker']),
                             'fund': KID_FUNDS.get(p['ticker']),
                             'amount': round(p['shares'] * per_share, 4)})
        # The gift of silver counts toward the child's total: what it was worth when given is
        # money put in, and what it is worth now is its value.
        if silver:
            oz = silver['ounces']
            s_cost, s_cur = oz * silver['then_price'], oz * silver['now_price']
            value += s_cur
            put_in += s_cost
            holdings.append({
                'ticker': 'SILVER', 'name': 'Silver', 'fund': None, 'silver': True,
                'day_change': round(oz * (silver['now_price'] - silver['prev_price']), 4),
                'shares': oz, 'cost_basis': round(s_cost, 2),
                'current_price': silver['now_price'], 'current_value': round(s_cur, 2),
                'gain_loss': round(s_cur - s_cost, 2),
                'gain_pct': round((s_cur - s_cost) / s_cost * 100, 2) if s_cost > 0 else 0,
            })
        paid.sort(key=lambda d: d['date'], reverse=True)
        kids.append({
            'dividends': paid,
            'day_change': round(sum(h['day_change'] for h in holdings), 2),
            'name': k['name'], 'color': k['color'], 'icon': k.get('icon'), 'cash': round(k['cash'], 2),
            'put_in': round(put_in, 2), 'value': round(value, 2),
            'gain': round(value - put_in, 2),
            'gain_pct': round((value - put_in) / put_in * 100, 2) if put_in > 0 else 0,
            'missing': [p['ticker'] for p in k['positions'] if prices.get(p['ticker']) is None],
            'holdings': holdings,
        })

    # One snapshot per day, so each child's value can be charted over time.
    # The history lives inside data.json, so it is read back before the file is rewritten.
    history = {}
    try:
        with open('data.json') as f:
            for point in json.load(f).get('kids', {}).get('history', []):
                history[point['date']] = point['kids']
    except (FileNotFoundError, ValueError, AttributeError, KeyError, TypeError):
        history = {}
    # Days saved before the silver was counted get it added once, at that day's silver price.
    if silver:
        by_date = {h['date']: h['price'] for h in silver['history']}
        for d, entry in history.items():
            past = [by_date[x] for x in sorted(by_date) if x <= d]
            for rec in entry.values():
                if not rec.get('silver') and past:
                    rec['value'] = round(rec['value'] + silver['ounces'] * past[-1], 2)
                    rec['put_in'] = round(rec['put_in'] + silver['ounces'] * silver['then_price'], 2)
                    rec['silver'] = True
    # A day with a missing price would record a false drop, so it is not saved.
    if not any(k['missing'] for k in kids) and silver:
        today = datetime.now().strftime('%Y-%m-%d')
        history[today] = {k['name']: {'value': k['value'], 'put_in': k['put_in'], 'silver': True} for k in kids}

    return {
        'start': KIDS_START_DATE,
        'kids': kids,
        'history': [{'date': d, 'kids': history[d]} for d in sorted(history)],
        'today': build_kids_today(tickers, silver['ounces'] * silver['now_price'] if silver else 0),
        'future': {'years': KID_FUTURE_YEARS, 'real_rate': KID_FUTURE_REAL_RATE},
        'silver': silver,
    }


def fetch_kids_extras(tickers):
    """Yesterday's close (for today's star company) and dividends since the start date."""
    prev_close, dividends = {}, {}
    today_ny = datetime.now(ZoneInfo('America/New_York')).date()
    for t in tickers:
        try:
            tk = yf.Ticker(t)
            # The last 5-minute bar before today (New York date). Daily history can lag a day,
            # which would overstate today's move.
            bars = tk.history(period='5d', interval='5m', auto_adjust=False)['Close'].dropna()
            before = bars[[d.date() < today_ny for d in bars.index]]
            if len(before):
                prev_close[t] = float(before.iloc[-1])
            divs = tk.dividends
            out = []
            for ts, amt in divs.items():
                d = ts.strftime('%Y-%m-%d')
                if d > KIDS_START_DATE and float(amt) > 0:
                    out.append((d, float(amt)))
            dividends[t] = out
        except Exception as e:
            print(f"Extras for {t} failed: {e}")
    return prev_close, dividends


def build_kids_today(tickers, extra=0):
    """Each child's value through the latest trading day, in 5-minute steps (Eastern time).

    It prices the pieces each child holds now at every step of the day, so the
    line shows how today's price moves changed what they own.
    """
    try:
        df = yf.download(tickers, period='1d', interval='5m', progress=False, threads=False)
        close = df['Close'] if 'Close' in df else None
        if close is None or close.empty:
            return None
        if getattr(close.index, 'tz', None) is not None:
            close = close.tz_convert('America/New_York')
        close = close.ffill().bfill()
        if close.isna().any().any():
            return None
        points = []
        for ts, row in close.iterrows():
            vals = {}
            for k in KIDS:
                v = extra + k['cash'] + sum(p['shares'] * float(row[p['ticker']]) for p in k['positions'])
                vals[k['name']] = round(v, 2)
            points.append({'t': ts.strftime('%H:%M'), 'kids': vals})
        return {'date': close.index[-1].strftime('%Y-%m-%d'), 'points': points}
    except Exception as e:
        print(f"Intraday data for the kids chart failed: {e}")
        return None


def build_legacy_today(tickers):
    """The fund's value by sleeve through the latest trading day, in 5-minute steps (Eastern time)."""
    try:
        df = yf.download(tickers, period='1d', interval='5m', progress=False, threads=False)
        close = df['Close'] if 'Close' in df else None
        if close is None or close.empty:
            return None
        if getattr(close.index, 'tz', None) is not None:
            close = close.tz_convert('America/New_York')
        close = close.ffill().bfill()
        if close.isna().any().any():
            return None
        cash = {'Core': 0.0, 'Discretionary': 0.0}
        for acct, c in LEGACY_CASH.items():
            cash[LEGACY_CASH_SLEEVE.get(acct, 'Core')] += c
        points = []
        for ts, row in close.iterrows():
            vals = dict(cash)
            for pos in LEGACY_POSITIONS:
                vals[pos['sleeve']] += pos['shares'] * float(row[pos['ticker']])
            points.append({'t': ts.strftime('%H:%M'), 'core': round(vals['Core'], 2),
                           'disc': round(vals['Discretionary'], 2)})
        return {'date': close.index[-1].strftime('%Y-%m-%d'), 'points': points}
    except Exception as e:
        print(f"Intraday data for the Legacy chart failed: {e}")
        return None


def fetch_silver():
    """Silver price on the gift date and now, from the front futures contract as a stand-in for spot."""
    try:
        h = yf.Ticker(KID_SILVER['ticker']).history(period='6mo')['Close'].dropna()
        days = [d.strftime('%Y-%m-%d') for d in h.index]
        on_or_before = [i for i, d in enumerate(days) if d <= KID_SILVER['date']]
        if not on_or_before:
            return None
        then = float(h.iloc[on_or_before[-1]])
        now = float(h.iloc[-1])
        prev = float(h.iloc[-2]) if len(h) > 1 else now
        return {'ounces': KID_SILVER['ounces'], 'date': KID_SILVER['date'],
                'then_price': round(then, 2), 'now_price': round(now, 2), 'prev_price': round(prev, 2),
                'history': [{'date': d, 'price': round(float(v), 2)}
                            for d, v in zip(days, h.values) if d >= KID_SILVER['date']]}
    except Exception as e:
        print(f"Silver price failed: {e}")
        return None


if __name__ == '__main__':
    print("Fetching prices...")
    data = build_portfolio_data()
    data['legacy'] = build_legacy_data()
    data['kids'] = build_kids_data()
    with open('data.json', 'w') as f:
        json.dump(data, f, indent=2, allow_nan=False)
    print(f"Updated data.json — ${data['total_value']:,.0f} total value, "
          f"+{data['total_gain_pct']:.1f}% return, {data['cagr']:.1f}% CAGR")

# ==============================================================
#  DAILY SCAN SETTINGS  -  edit numbers here, nothing else needed
# ==============================================================

# ---------- General ----------
MIN_PRICE = 30              # ignore stocks below this price (Rs)
HISTORY_DAYS_KEPT = 30      # how many past scans the website keeps
PRICE_DAYS_KEPT = 70        # raw daily price files kept (need ~45 for calculations)

# ---------- LIST 1 : liquidity-based intraday scan ----------
L1_MIN_AVG_VALUE_CR = 50    # average daily traded value (Rs crore, last 20 days)
L1_ATR_MIN = 2.0            # ATR% (14-day) lower limit
L1_ATR_MAX = 4.0            # ATR% upper limit
L1_MIN_REL_VOL = 1.5        # today's volume vs 20-day average
L1_MIN_GAP_PCT = 1.0        # gap up/down at open (%)
L1_NEAR_PDH_PDL_PCT = 0.5   # "near previous day high/low" tolerance (%)
L1_TREND_LOOSE_PCT = 5.0    # longs need 1M return > -5%, shorts < +5%
L1_MAX_STOCKS = 15

# ---------- LIST 2 : your screener (tightened) ----------
L2_MIN_RET_1M = 10.0        # Return over 1 month > 10%
L2_MIN_VOLUME = 100000      # Volume > 1,00,000
L2_MIN_DAILY_VOL = 1.5      # Daily volatility (std dev of daily % moves, 20d) > 1.5
L2_MIN_VALUE_CR = 25        # today's traded value (Rs crore)
L2_MIN_REL_VOL = 1.0        # today's volume vs 20-day average
L2_ATR_MIN = 2.0
L2_ATR_MAX = 4.0
L2_NEED_ABOVE_EMA20 = True
WATCHLIST_A_SIZE = 10
WATCHLIST_B_SIZE = 15

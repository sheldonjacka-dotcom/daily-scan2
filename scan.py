"""
Daily NSE scan for Sheldon.
1. Downloads NSE end-of-day bhavcopy files (keeps ~70 trading days).
2. Calculates List 1, Watchlist A/B (List 2) and the overlap.
3. Saves results for the website (last 30 trading days).

Run:  python scan.py            (normal daily run)
      python scan.py --rebuild  (recalculate all 30 days)
"""
import io
import json
import math
import os
import sys
import time
import zipfile
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import requests

# ---------- login / encryption ----------
# Users come from the GitHub secret SCAN_USERS, one "loginid:password" per line.
# If it is empty, results are saved without a lock (old behaviour).
import base64
import hashlib
import secrets
try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    AESGCM = None
PBKDF2_ROUNDS = 200000


def _users():
    raw = os.environ.get("SCAN_USERS", "")
    out = []
    for line in raw.replace(",", "\n").splitlines():
        line = line.strip()
        if ":" in line:
            uid, pw = line.split(":", 1)
            if uid.strip() and pw:
                out.append((uid.strip().lower(), pw))
    return out


_b64 = lambda b: base64.b64encode(b).decode()


class Locker:
    def __init__(self, users):
        self.key = AESGCM.generate_key(bit_length=256)
        self.entries = []
        for uid, pw in users:
            salt = secrets.token_bytes(16)
            kek = hashlib.pbkdf2_hmac("sha256", f"{uid}:{pw}".encode(), salt, PBKDF2_ROUNDS, 32)
            iv = secrets.token_bytes(12)
            wk = AESGCM(kek).encrypt(iv, self.key, None)
            self.entries.append({"salt": _b64(salt), "iv": _b64(iv), "wk": _b64(wk)})

    def seal(self, obj):
        iv = secrets.token_bytes(12)
        ct = AESGCM(self.key).encrypt(iv, json.dumps(obj, separators=(",", ":")).encode(), None)
        return {"locked": 1, "iv": _b64(iv), "ct": _b64(ct)}

    def keyfile(self):
        return {"rounds": PBKDF2_ROUNDS, "users": self.entries}

sys.path.insert(0, os.path.dirname(__file__))
import config as C  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))   # all files sit in the main folder
PRICE_DIR = os.path.join(ROOT, "prices")
OUT_DIR = os.path.join(ROOT, "data")
SCAN_DIR = os.path.join(OUT_DIR, "scans")
IST = timezone(timedelta(hours=5, minutes=30))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/all-reports",
}
ETF_WORDS = ("BEES", "ETF", "IETF", "NIFTY", "SENSEX", "LIQUID", "GILT", "SDL")
ETF_EXACT = {"TATAGOLD", "TATSILV", "SILVERADD", "GOLDADD", "PVTBANKADD",
             "PVTBANIETF", "LIQUIDCASE", "MON100", "MAFANG", "HNGSNGBEES"}


# ------------------------------------------------------------------ download
def _session():
    s = requests.Session()
    s.headers.update(HEADERS)
    try:
        s.get("https://www.nseindia.com", timeout=15)
    except Exception:
        pass
    return s


def _parse_udiff(raw: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        df = pd.read_csv(z.open(z.namelist()[0]))
    df = df[df["SctySrs"].astype(str).str.strip() == "EQ"]
    df = df[df["ISIN"].astype(str).str.startswith("INE")]  # equities only, no ETFs
    return pd.DataFrame({
        "symbol": df["TckrSymb"].astype(str).str.strip(),
        "open": df["OpnPric"], "high": df["HghPric"], "low": df["LwPric"],
        "close": df["ClsPric"], "prev_close": df["PrvsClsgPric"],
        "volume": df["TtlTradgVol"], "value": df["TtlTrfVal"],
    })


def _parse_old(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df["SERIES"] = df["SERIES"].astype(str).str.strip()
    df = df[df["SERIES"] == "EQ"]
    df["SYMBOL"] = df["SYMBOL"].astype(str).str.strip()
    df = df[~df["SYMBOL"].isin(ETF_EXACT)]
    df = df[~df["SYMBOL"].apply(lambda s: any(w in s for w in ETF_WORDS))]
    num = lambda c: pd.to_numeric(df[c].astype(str).str.strip(), errors="coerce")
    return pd.DataFrame({
        "symbol": df["SYMBOL"], "open": num("OPEN_PRICE"), "high": num("HIGH_PRICE"),
        "low": num("LOW_PRICE"), "close": num("CLOSE_PRICE"),
        "prev_close": num("PREV_CLOSE"), "volume": num("TTL_TRD_QNTY"),
        "value": num("TURNOVER_LACS") * 1e5,
    })


def download_day(s, d: date):
    """Return a DataFrame for trading day d, or None (holiday / not yet published)."""
    urls = [
        (f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_"
         f"{d:%Y%m%d}_F_0000.csv.zip", _parse_udiff),
        (f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_"
         f"{d:%d%m%Y}.csv", _parse_old),
    ]
    for url, parser in urls:
        for attempt in range(3):
            try:
                r = s.get(url, timeout=30)
                if r.status_code == 404:
                    break
                if r.status_code == 200 and len(r.content) > 1000:
                    df = parser(r.content)
                    if len(df) > 500:
                        return df
                    break
            except Exception as e:  # network hiccup -> retry
                print(f"  retry {d} ({e.__class__.__name__})")
            time.sleep(2 + attempt * 3)
    return None


def update_prices():
    os.makedirs(PRICE_DIR, exist_ok=True)
    have = {f[:10] for f in os.listdir(PRICE_DIR) if f.endswith(".csv")}
    today = datetime.now(IST).date()
    first_run = len(have) < 45
    look_back = 110 if first_run else 12
    s = _session()
    added = 0
    for i in range(look_back, -1, -1):
        d = today - timedelta(days=i)
        if d.weekday() >= 5 or d.isoformat() in have:
            continue
        df = download_day(s, d)
        if df is not None:
            df.to_csv(os.path.join(PRICE_DIR, f"{d.isoformat()}.csv"), index=False)
            added += 1
            print(f"  downloaded {d}  ({len(df)} stocks)")
        time.sleep(0.7)
    files = sorted(f for f in os.listdir(PRICE_DIR) if f.endswith(".csv"))
    for f in files[:-C.PRICE_DAYS_KEPT]:
        os.remove(os.path.join(PRICE_DIR, f))
    print(f"Price files: {min(len(files), C.PRICE_DAYS_KEPT)} (new: {added})")
    return added


# ------------------------------------------------------------------ calculations
def load_prices():
    frames = []
    for f in sorted(os.listdir(PRICE_DIR)):
        if f.endswith(".csv"):
            df = pd.read_csv(os.path.join(PRICE_DIR, f))
            df["date"] = f[:10]
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def is_circuit(r):
    if r["high"] == r["low"]:
        return True
    chg = abs(r["chg"])
    at_band = any(abs(chg - b) <= 0.06 for b in (2, 5, 10, 20))
    stuck = (r["chg"] > 0 and r["close"] >= r["high"]) or (r["chg"] < 0 and r["close"] <= r["low"])
    return at_band and stuck


def metrics_for(g: pd.DataFrame):
    """g = one stock's rows sorted by date, last row = scan day."""
    if len(g) < 22:
        return None
    t = g.iloc[-1]
    p = g.iloc[-2]
    past = g.iloc[-21:-1]
    avg_vol = past["volume"].mean()
    avg_val = past["value"].mean() / 1e7
    if avg_vol <= 0 or t["close"] <= 0 or t["prev_close"] <= 0:
        return None
    hi, lo, cl = g["high"].values, g["low"].values, g["close"].values
    tr = [max(hi[i] - lo[i], abs(hi[i] - cl[i - 1]), abs(lo[i] - cl[i - 1])) for i in range(1, len(g))]
    atr = sum(tr[-14:]) / 14
    rets = pd.Series(cl).pct_change().dropna().iloc[-20:] * 100
    ema20 = pd.Series(cl).ewm(span=20, adjust=False).mean().iloc[-1]
    rng = t["high"] - t["low"]
    return {
        "sym": t["symbol"],
        "close": round(float(t["close"]), 2),
        "chg": round((t["close"] / t["prev_close"] - 1) * 100, 2),
        "gap": round((t["open"] / t["prev_close"] - 1) * 100, 2),
        "atrp": round(atr / t["close"] * 100, 2),
        "dvol": round(float(rets.std()), 2),
        "rvol": round(t["volume"] / avg_vol, 2),
        "val": round(t["value"] / 1e7, 1),
        "avgval": round(avg_val, 1),
        "volume": int(t["volume"]),
        "ret1m": round((cl[-1] / cl[-22] - 1) * 100, 2),
        "ema20": round(float(ema20), 2),
        "pdh": float(p["high"]), "pdl": float(p["low"]),
        "high": float(t["high"]), "low": float(t["low"]),
        "rangepos": round((t["close"] - t["low"]) / rng, 2) if rng > 0 else 0.5,
    }


def build_scan(all_px: pd.DataFrame, scan_date: str):
    px = all_px[all_px["date"] <= scan_date].sort_values(["symbol", "date"])
    rows = []
    for _, g in px.groupby("symbol", sort=False):
        if g["date"].iloc[-1] != scan_date:
            continue
        m = metrics_for(g)
        if m:
            rows.append(m)
    df = pd.DataFrame(rows)
    if df.empty:
        return None
    df["circuit"] = df.apply(is_circuit, axis=1)
    base = df[(df["close"] >= C.MIN_PRICE) & (~df["circuit"])]

    # ---- LIST 1
    tol = C.L1_NEAR_PDH_PDL_PCT / 100
    near_hi = base["close"] >= base["pdh"] * (1 - tol)
    near_lo = base["close"] <= base["pdl"] * (1 + tol)
    gap_ok = base["gap"].abs() >= C.L1_MIN_GAP_PCT
    l1 = base[(base["avgval"] >= C.L1_MIN_AVG_VALUE_CR)
              & base["atrp"].between(C.L1_ATR_MIN, C.L1_ATR_MAX)
              & (base["rvol"] >= C.L1_MIN_REL_VOL)
              & (gap_ok | near_hi | near_lo)].copy()
    l1["side"] = l1.apply(lambda r: "LONG" if r["chg"] >= 0 else "SHORT", axis=1)
    l1 = l1[((l1["side"] == "LONG") & (l1["ret1m"] > -C.L1_TREND_LOOSE_PCT))
            | ((l1["side"] == "SHORT") & (l1["ret1m"] < C.L1_TREND_LOOSE_PCT))]
    l1["score"] = l1["rvol"].clip(upper=5) * l1["val"].apply(lambda v: math.log10(v + 1))
    l1 = l1.sort_values("score", ascending=False).head(C.L1_MAX_STOCKS)

    # ---- LIST 2 (your screener, tightened)
    l2 = base[(base["ret1m"] > C.L2_MIN_RET_1M)
              & (base["volume"] > C.L2_MIN_VOLUME)
              & (base["dvol"] > C.L2_MIN_DAILY_VOL)
              & (base["val"] >= C.L2_MIN_VALUE_CR)
              & (base["rvol"] >= C.L2_MIN_REL_VOL)
              & base["atrp"].between(C.L2_ATR_MIN, C.L2_ATR_MAX)].copy()
    if C.L2_NEED_ABOVE_EMA20:
        l2 = l2[l2["close"] > l2["ema20"]]
    l2["score"] = l2["rvol"].clip(upper=5) * l2["val"].apply(lambda v: math.log10(v + 1)) \
        * (1 + l2["ret1m"].clip(upper=40) / 100)
    l2 = l2.sort_values("score", ascending=False)
    wa = l2.head(C.WATCHLIST_A_SIZE)
    wb = l2.iloc[C.WATCHLIST_A_SIZE:C.WATCHLIST_A_SIZE + C.WATCHLIST_B_SIZE]
    l2_syms = set(wa["sym"]) | set(wb["sym"])
    overlap = [s for s in l1["sym"] if s in l2_syms]

    cols = ["sym", "close", "chg", "gap", "atrp", "dvol", "rvol", "val", "avgval", "ret1m"]
    rec = lambda d, extra=(): json.loads(d[cols + list(extra)].to_json(orient="records"))
    return {
        "date": scan_date,
        "generated": datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST"),
        "universe": int(len(base)),
        "list1": rec(l1, ["side"]),
        "watchA": rec(wa),
        "watchB": rec(wb),
        "overlap": overlap,
    }


# ------------------------------------------------------------------ main
def main():
    rebuild = "--rebuild" in sys.argv
    print("Updating NSE price files...")
    if "--no-download" not in sys.argv:
        update_prices()
    px = load_prices()
    if px.empty:
        print("No price data available - NSE download failed.")
        sys.exit(1)
    dates = sorted(px["date"].unique())
    usable = dates[21:]  # need 21 prior days for averages
    targets = usable[-C.HISTORY_DAYS_KEPT:]
    os.makedirs(SCAN_DIR, exist_ok=True)
    users = _users()
    locker = None
    if users:
        if AESGCM is None:
            print("cryptography package missing - add it to requirements.txt")
            sys.exit(1)
        locker = Locker(users)
        rebuild = True  # new key every run -> re-lock all files
        print(f"Login lock ON for {len(users)} user(s)")
    wrap = (lambda o: locker.seal(o)) if locker else (lambda o: o)
    done = {f[:10] for f in os.listdir(SCAN_DIR)}
    for d in targets:
        if d in done and not rebuild and d != targets[-1]:
            continue
        res = build_scan(px, d)
        if res:
            with open(os.path.join(SCAN_DIR, f"{d}.json"), "w") as f:
                json.dump(wrap(res), f, separators=(",", ":"))
            print(f"  scan {d}: L1={len(res['list1'])} A={len(res['watchA'])} "
                  f"B={len(res['watchB'])} both={len(res['overlap'])}")
    keep = set(targets)
    for f in os.listdir(SCAN_DIR):
        if f[:10] not in keep:
            os.remove(os.path.join(SCAN_DIR, f))
    with open(os.path.join(OUT_DIR, "index.json"), "w") as f:
        json.dump(wrap({"dates": sorted(keep, reverse=True),
                        "updated": datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")}), f)
    keys_path = os.path.join(OUT_DIR, "keys.json")
    if locker:
        with open(keys_path, "w") as f:
            json.dump(locker.keyfile(), f)
    elif os.path.exists(keys_path):
        os.remove(keys_path)
    print("Done.")


if __name__ == "__main__":
    main()

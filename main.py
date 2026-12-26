import os
import json
import time
import logging
import threading
import datetime
import requests
import webview
import yfinance as yf
from bs4 import BeautifulSoup

# ─────────────────────────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────
# Paths
# ─────────────────────────────────────────────────────────────────
APP_DIR             = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE         = os.path.join(APP_DIR, 'config.json')
NAME_CACHE_FILE     = os.path.join(APP_DIR, 'name_cache.json')
SCREENER_CACHE_FILE = os.path.join(APP_DIR, 'screener_cache.json')

DEFAULT_WATCHLIST = ["2330.TW", "2317.TW", "0050.TW", "2454.TW"]

BOT_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/124.0.0.0 Safari/537.36'
    ),
    'Referer': 'https://fund.bot.com.tw/z/index.htm',
    'Accept-Language': 'zh-TW,zh;q=0.9',
}
BOT_BASE = 'https://fund.bot.com.tw'

MAX_RETRIES = 3
RETRY_DELAY = 1.5   # seconds between retries

# ─────────────────────────────────────────────────────────────────
# Utility helpers
# ─────────────────────────────────────────────────────────────────

def _bot_get(path: str):
    """GET a fund.bot.com.tw page with retry + sleep; return parsed soup or None."""
    url = BOT_BASE + path
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = requests.get(url, headers=BOT_HEADERS, timeout=15)
            resp.encoding = 'big5'
            if resp.status_code == 200 and resp.text.strip():
                return BeautifulSoup(resp.text, 'html.parser')
            logger.warning(f"[bot_get] attempt {attempt} empty response for {path}")
        except Exception as exc:
            logger.warning(f"[bot_get] attempt {attempt} error: {exc}")
        if attempt < MAX_RETRIES:
            time.sleep(RETRY_DELAY)
    logger.error(f"[bot_get] all {MAX_RETRIES} attempts failed for {path}")
    return None


def _parse_num(text: str):
    """Parse comma-formatted number; return float or None."""
    t = text.replace(',', '').replace(' ', '').replace('\xa0', '').replace('元', '').strip()
    try:
        return float(t)
    except ValueError:
        return None


def _today_str() -> str:
    return datetime.date.today().strftime('%Y-%m-%d')


# ─────────────────────────────────────────────────────────────────
# Screener cache
# ─────────────────────────────────────────────────────────────────

def _load_screener_cache() -> dict:
    try:
        if os.path.exists(SCREENER_CACHE_FILE):
            with open(SCREENER_CACHE_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def _save_screener_cache(data: dict):
    try:
        with open(SCREENER_CACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as exc:
        logger.error(f"Failed saving screener cache: {exc}")


# ─────────────────────────────────────────────────────────────────
# Step 1 – Volume INCREASE leaders (單日成交量增加前20名)
# Uses fund.bot.com.tw 量增排行 (a=BV → 當日成交量增加排行)
# ─────────────────────────────────────────────────────────────────

def _fetch_top_volume_increase(top_n: int = 20) -> list:
    """
    Return up to top_n stocks ranked by single-day volume INCREASE
    (今日成交量 vs 昨日成交量 增加最多者).
    Page: fund.bot.com.tw /z/zg/zg_B_0_1.djhtm  (量增排行, 上市)
    Falls back to /z/zg/zg_BE_0_1.djhtm (量大) if BV is unavailable.
    """
    results = []

    # Try "量增排行" (zg_B_0_1.djhtm) first, then fallback to "量大排行" (zg_BE_0_1.djhtm)
    for endpoint in ['/z/zg/zg_B_0_1.djhtm', '/z/zg/zg_BE_0_1.djhtm']:
        soup = _bot_get(endpoint)
        if not soup:
            continue

        # Map headers to indices dynamically
        header_tr = soup.select_one('#oScrollMenu')
        headers = []
        if header_tr:
            headers = [td.text.strip() for td in header_tr.find_all(['td', 'th'])]

        name_idx = 1
        price_idx = 2
        vol_today_idx = 5
        vol_prev_idx = None
        vol_diff_idx = None

        for idx, h in enumerate(headers):
            if "股票" in h or "名稱" in h:
                name_idx = idx
            elif "收盤" in h:
                price_idx = idx
            elif "今" in h or "成交" in h:
                vol_today_idx = idx
            elif "昨" in h:
                vol_prev_idx = idx
            elif "差" in h or "增" in h:
                vol_diff_idx = idx

        rows = soup.select('tr')
        for row in rows:
            cells = row.find_all('td')
            if len(cells) < 3:
                continue

            # Check if first cell is a number (名次)
            rank_text = cells[0].text.strip()
            if not rank_text.isdigit():
                continue

            link = cells[name_idx].find('a') if name_idx < len(cells) else None
            if not link:
                continue

            raw_text = link.text.strip()
            parts = raw_text.split()
            if len(parts) < 2:
                continue
            code = parts[0]
            name = ' '.join(parts[1:])

            # Only 4-digit codes (普通股, exclude ETF/warrant)
            if not code.isdigit() or len(code) != 4:
                continue

            symbol = code + '.TW'

            price = _parse_num(cells[price_idx].text) if price_idx < len(cells) else 0.0
            vol_today = _parse_num(cells[vol_today_idx].text) if vol_today_idx < len(cells) else 0.0

            vol_prev = None
            if vol_prev_idx is not None and vol_prev_idx < len(cells):
                vol_prev = _parse_num(cells[vol_prev_idx].text)

            vol_diff = None
            if vol_diff_idx is not None and vol_diff_idx < len(cells):
                vol_diff = _parse_num(cells[vol_diff_idx].text)

            # Compute difference if not directly available
            if vol_diff is None and vol_prev is not None:
                vol_diff = vol_today - vol_prev

            vol_increase_pct = None
            if vol_prev and vol_prev > 0 and vol_diff is not None:
                vol_increase_pct = (vol_diff / vol_prev) * 100
            elif vol_prev is None:
                vol_diff = 0.0
                vol_increase_pct = 0.0

            results.append({
                'symbol': symbol,
                'code': code,
                'name': name,
                'price': price or 0.0,
                'volume': vol_today,
                'vol_prev': vol_prev,
                'vol_increase': vol_diff,
                'vol_increase_pct': vol_increase_pct,
            })

            if len(results) >= top_n:
                break

        if results:
            break

    return results



# ─────────────────────────────────────────────────────────────────
# Step 2 – Technical: weekly low base period via yfinance
# ─────────────────────────────────────────────────────────────────

def _check_low_base_weekly(symbol: str) -> bool:
    """
    True if stock is in a 'low base period':
      - Current price is in lower 45% of 52-week range
      - 8-week weekly close volatility (std/mean) < 8%  → 走勢穩健
    """
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            ticker = yf.Ticker(symbol)
            hist_1y = ticker.history(period='1y', interval='1wk')
            if not hist_1y.empty:
                break
            logger.warning(f"[tech] {symbol} empty weekly history attempt {attempt}")
        except Exception as exc:
            logger.warning(f"[tech] {symbol} attempt {attempt} error: {exc}")
        if attempt < MAX_RETRIES:
            time.sleep(RETRY_DELAY)
    else:
        return False

    closes = hist_1y['Close'].dropna()
    if len(closes) < 8:
        return False

    hi52 = closes.max()
    lo52 = closes.min()
    current = closes.iloc[-1]
    rng = hi52 - lo52
    if rng == 0:
        return False

    pct_from_low = (current - lo52) / rng   # 0 = at 52w-low, 1 = at 52w-high
    if pct_from_low > 0.45:
        return False

    recent_8 = closes.iloc[-8:]
    volatility = recent_8.std() / recent_8.mean()
    if volatility > 0.08:
        return False

    return True


# ─────────────────────────────────────────────────────────────────
# Step 3 – Institutional buying (fund.bot.com.tw zcl)
# ─────────────────────────────────────────────────────────────────

def _check_institutional_buying(code: str) -> bool:
    """
    Return True if the most recent trading day shows:
      外資買賣超 > 0 AND 投信買賣超 > 0 AND 自營商買賣超 > 0
    """
    soup = _bot_get(f'/z/zc/zcl/zcl_{code}.djhtm')
    if not soup:
        return False

    for row in soup.select('tr'):
        cells = row.find_all('td')
        if len(cells) >= 4:
            date_text = cells[0].text.strip()
            if '/' in date_text and date_text[0].isdigit():
                foreign = _parse_num(cells[1].text)
                trust   = _parse_num(cells[2].text)
                dealer  = _parse_num(cells[3].text)
                if foreign is None or trust is None or dealer is None:
                    return False
                return foreign > 0 and trust > 0 and dealer > 0
    return False


# ─────────────────────────────────────────────────────────────────
# Step 4 – Financials
# ─────────────────────────────────────────────────────────────────

def _parse_bot_table(soup) -> dict:
    rows = {}
    if not soup:
        return rows
    # Try modern div.table-row first, then fallback to tr
    row_elements = soup.select('.table-row')
    if not row_elements:
        row_elements = soup.find_all('tr')
    for r in row_elements:
        # Try table-cell class first, then fallback to td/th
        cells = r.select('.table-cell')
        if not cells:
            cells = r.find_all(['td', 'th'])
        if len(cells) < 2:
            continue
        label = cells[0].text.strip()
        vals = [_parse_num(c.text.strip()) for c in cells[1:] if c.text.strip()]
        if label:
            rows[label] = vals
    return rows


def _check_financials(code: str):
    """Returns (passed: bool, reasons: list[str])."""
    reasons = []

    # ── Cash Flow ──
    cf = _parse_bot_table(_bot_get(f'/z/zc/zc3/zc3_{code}.djhtm'))
    cfo_row = cf.get('來自營運之現金流量') or cf.get('營業活動之現金流量') or \
              next((v for k, v in cf.items() if '營運之現金流量' in k or '營業活動' in k), None)
    net_cf_row = cf.get('本期產生現金流量') or cf.get('期末現金及約當現金餘額') or \
                 next((v for k, v in cf.items() if '本期產生現金' in k or '期末現金' in k), None)

    if cfo_row and len(cfo_row) >= 1:
        if cfo_row[0] is None or cfo_row[0] <= 0:
            reasons.append('營運現金流為負')
    else:
        reasons.append('無現金流量資料')

    if net_cf_row and len(net_cf_row) >= 1:
        if net_cf_row[0] is None or net_cf_row[0] <= 0:
            reasons.append('總現金流為負')

    # ── Income Statement ──
    inc = _parse_bot_table(_bot_get(f'/z/zc/zcq/zcq_{code}.djhtm'))
    ni_row = inc.get('歸屬母公司淨利（損）') or inc.get('本期淨利（損）') or \
             next((v for k, v in inc.items() if '母公司淨利' in k or '本期淨利' in k), None)
    if ni_row and len(ni_row) >= 2:
        latest, prev = ni_row[0], ni_row[1]
        if latest is None or prev is None or latest <= prev:
            reasons.append('淨利未上升')
    else:
        reasons.append('無損益表資料')

    # ── Balance Sheet ──
    bs = _parse_bot_table(_bot_get(f'/z/zc/zcp/zcp_{code}.djhtm'))
    total_assets = total_liabilities = None
    for label, vals in bs.items():
        if vals and vals[0] is not None:
            if '資產總' in label or label in ['資產總額', '資產總計']:
                total_assets = vals[0]
            elif '負債總' in label or label in ['負債總額', '負債總計']:
                total_liabilities = vals[0]

    if total_assets and total_liabilities:
        if total_liabilities >= total_assets:
            reasons.append('負債超過資產')
    else:
        reasons.append('無資產負債表資料')

    return len(reasons) == 0, reasons


# ─────────────────────────────────────────────────────────────────
# Step 5 – Sentiment (申報轉讓)
# ─────────────────────────────────────────────────────────────────

def _check_sentiment(code: str):
    """Returns (passed: bool, reason: str)."""
    soup = _bot_get('/z/ze/zei/zei.djhtm')
    if not soup:
        return True, ''   # page unavailable → permissive

    for row in soup.find_all('tr'):
        cells = row.find_all('td')
        if len(cells) < 3:
            continue
        if code in row.text:
            for cell in cells:
                amt = _parse_num(cell.text)
                if amt and amt > 500:   # > 500 張 = large insider sale
                    return False, f'大額申報轉讓 {amt:.0f} 張'
    return True, ''


# ─────────────────────────────────────────────────────────────────
# StockWidgetAPI
# ─────────────────────────────────────────────────────────────────

class StockWidgetAPI:
    def __init__(self):
        # NOTE: Store window via object.__setattr__ with a *private* name so that
        # pywebview's introspector never recurses into the WebView2 COM object,
        # which would cause MemoryError when it serialises the JS-API function list.
        object.__setattr__(self, '_StockWidgetAPI__win', None)
        self._name_cache = self._load_name_cache()
        self._watchlist  = self._load_watchlist()
        # Screener state – JS polls get_screener_status() every 700ms
        self._screener_state = {
            'running': False, 'step': 0, 'msg': '', 'pct': 0,
            # Five independent result tiers
            'tier1': [], 'tier2': [], 'tier3': [], 'tier4': [], 'tier5': [],
        }
        self._screener_lock = threading.Lock()

    def set_window(self, window):
        object.__setattr__(self, '_StockWidgetAPI__win', window)

    # ── Watchlist ─────────────────────────────────────────────────

    def _load_watchlist(self):
        try:
            if os.path.exists(CONFIG_FILE):
                with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f).get('watchlist', DEFAULT_WATCHLIST)
        except Exception as e:
            logger.error(f"Error loading watchlist: {e}")
        return DEFAULT_WATCHLIST

    def _save_watchlist(self):
        try:
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump({'watchlist': self._watchlist}, f, indent=4, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Error saving watchlist: {e}")

    def get_watchlist(self):
        return self._watchlist

    def add_to_watchlist(self, symbol):
        symbol = symbol.strip().upper()
        if not symbol:
            return {'success': False, 'error': '代號不可為空'}
        if symbol in self._watchlist:
            return {'success': False, 'error': f'{symbol} 已在自選股清單中'}

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                ticker = yf.Ticker(symbol)
                hist = ticker.history(period='2d')
                if not hist.empty:
                    break
                logger.warning(f"add_to_watchlist: {symbol} empty attempt {attempt}")
            except Exception as exc:
                logger.warning(f"add_to_watchlist: {symbol} attempt {attempt} error: {exc}")
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY)
        else:
            return {'success': False, 'error': f'找不到股票代號 {symbol}'}

        self._watchlist.append(symbol)
        self._save_watchlist()
        return {'success': True, 'watchlist': self._watchlist}

    def remove_from_watchlist(self, symbol):
        symbol = symbol.strip().upper()
        if symbol in self._watchlist:
            self._watchlist.remove(symbol)
            self._save_watchlist()
            return {'success': True, 'watchlist': self._watchlist}
        return {'success': False, 'error': f'{symbol} 不在自選股清單中'}

    # ── Name Cache ────────────────────────────────────────────────

    def _load_name_cache(self):
        try:
            if os.path.exists(NAME_CACHE_FILE):
                with open(NAME_CACHE_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def _save_name_cache(self):
        try:
            with open(NAME_CACHE_FILE, 'w', encoding='utf-8') as f:
                json.dump(self._name_cache, f, indent=4, ensure_ascii=False)
        except Exception as exc:
            logger.error(f"Error saving name cache: {exc}")

    def _get_company_name(self, symbol: str, ticker) -> str:
        if symbol in self._name_cache:
            return self._name_cache[symbol]
        name = symbol
        try:
            info = ticker.info
            name = info.get('longName') or info.get('shortName') or symbol
            self._name_cache[symbol] = name
            self._save_name_cache()
        except Exception as exc:
            logger.warning(f"Could not fetch company name for {symbol}: {exc}")
        return name

    # ── Stock Quote ───────────────────────────────────────────────

    def get_stock_data(self, symbol):
        symbol = symbol.strip().upper()
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                ticker = yf.Ticker(symbol)
                fast   = ticker.fast_info
                current_price = fast.last_price
                prev_close    = fast.previous_close

                if current_price is None or prev_close is None:
                    hist_1d = ticker.history(period='2d')
                    if hist_1d.empty:
                        raise ValueError('No price data')
                    current_price = hist_1d['Close'].iloc[-1]
                    prev_close    = hist_1d['Close'].iloc[-2] if len(hist_1d) > 1 else current_price

                change     = current_price - prev_close
                change_pct = (change / prev_close) * 100 if prev_close else 0.0

                hist_5d = ticker.history(period='5d', interval='60m')
                history_points = []
                if not hist_5d.empty:
                    history_points = [float(x) for x in hist_5d['Close'].dropna().tolist()]

                company_name = self._get_company_name(symbol, ticker)
                currency = 'TWD' if symbol.endswith('.TW') else (getattr(fast, 'currency', 'USD') or 'USD')

                return {
                    'success': True,
                    'data': {
                        'symbol': symbol,
                        'name':   company_name,
                        'price':  float(current_price),
                        'change': float(change),
                        'change_percent': float(change_pct),
                        'history':  history_points,
                        'currency': currency,
                    }
                }
            except Exception as exc:
                logger.warning(f"get_stock_data {symbol} attempt {attempt} error: {exc}")
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAY)

        return {'success': False, 'error': f'無法取得 {symbol} 行情', 'symbol': symbol}

    # ── Historical chart ──────────────────────────────────────────

    def get_stock_history_detail(self, symbol, period='1mo'):
        symbol = symbol.strip().upper()
        try:
            ticker   = yf.Ticker(symbol)
            interval = '15m' if period == '5d' else ('5m' if period == '1d' else '1d')
            hist     = ticker.history(period=period, interval=interval)
            if hist.empty:
                return {'success': False, 'error': '無歷史資料'}
            labels, prices = [], []
            for idx, row in hist.iterrows():
                fmt = '%m/%d %H:%M' if period in ['1d', '5d'] else '%Y/%m/%d'
                labels.append(idx.strftime(fmt))
                prices.append(float(row['Close']))
            return {'success': True, 'symbol': symbol, 'labels': labels, 'prices': prices}
        except Exception as exc:
            logger.error(f"get_stock_history_detail {symbol}: {exc}")
            return {'success': False, 'error': str(exc)}

    # ── Window Controls ───────────────────────────────────────────

    def minimize_window(self):
        if self.__win: self.__win.minimize()

    def close_window(self):
        if self.__win: self.__win.destroy()

    def toggle_always_on_top(self):
        if self.__win:
            new_state = not self.__win.on_top
            self.__win.on_top = new_state
            return {'success': True, 'on_top': new_state}
        return {'success': False, 'error': 'Window not initialized'}

    def is_always_on_top(self):
        return self.__win.on_top if self.__win else False

    # ── Smart Screener ────────────────────────────────────────────

    def _set_state(self, step: int, msg: str, pct: int):
        with self._screener_lock:
            self._screener_state.update(step=step, msg=msg, pct=pct)

    def get_screener_status(self):
        with self._screener_lock:
            return dict(self._screener_state)

    def run_smart_screener(self):
        """Kick off 5-step screener in background thread."""
        with self._screener_lock:
            if self._screener_state.get('running'):
                return {'success': False, 'error': '選股中，請稍候'}
            self._screener_state = {
                'running': True, 'step': 0, 'msg': '準備開始…', 'pct': 0,
                'tier1': [], 'tier2': [], 'tier3': [], 'tier4': [], 'tier5': [],
            }

        thread = threading.Thread(target=self._screener_thread, daemon=True)
        thread.start()
        return {'success': True}

    @staticmethod
    def _to_dicts(lst: list) -> list:
        return [
            {
                'symbol':  r['symbol'],
                'code':    r['code'],
                'name':    r['name'],
                'price':   r['price'],
                'volume':  r['volume'],
                'vol_increase':     r.get('vol_increase'),
                'vol_increase_pct': r.get('vol_increase_pct'),
            }
            for r in lst
        ]

    def _screener_thread(self):
        today = _today_str()
        try:
            # ── Check today's cache ──────────────────────────────
            cache = _load_screener_cache()
            if cache.get('date') == today:
                logger.info('[screener] using today\'s cache')
                with self._screener_lock:
                    self._screener_state.update(
                        running=False, step=5, pct=100,
                        msg='讀取今日快取完成',
                        tier1=cache.get('tier1', []),
                        tier2=cache.get('tier2', []),
                        tier3=cache.get('tier3', []),
                        tier4=cache.get('tier4', []),
                        tier5=cache.get('tier5', []),
                    )
                return

            # ── Step 1: 成交量增加前20名 ─────────────────────────
            self._set_state(1, '步驟 1/5：抓取單日成交量增加排行…', 5)
            tier5 = _fetch_top_volume_increase(top_n=20)
            if not tier5:
                self._finish_screener([], [], [], [], [], '無法取得成交量增加排行資料', today)
                return
            self._set_state(1, f'步驟 1/5：取得 {len(tier5)} 支量增候選股', 15)
            time.sleep(0.5)

            # ── Step 2: Technical 低基期週線 ─────────────────────
            self._set_state(2, '步驟 2/5：分析技術面（週線低基期）…', 20)
            tier4 = []
            for i, c in enumerate(tier5):
                pct = 20 + int((i / len(tier5)) * 20)
                self._set_state(2, f'步驟 2/5 技術面：{c["name"]} ({i+1}/{len(tier5)})', pct)
                if _check_low_base_weekly(c['symbol']):
                    tier4.append(c)
                time.sleep(0.4)

            self._set_state(2, f'步驟 2/5 完成：{len(tier4)} 支符合低基期', 40)
            time.sleep(0.5)

            # ── Step 3: Institutional 三大法人 ───────────────────
            self._set_state(3, '步驟 3/5：確認三大法人買進…', 45)
            tier3 = []
            for i, c in enumerate(tier4):
                pct = 45 + int((i / max(len(tier4), 1)) * 15)
                self._set_state(3, f'步驟 3/5 籌碼面：{c["name"]} ({i+1}/{len(tier4)})', pct)
                if _check_institutional_buying(c['code']):
                    tier3.append(c)
                time.sleep(RETRY_DELAY)

            self._set_state(3, f'步驟 3/5 完成：{len(tier3)} 支三大法人皆買進', 60)
            time.sleep(0.5)

            # ── Step 4: Financials 財務報表 ──────────────────────
            self._set_state(4, '步驟 4/5：交叉分析財務報表…', 62)
            tier2 = []
            for i, c in enumerate(tier3):
                pct = 62 + int((i / max(len(tier3), 1)) * 20)
                self._set_state(4, f'步驟 4/5 財務面：{c["name"]} ({i+1}/{len(tier3)})', pct)
                passed, reasons = _check_financials(c['code'])
                if passed:
                    tier2.append(c)
                else:
                    logger.info(f"[screener] {c['symbol']} failed financials: {reasons}")
                time.sleep(RETRY_DELAY)

            self._set_state(4, f'步驟 4/5 完成：{len(tier2)} 支財務健全', 82)
            time.sleep(0.5)

            # ── Step 5: Sentiment 消息面 ─────────────────────────
            self._set_state(5, '步驟 5/5：檢查消息面（申報轉讓）…', 85)
            tier1 = []
            for i, c in enumerate(tier2):
                pct = 85 + int((i / max(len(tier2), 1)) * 12)
                self._set_state(5, f'步驟 5/5 消息面：{c["name"]} ({i+1}/{len(tier2)})', pct)
                ok, reason = _check_sentiment(c['code'])
                if ok:
                    tier1.append(c)
                else:
                    logger.info(f"[screener] {c['symbol']} failed sentiment: {reason}")
                time.sleep(0.5)

            self._finish_screener(tier1, tier2, tier3, tier4, tier5, '', today)

        except Exception as exc:
            logger.error(f"[screener] unexpected error: {exc}", exc_info=True)
            with self._screener_lock:
                self._screener_state.update(
                    running=False, step=0, pct=0,
                    msg=f'選股發生錯誤：{exc}',
                    tier1=[], tier2=[], tier3=[], tier4=[], tier5=[],
                )

    def _finish_screener(self, tier1, tier2, tier3, tier4, tier5, msg: str, today: str):
        d1 = self._to_dicts(tier1)
        d2 = self._to_dicts(tier2)
        d3 = self._to_dicts(tier3)
        d4 = self._to_dicts(tier4)
        d5 = self._to_dicts(tier5)

        with self._screener_lock:
            self._screener_state.update(
                running=False, step=5, pct=100,
                msg=msg or '五層篩選完成',
                tier1=d1, tier2=d2, tier3=d3, tier4=d4, tier5=d5,
            )

        _save_screener_cache({
            'date': today,
            'tier1': d1, 'tier2': d2, 'tier3': d3, 'tier4': d4, 'tier5': d5,
        })
        logger.info(f"[screener] done – tier1={len(d1)} tier2={len(d2)} "
                    f"tier3={len(d3)} tier4={len(d4)} tier5={len(d5)}")


# ─────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────

def main():
    api    = StockWidgetAPI()
    ui_htm = os.path.join(APP_DIR, 'ui', 'index.html')

    window = webview.create_window(
        title='台股追蹤器',
        url=ui_htm,
        width=420,
        height=700,
        resizable=False,
        fullscreen=False,
        frameless=True,
        transparent=True,
        on_top=True,
        js_api=api,
    )
    api.set_window(window)
    webview.start(debug=False)


if __name__ == '__main__':
    main()
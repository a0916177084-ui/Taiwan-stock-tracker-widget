// ──────────────────────────────────────────────────
// State
// ──────────────────────────────────────────────────
let watchlist      = [];
let stockData      = {};
let activeSymbol   = null;
let activePeriod   = '5d';
let detailChart    = null;
let updateTimerId  = null;
let isPinned       = true;
let screenerPollId = null;

// ──────────────────────────────────────────────────
// DOM References
// ──────────────────────────────────────────────────
const loadingOverlay     = document.getElementById('loadingOverlay');
const emptyState         = document.getElementById('emptyState');
const watchlistContainer = document.getElementById('watchlistContainer');
const searchForm         = document.getElementById('searchForm');
const searchInput        = document.getElementById('searchInput');
const searchSubmitBtn    = document.getElementById('searchSubmitBtn');
const detailPanel        = document.getElementById('detailPanel');
const detailBackBtn      = document.getElementById('detailBackBtn');
const detailSymbol       = document.getElementById('detailSymbol');
const detailName         = document.getElementById('detailName');
const detailPrice        = document.getElementById('detailPrice');
const detailCurrency     = document.getElementById('detailCurrency');
const detailChangeBadge  = document.getElementById('detailChangeBadge');
const detailChangeValue  = document.getElementById('detailChangeValue');
const detailChangeIcon   = document.getElementById('detailChangeIcon');
const chartLoadingSpinner= document.getElementById('chartLoadingSpinner');
const pinBtn             = document.getElementById('pinBtn');
const refreshBtn         = document.getElementById('refreshBtn');
const minimizeBtn        = document.getElementById('minimizeBtn');
const closeBtn           = document.getElementById('closeBtn');
const toastContainer     = document.getElementById('toastContainer');

const tabBtns        = document.querySelectorAll('.tab-btn');
const panelWatchlist = document.getElementById('panelWatchlist');
const panelScreener  = document.getElementById('panelScreener');

const screenerStart    = document.getElementById('screenerStart');
const screenerProgress = document.getElementById('screenerProgress');
const screenerResults  = document.getElementById('screenerResults');
const runScreenerBtn   = document.getElementById('runScreenerBtn');
const reRunBtn         = document.getElementById('reRunBtn');
const progressMsg      = document.getElementById('progressMsg');
const progressBarFill  = document.getElementById('progressBarFill');

// ──────────────────────────────────────────────────
// API bridge
// ──────────────────────────────────────────────────
function callAPI(method, ...args) {
    return new Promise((resolve, reject) => {
        const invoke = () => window.pywebview.api[method](...args).then(resolve).catch(reject);
        if (window.pywebview && window.pywebview.api && window.pywebview.api[method]) {
            invoke();
        } else {
            window.addEventListener('pywebviewready', invoke, { once: true });
        }
    });
}

// ──────────────────────────────────────────────────
// Init
// ──────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
    setupEventListeners();
    window.addEventListener('pywebviewready', () => {
        callAPI('is_always_on_top').then(onTop => { isPinned = onTop; updatePinUI(); });
        refreshData(true);
    });
    updateTimerId = setInterval(() => { if (watchlist.length > 0) refreshData(false); }, 60000);
});

// ──────────────────────────────────────────────────
// Event Listeners
// ──────────────────────────────────────────────────
function setupEventListeners() {
    // Tabs
    tabBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            tabBtns.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            const tab = btn.dataset.tab;
            panelWatchlist.classList.toggle('active', tab === 'watchlist');
            panelScreener.classList.toggle('active', tab === 'screener');
        });
    });

    // Window controls
    closeBtn.addEventListener('click',    () => callAPI('close_window'));
    minimizeBtn.addEventListener('click', () => callAPI('minimize_window'));
    pinBtn.addEventListener('click',      () => togglePin());
    refreshBtn.addEventListener('click',  () => refreshData(false));

    // Search — auto-append .TW for pure digit codes
    searchForm.addEventListener('submit', e => {
        e.preventDefault();
        let symbol = searchInput.value.trim().toUpperCase();
        if (!symbol) return;
        if (/^\d{4,6}$/.test(symbol)) symbol += '.TW';
        addStock(symbol);
    });

    // Detail back
    detailBackBtn.addEventListener('click', () => {
        detailPanel.classList.remove('show');
        activeSymbol = null;
    });

    // Chart period buttons
    document.querySelectorAll('.chart-period-btn').forEach(btn => {
        btn.addEventListener('click', e => {
            document.querySelectorAll('.chart-period-btn').forEach(b => b.classList.remove('active'));
            e.currentTarget.classList.add('active');
            activePeriod = e.currentTarget.dataset.period;
            if (activeSymbol) loadDetailedChart(activeSymbol, activePeriod);
        });
    });

    // Screener
    runScreenerBtn.addEventListener('click', startScreener);
    reRunBtn.addEventListener('click', () => {
        screenerResults.classList.add('hidden');
        screenerStart.classList.remove('hidden');
    });

    // Tier accordion toggles
    document.querySelectorAll('.tier-toggle').forEach(btn => {
        btn.addEventListener('click', () => {
            const tier = btn.dataset.tier;
            const body = document.getElementById(`tierBody${tier}`);
            const isOpen = !body.classList.contains('collapsed');
            body.classList.toggle('collapsed', isOpen);
            btn.classList.toggle('open', !isOpen);
        });
        // Open tier 1 by default
        if (btn.dataset.tier === '1') {
            btn.classList.add('open');
        }
    });
}

// ──────────────────────────────────────────────────
// Toast
// ──────────────────────────────────────────────────
function showToast(message, type = 'error') {
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    const icon = document.createElement('span');
    icon.className = 'material-symbols-rounded';
    icon.textContent = type === 'success' ? 'check_circle' : 'error';
    const text = document.createElement('span');
    text.textContent = message;
    toast.appendChild(icon);
    toast.appendChild(text);
    toastContainer.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateY(10px)';
        toast.style.transition = 'all 0.3s ease';
        setTimeout(() => toast.remove(), 300);
    }, 3500);
}

// ──────────────────────────────────────────────────
// Pin
// ──────────────────────────────────────────────────
function togglePin() {
    callAPI('toggle_always_on_top').then(res => {
        if (res.success) {
            isPinned = res.on_top;
            updatePinUI();
            showToast(isPinned ? '已開啟視窗置頂' : '已取消視窗置頂', 'success');
        }
    }).catch(err => showToast('切換置頂失敗：' + err));
}
function updatePinUI() {
    pinBtn.classList.toggle('active', isPinned);
    pinBtn.title = isPinned ? '取消視窗置頂' : '固定在最上層';
}

// ──────────────────────────────────────────────────
// Watchlist Refresh
// ──────────────────────────────────────────────────
function refreshData(showSpinner = false) {
    if (showSpinner) loadingOverlay.classList.remove('hidden');
    refreshBtn.classList.add('spinning');

    callAPI('get_watchlist').then(list => {
        watchlist = list;
        if (watchlist.length === 0) {
            loadingOverlay.classList.add('hidden');
            refreshBtn.classList.remove('spinning');
            emptyState.classList.remove('hidden');
            watchlistContainer.innerHTML = '';
            return;
        }
        emptyState.classList.add('hidden');

        const fetchAll = watchlist.map(sym =>
            callAPI('get_stock_data', sym)
                .then(res => { if (res.success) stockData[res.data.symbol] = res.data; })
                .catch(() => {})
        );

        Promise.all(fetchAll).then(() => {
            renderWatchlist();
            if (activeSymbol && stockData[activeSymbol]) updateDetailsUI(stockData[activeSymbol]);
            loadingOverlay.classList.add('hidden');
            refreshBtn.classList.remove('spinning');
        });
    }).catch(err => {
        loadingOverlay.classList.add('hidden');
        refreshBtn.classList.remove('spinning');
        showToast('載入失敗：' + err);
    });
}

// ──────────────────────────────────────────────────
// Render Watchlist
// ──────────────────────────────────────────────────
function renderWatchlist() {
    watchlistContainer.innerHTML = '';
    watchlist.forEach(symbol => {
        const data = stockData[symbol];
        if (!data) return;

        const isUp = data.change >= 0;
        const fmt  = (n, d=2) => new Intl.NumberFormat('zh-TW', { minimumFractionDigits: d, maximumFractionDigits: d }).format(n);
        const pct  = (isUp ? '+' : '') + data.change_percent.toFixed(2) + '%';

        const card = document.createElement('div');
        card.className = `stock-card ${isUp ? 'up' : 'down'}`;
        card.id = `card-${symbol}`;
        card.innerHTML = `
            <div class="card-info">
                <span class="card-symbol">${data.symbol.replace('.TW','')}</span>
                <span class="card-name" title="${data.name}">${data.name}</span>
            </div>
            <div class="card-chart-container">
                <canvas id="sparkline-${symbol}" width="88" height="34"></canvas>
            </div>
            <div class="card-quote">
                <span class="card-price">${fmt(data.price)}</span>
                <div class="card-change-badge">
                    <span class="material-symbols-rounded">${isUp ? 'arrow_drop_up' : 'arrow_drop_down'}</span>
                    <span>${pct}</span>
                </div>
            </div>
            <button class="delete-btn" id="deleteBtn-${symbol}" title="刪除">
                <span class="material-symbols-rounded">delete</span>
            </button>`;

        card.addEventListener('click', e => {
            if (e.target.closest('.delete-btn')) return;
            openDetailsPanel(symbol);
        });
        card.querySelector('.delete-btn').addEventListener('click', e => {
            e.stopPropagation();
            removeStock(symbol);
        });
        watchlistContainer.appendChild(card);

        setTimeout(() => {
            const canvas = document.getElementById(`sparkline-${symbol}`);
            if (canvas) drawSparkline(canvas, data.history, isUp);
        }, 50);
    });
}

// ──────────────────────────────────────────────────
// Sparkline
// ──────────────────────────────────────────────────
function drawSparkline(canvas, points, isUp) {
    if (!points || points.length < 2) return;
    const ctx = canvas.getContext('2d');
    const { width, height } = canvas;
    ctx.clearRect(0, 0, width, height);
    const min = Math.min(...points), max = Math.max(...points);
    const range = max - min === 0 ? 1 : max - min;
    ctx.beginPath();
    ctx.lineWidth = 1.6;
    ctx.strokeStyle = isUp ? '#10b981' : '#ef4444';
    ctx.lineJoin = 'round';
    points.forEach((v, i) => {
        const x = (i / (points.length - 1)) * width;
        const y = height - ((v - min) / range) * (height * 0.76) - height * 0.12;
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.lineTo(width, height); ctx.lineTo(0, height); ctx.closePath();
    const g = ctx.createLinearGradient(0, 0, 0, height);
    g.addColorStop(0, isUp ? 'rgba(16,185,129,.14)' : 'rgba(239,68,68,.14)');
    g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = g; ctx.fill();
}

// ──────────────────────────────────────────────────
// Add / Remove Stock
// ──────────────────────────────────────────────────
function addStock(symbol) {
    searchInput.disabled = searchSubmitBtn.disabled = true;
    callAPI('add_to_watchlist', symbol).then(res => {
        searchInput.disabled = searchSubmitBtn.disabled = false;
        if (res.success) {
            searchInput.value = '';
            showToast(`已新增 ${symbol}`, 'success');
            refreshData(true);
        } else {
            showToast(res.error);
        }
    }).catch(err => {
        searchInput.disabled = searchSubmitBtn.disabled = false;
        showToast('連線錯誤：' + err);
    });
}

function removeStock(symbol) {
    if (!confirm(`確定要刪除 ${symbol.replace('.TW','')} 嗎？`)) return;
    callAPI('remove_from_watchlist', symbol).then(res => {
        if (res.success) { showToast(`已刪除 ${symbol.replace('.TW','')}`, 'success'); refreshData(false); }
        else showToast(res.error);
    }).catch(err => showToast('刪除失敗：' + err));
}

// ──────────────────────────────────────────────────
// Detail Panel
// ──────────────────────────────────────────────────
function openDetailsPanel(symbol) {
    activeSymbol = symbol;
    if (stockData[symbol]) updateDetailsUI(stockData[symbol]);
    document.querySelectorAll('.chart-period-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.period === '5d');
    });
    activePeriod = '5d';
    detailPanel.classList.add('show');
    loadDetailedChart(symbol, activePeriod);
}

function updateDetailsUI(data) {
    detailSymbol.textContent = data.symbol;
    detailName.textContent   = data.name;
    detailCurrency.textContent = `貨幣: ${data.currency}`;
    const isUp = data.change >= 0;
    const fmt  = n => new Intl.NumberFormat('zh-TW', { minimumFractionDigits:2, maximumFractionDigits:2 }).format(n);
    const sign = isUp ? '+' : '';
    detailPrice.textContent       = fmt(data.price);
    detailChangeValue.textContent = `${sign}${fmt(data.change)} (${sign}${data.change_percent.toFixed(2)}%)`;
    detailChangeBadge.className   = `detail-change-badge ${isUp ? 'up' : 'down'}`;
    detailChangeIcon.textContent  = isUp ? 'arrow_drop_up' : 'arrow_drop_down';
}

function loadDetailedChart(symbol, period) {
    chartLoadingSpinner.classList.remove('hidden');
    callAPI('get_stock_history_detail', symbol, period).then(res => {
        chartLoadingSpinner.classList.add('hidden');
        if (res.success) renderChart(res.labels, res.prices, symbol);
        else showToast('取得歷史圖表失敗：' + res.error);
    }).catch(err => {
        chartLoadingSpinner.classList.add('hidden');
        showToast('請求錯誤：' + err);
    });
}

function renderChart(labels, prices, symbol) {
    const ctx = document.getElementById('detailChart').getContext('2d');
    if (detailChart) detailChart.destroy();
    const isUp  = prices[prices.length - 1] >= prices[0];
    const color = isUp ? '#10b981' : '#ef4444';
    const grad  = ctx.createLinearGradient(0, 0, 0, 200);
    grad.addColorStop(0, isUp ? 'rgba(16,185,129,.20)' : 'rgba(239,68,68,.20)');
    grad.addColorStop(1, 'rgba(0,0,0,0)');
    detailChart = new Chart(ctx, {
        type: 'line',
        data: {
            labels,
            datasets: [{
                label: symbol, data: prices,
                borderColor: color, borderWidth: 2,
                pointRadius: 0, pointHoverRadius: 5,
                pointHoverBackgroundColor: color, pointHoverBorderColor: '#fff', pointHoverBorderWidth: 1.5,
                fill: true, backgroundColor: grad, tension: 0.15
            }]
        },
        options: {
            responsive: true, maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: {
                    mode: 'index', intersect: false,
                    backgroundColor: 'rgba(11,15,25,.92)', titleColor: '#94a3b8', bodyColor: '#f8fafc',
                    borderColor: 'rgba(255,255,255,.08)', borderWidth: 1, padding: 8, displayColors: false,
                    callbacks: { label: ctx => `收盤：${ctx.parsed.y.toFixed(2)}` }
                }
            },
            scales: {
                x: { display: false, grid: { display: false } },
                y: { grid: { color: 'rgba(255,255,255,0.04)' }, ticks: { color: '#64748b', font: { size: 10 }, maxTicksLimit: 5 } }
            }
        }
    });
}

// ──────────────────────────────────────────────────
// Smart Screener – start & poll
// ──────────────────────────────────────────────────
function startScreener() {
    runScreenerBtn.disabled = true;
    screenerStart.classList.add('hidden');
    screenerProgress.classList.remove('hidden');
    screenerResults.classList.add('hidden');

    // Reset step UI
    document.querySelectorAll('.step-item').forEach(el => el.classList.remove('active', 'done'));
    progressBarFill.style.width = '0%';
    progressMsg.textContent = '準備中…';

    callAPI('run_smart_screener').then(res => {
        runScreenerBtn.disabled = false;
        if (!res.success) {
            showToast(res.error || '啟動選股失敗');
            screenerStart.classList.remove('hidden');
            screenerProgress.classList.add('hidden');
            return;
        }
        if (screenerPollId) clearInterval(screenerPollId);
        screenerPollId = setInterval(pollScreenerStatus, 700);
    }).catch(err => {
        runScreenerBtn.disabled = false;
        showToast('選股錯誤：' + err);
        screenerStart.classList.remove('hidden');
        screenerProgress.classList.add('hidden');
    });
}

function pollScreenerStatus() {
    callAPI('get_screener_status').then(state => {
        progressBarFill.style.width = state.pct + '%';
        progressMsg.textContent = state.msg || '處理中…';

        const currentStep = state.step;
        document.querySelectorAll('.step-item').forEach(el => {
            const s = parseInt(el.dataset.step);
            el.classList.remove('active', 'done');
            if (s < currentStep) el.classList.add('done');
            else if (s === currentStep) el.classList.add('active');
        });

        if (!state.running) {
            clearInterval(screenerPollId);
            screenerPollId = null;
            showScreenerResults(state);
        }
    }).catch(() => {});
}

// ──────────────────────────────────────────────────
// Show results: 5 tier sections
// ──────────────────────────────────────────────────
function showScreenerResults(state) {
    screenerProgress.classList.add('hidden');
    screenerResults.classList.remove('hidden');

    const tiers = [
        { num: 1, key: 'tier1' },
        { num: 2, key: 'tier2' },
        { num: 3, key: 'tier3' },
        { num: 4, key: 'tier4' },
        { num: 5, key: 'tier5' },
    ];

    tiers.forEach(({ num, key }) => {
        const items  = state[key] || [];
        const cards  = document.getElementById(`tierCards${num}`);
        const empty  = document.getElementById(`tierEmpty${num}`);
        const toggle = document.querySelector(`.tier-toggle[data-tier="${num}"]`);
        const body   = document.getElementById(`tierBody${num}`);

        cards.innerHTML = '';

        if (items.length === 0) {
            cards.classList.add('hidden');
            empty.classList.remove('hidden');
        } else {
            cards.classList.remove('hidden');
            empty.classList.add('hidden');
            items.forEach(item => cards.appendChild(buildStockRow(item)));
        }

        // Auto-expand tier1, collapse others
        if (num === 1) {
            body.classList.remove('collapsed');
            toggle.classList.add('open');
        } else {
            body.classList.add('collapsed');
            toggle.classList.remove('open');
        }
    });
}

function buildStockRow(item) {
    const code  = item.code || item.symbol.replace('.TW', '');
    const price = item.price != null ? item.price.toFixed(2) : '—';
    const vol   = item.volume  ? Math.round(item.volume).toLocaleString('zh-TW') + ' 張' : '—';

    // Volume increase display
    let incHtml = '';
    if (item.vol_increase_pct != null) {
        const inc = item.vol_increase_pct;
        const cls = inc >= 0 ? 'up' : 'down';
        const sign = inc >= 0 ? '▲' : '▼';
        incHtml = `<span class="tsr-inc ${cls}">${sign}${Math.abs(inc).toFixed(1)}%</span>`;
    }

    const row = document.createElement('div');
    row.className = 'tier-stock-row';
    row.innerHTML = `
        <div class="tsr-info">
            <span class="tsr-code">${code} ${item.name}</span>
            <span class="tsr-vol">量: ${vol}</span>
        </div>
        <div class="tsr-nums">
            <span class="tsr-price">$${price}</span>
            ${incHtml}
        </div>
        <button class="add-tier-btn" id="addTier-${code}" title="加入自選股">
            <span class="material-symbols-rounded" style="font-size:13px!important">add</span>自選
        </button>`;

    row.querySelector('.add-tier-btn').addEventListener('click', () => {
        const btn = document.getElementById(`addTier-${code}`);
        btn.disabled = true;
        btn.textContent = '加入中…';
        const sym = item.symbol || (code + '.TW');
        callAPI('add_to_watchlist', sym).then(res => {
            if (res.success) {
                btn.textContent = '✓ 已加入';
                showToast(`${code} 已加入自選股`, 'success');
            } else {
                btn.disabled = false;
                btn.innerHTML = '<span class="material-symbols-rounded" style="font-size:13px!important">add</span>自選';
                showToast(res.error);
            }
        }).catch(err => {
            btn.disabled = false;
            showToast('錯誤：' + err);
        });
    });

    return row;
}

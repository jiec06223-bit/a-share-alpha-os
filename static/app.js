/* ALPHA OS v5.1 — Institutional Quant Workstation + AI Learning & Trade Audit */

const APP = {
  overview: null,
  funnel: null,
  currentStock: null,
  currentSubTab: "industries",
  curveMode: "live",        // "live" | "evo3y"
  homeTradeMode: "evo",     // "evo" | "live" (auto-picks "live" if live trades > 0)
  homeTradeTouched: false,
  reportKind: "daily",      // "daily" | "weekly"
  kbTab: "falsified",       // "falsified" | "lessons" | "graduation"
  evoTradeSource: "evo",    // "evo" | "live"
  evoTradeFilter: "ALL",
  autoRefresh: true,
  countdown: 20,
  timerId: null,
  searchTimer: null,
  klineState: null,
  liveChartState: null,
  evoData: null,
  isCloudStatic: (
    new URLSearchParams(window.location.search).get("cloud") === "1" ||
    /\.(github\.io|pages\.dev|vercel\.app|netlify\.app)$/i.test(window.location.hostname) ||
    window.location.protocol === "file:"
  ),
  cloudSnap: null,
};

const EXIT_REASON_LABELS = {
  TRAILING_STOP: { text: "移动止盈", cls: "badge-up" },
  TAKE_PROFIT: { text: "目标止盈", cls: "badge-up" },
  BREAKEVEN_STOP: { text: "保本出场", cls: "badge-gold" },
  STOP_LOSS: { text: "刚性止损", cls: "badge-down" },
  MAX_HOLD: { text: "到期换仓", cls: "badge-accent" },
  MARKET_BREAK: { text: "大盘破位", cls: "badge-down" },
};

const $ = (id) => document.getElementById(id);

function escHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtPct(v, showPlus = true) {
  const n = Number(v || 0);
  const s = n.toFixed(2) + "%";
  return showPlus && n > 0 ? "+" + s : s;
}

function fmtNum(v, dec = 2) {
  if (v === null || v === undefined || isNaN(Number(v))) return "--";
  return Number(v).toFixed(dec);
}

function fmtYuan(v, dec = 0) {
  const n = Number(v || 0);
  return "¥" + n.toLocaleString("zh-CN", { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

function chgClass(v) {
  const n = Number(v || 0);
  if (n > 0.0001) return "up";
  if (n < -0.0001) return "down";
  return "flat";
}

function isMainBoardSymbol(sym) {
  const s = String(sym || "").toLowerCase();
  return /^sh60\d{4}$/.test(s) || /^sz00\d{4}$/.test(s);
}

function showToast(msg) {
  const el = $("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), 2500);
}

function renderMarkdownLite(mdText) {
  if (!mdText) return `<div class="flat">暂无报告内容</div>`;
  const lines = String(mdText).split(/\r?\n/);
  const out = [];
  let inList = false;

  const fmtInline = (txt) =>
    escHtml(txt)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

  for (const raw of lines) {
    const line = raw.trimEnd();
    if (!line.trim()) {
      if (inList) { out.push("</ul>"); inList = false; }
      continue;
    }
    if (/^---+$/.test(line.trim())) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<hr style="border:none;border-top:1px solid var(--line);margin:10px 0;" />`);
      continue;
    }
    if (line.startsWith("# ")) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h1>${fmtInline(line.slice(2))}</h1>`);
    } else if (line.startsWith("## ")) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h2>${fmtInline(line.slice(3))}</h2>`);
    } else if (line.startsWith("### ")) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h3>${fmtInline(line.slice(4))}</h3>`);
    } else if (line.startsWith("> ")) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<blockquote>${fmtInline(line.slice(2))}</blockquote>`);
    } else if (/^[-*]\s+/.test(line.trim())) {
      if (!inList) { out.push("<ul>"); inList = true; }
      out.push(`<li>${fmtInline(line.trim().replace(/^[-*]\s+/, ""))}</li>`);
    } else {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<p style="margin:4px 0;">${fmtInline(line)}</p>`);
    }
  }
  if (inList) out.push("</ul>");
  return out.join("");
}

function normalizeClientSymbol(raw) {
  const s = String(raw || "").trim().toLowerCase();
  if (/^(sh|sz|bj)\d{6}$/.test(s)) return s;
  const d = s.replace(/\D/g, "");
  if (d.length === 6) {
    if (d.startsWith("92") || d.startsWith("8") || d.startsWith("4")) return "bj" + d;
    if (d.startsWith("6") || d.startsWith("5")) return "sh" + d;
    return "sz" + d;
  }
  return s;
}

function parseBrowserQtVar(sym, rawBody) {
  if (!rawBody || rawBody === "1") return null;
  const p = String(rawBody).split("~");
  if (p.length < 45) return null;
  const bids = [], asks = [];
  for (let i = 0; i < 5; i++) {
    bids.push({ price: Number(p[9 + i * 2] || 0), vol: Number(p[10 + i * 2] || 0) });
    asks.push({ price: Number(p[19 + i * 2] || 0), vol: Number(p[20 + i * 2] || 0) });
  }
  const bt = bids.reduce((a, x) => a + x.vol, 0), at = asks.reduce((a, x) => a + x.vol, 0);
  const outer = Number(p[7] || 0), inner = Number(p[8] || 0);
  return {
    symbol: sym, code: p[2], name: p[1],
    price: Number(p[3] || 0), prev_close: Number(p[4] || 0), open: Number(p[5] || 0),
    change: Number(p[31] || 0), change_pct: Number(p[32] || 0),
    high: Number(p[33] || 0), low: Number(p[34] || 0), volume: Number(p[6] || 0),
    outer_vol: outer, inner_vol: inner,
    active_buy_ratio: (outer + inner) > 0 ? Number(((outer / (outer + inner)) * 100).toFixed(2)) : 50,
    amount_yi: Number((Number(p[37] || 0) / 10000).toFixed(2)),
    turnover_rate: Number(p[38] || 0), pe_ttm: Number(p[39] || 0),
    amplitude: Number(p[43] || 0), float_mv_yi: Number(p[44] || 0),
    total_mv_yi: Number(p[45] || 0), pb: Number(p[46] || 0),
    vol_ratio: Number(p[49] || 0), timestamp: p[30] || "",
    bids, asks,
    weibi: (bt + at) > 0 ? Number((((bt - at) / (bt + at)) * 100).toFixed(2)) : 0,
  };
}

function fetchBrowserTencentQuotes(symbols) {
  return new Promise((resolve) => {
    if (!symbols || !symbols.length) return resolve({});
    const script = document.createElement("script");
    script.src = `https://qt.gtimg.cn/q=${symbols.join(",")}&_=${Date.now()}`;
    script.charset = "gbk";
    const done = () => {
      script.remove();
      const out = {};
      for (const s of symbols) {
        const val = window["v_" + s];
        if (val) {
          const parsed = parseBrowserQtVar(s, val);
          if (parsed) out[s] = parsed;
        }
      }
      resolve(out);
    };
    script.onload = done;
    script.onerror = () => { script.remove(); resolve({}); };
    document.head.appendChild(script);
  });
}

async function ensureCloudSnapshot(forceReload = false) {
  if (APP.cloudSnap && !forceReload) return APP.cloudSnap;
  const r = await fetch(`./cloud_snapshot.json?t=${Date.now()}`);
  if (!r.ok) throw new Error(`未能加载云端快照 (${r.status})`);
  APP.cloudSnap = await r.json();
  APP.isCloudStatic = true;
  return APP.cloudSnap;
}

async function refreshCloudBrowserLiveTicks() {
  if (!APP.isCloudStatic || !APP.cloudSnap) return;
  const idxSyms = ["sh000001", "sz399001", "sh000300", "sh000852", "bj899050"];
  const posList = APP.cloudSnap.evolution?.sim_portfolio?.live_positions || [];
  const allSyms = Array.from(new Set([...idxSyms, ...posList.map((p) => p.symbol).filter(Boolean)]));
  const liveMap = await fetchBrowserTencentQuotes(allSyms);
  if (!Object.keys(liveMap).length) return;

  const idxD = APP.cloudSnap.overview?.indices_data;
  if (idxD && idxD.indices) {
    idxD.indices = idxD.indices.map((old) => liveMap[old.symbol] ? { ...old, ...liveMap[old.symbol] } : old);
    const sh = liveMap["sh000001"], sz = liveMap["sz399001"], bj = liveMap["bj899050"];
    if (sh && sz) {
      idxD.total_amount_yi = Number(((sh.amount_yi || 0) + (sz.amount_yi || 0) + (bj?.amount_yi || 0)).toFixed(2));
    }
    idxD.session_label = `云端直连 · ${(APP.cloudSnap.generated_at || "").slice(5, 16)}`;
    renderTopTicker(APP.cloudSnap.overview);
  }

  const sp = APP.cloudSnap.evolution?.sim_portfolio;
  if (sp && sp.live_positions && sp.live_positions.length) {
    let hv = 0;
    sp.live_positions = sp.live_positions.map((p) => {
      const q = liveMap[p.symbol];
      if (!q || !q.price) { hv += p.market_value || 0; return p; }
      const mv = Number((q.price * p.shares).toFixed(2));
      hv += mv;
      return {
        ...p, current_price: q.price, day_change_pct: q.change_pct, market_value: mv,
        pnl_pct: Number((((q.price - p.avg_cost) / Math.max(0.01, p.avg_cost)) * 100).toFixed(2)),
        pnl_yuan: Number(((q.price - p.avg_cost) * p.shares).toFixed(2)),
      };
    });
    sp.holdings_val = Number(hv.toFixed(2));
    sp.total_equity = Number(((sp.cash || 0) + hv).toFixed(2));
    sp.live_cum_return_pct = Number((((sp.total_equity / Math.max(1, sp.initial_cash || 100000)) - 1) * 100).toFixed(2));
    if (APP.evoData) renderAutoEvoTab(APP.cloudSnap.evolution);
  }
}

async function handleCloudStaticGet(url) {
  const snap = await ensureCloudSnapshot(false);
  const u = new URL(url, window.location.origin);
  const p = u.pathname;
  if (p === "/api/overview") return snap.overview;
  if (p === "/api/funnel" || p === "/api/scan") return snap.funnel_response;
  if (p === "/api/evolution") return snap.evolution;
  if (p === "/api/evolution/journal") {
    const d = u.searchParams.get("date") || snap.evolution?.journals?.[0]?.date || "";
    return { ok: true, date: d, content: (snap.journal_contents || {})[d] || "暂无该日复盘报告" };
  }
  if (p === "/api/evolution/weekly") {
    const id = u.searchParams.get("id") || snap.evolution?.weekly_reports?.[0]?.id || "";
    return { ok: true, id, content: (snap.weekly_contents || {})[id] || "暂无周度体检报告" };
  }
  if (p === "/api/search") {
    const q = (u.searchParams.get("q") || "").trim().toLowerCase();
    const pool = snap.funnel_response?.picks || [];
    return {
      ok: true,
      items: pool
        .filter((x) => x.code.includes(q) || x.name.toLowerCase().includes(q) || x.symbol.includes(q))
        .slice(0, 8)
        .map((x) => ({ symbol: x.symbol, code: x.code, name: x.name })),
    };
  }
  if (p === "/api/stock") {
    const rawQ = (u.searchParams.get("q") || "").trim();
    const norm = normalizeClientSymbol(rawQ);
    const cached = (snap.stock_snapshots || {})[norm] || (snap.stock_snapshots || {})[rawQ];
    if (cached) {
      const liveMap = await fetchBrowserTencentQuotes([cached.symbol]);
      if (liveMap[cached.symbol]) cached.quote = { ...cached.quote, ...liveMap[cached.symbol] };
      return { ok: true, analysis: cached, macro: snap.overview.macro, market_gate: snap.overview.market_gate };
    }
    const liveMap = await fetchBrowserTencentQuotes([norm]);
    const qt = liveMap[norm];
    if (!qt) throw new Error(`未缓存 ${rawQ} K线，请输入6位主板代码查询实时盘口`);
    const price = qt.price || 10;
    const stop = Number((price * 0.945).toFixed(2)), tgt = Number((price * 1.15).toFixed(2));
    return {
      ok: true, macro: snap.overview.macro, market_gate: snap.overview.market_gate,
      analysis: {
        symbol: norm, code: qt.code, name: qt.name, quote: qt, moneyflow: null, live_flow_today: null,
        alpha_score: 62.0, raw_weighted_score: 62.0, regime_gate: snap.overview.macro.regime_gate, mine_penalty: 0,
        grade: "B", verdict: "实时盘口直连（K线在下次云端跑批后缓存）",
        qualifies_buy: false, swing_pattern: "实时速览", pattern_hit: false, ecological_role: "查询标的",
        matched_sectors: [], mines: [],
        technicals: {
          ma5: price, ma10: price, ma20: price, ma60: price, ma_bull_aligned: true,
          bias5: 0, bias20: 0, dif: 0, dea: 0, macd_hist: 0, macd_signal: "实时报价",
          rsi14: 50, atr14: Number((price * 0.025).toFixed(2)), atr_pct: 2.5,
          pct_5d: 0, pct_10d: 0, pct_20d: 0, pct_30d: 0, recent_lu_days: 0,
          chip_profit_ratio: 50, avg_cost_60d: price, support_20d: stop, resist_20d: tgt,
          key_support: stop, upper_shadow_pct: 0, vp_pattern: "实时直连", chart_bars: [],
        },
        factors: {
          macro: { label: "大盘体制", score: snap.overview.macro.macro_score, weight: 0.22, notes: [snap.overview.macro.regime_name] },
          sentiment: { label: "情绪周期", score: 60, weight: 0.18, notes: [snap.overview.macro.phase_name] },
          industry: { label: "行业主线", score: 60, weight: 0.22, notes: [`PE ${qt.pe_ttm}`] },
          flow: { label: "资金盘口", score: qt.active_buy_ratio, weight: 0.23, notes: [`外盘 ${qt.active_buy_ratio}% · 委比 ${qt.weibi}%`] },
          technical: { label: "技术筹码", score: 60, weight: 0.15, notes: [`换手 ${qt.turnover_rate}% · 量比 ${qt.vol_ratio}`] },
        },
        plan: {
          ideal_entry_lo: Number((price * 0.985).toFixed(2)), ideal_entry_hi: Number((price * 1.005).toFixed(2)),
          no_chase_price: Number((price * 1.02).toFixed(2)), stop_loss: stop, stop_loss_pct: -5.5,
          breakeven_trigger: Number((price * 1.04).toFixed(2)), half_trim_trigger: Number((price * 1.08).toFixed(2)),
          target_1: tgt, target_1_pct: 15.0, target_2: Number((price * 1.2).toFixed(2)), target_2_pct: 20.0,
          rr_ratio: 2.7, est_win_rate_pct: 60.0, ev_pct: 5.1, suggested_position_pct: 0,
          buy_lots_100: 0, buy_amount_yuan: 0, one_lot_cost_yuan: Math.round(price * 100),
          unaffordable_for_capital: false, max_loss_yuan: 0, max_loss_acct_pct: 0,
          t1_playbook: { gap_up: "高开过+4%自动上移成本保本", flat_open: "守住止损沿5日线跟踪", gap_down: "破止损无条件离场" },
          invalidation_triggers: [`跌破止损位 ${stop}`],
        },
      },
    };
  }
  throw new Error(`未知接口: ${p}`);
}

async function apiGet(url) {
  if (APP.isCloudStatic) return handleCloudStaticGet(url);
  try {
    const r = await fetch(url);
    const ct = r.headers.get("content-type") || "";
    if (!r.ok || !ct.includes("application/json")) {
      if (r.status === 404 && url.startsWith("/api/")) {
        APP.isCloudStatic = true;
        return handleCloudStaticGet(url);
      }
      const errData = ct.includes("application/json") ? await r.json() : {};
      throw new Error(errData.error || `请求失败 (${r.status})`);
    }
    const data = await r.json();
    if (data.ok === false) throw new Error(data.error || "请求失败");
    return data;
  } catch (err) {
    if (!APP.cloudSnap && (url === "/api/overview" || url === "/api/evolution")) {
      try {
        await ensureCloudSnapshot(true);
        return handleCloudStaticGet(url);
      } catch {
        throw err;
      }
    }
    throw err;
  }
}

async function apiPost(url, body) {
  if (APP.isCloudStatic) throw new Error("云端静态模式由 GitHub Actions 自动调度执行");
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok || data.ok === false) throw new Error(data.error || `提交失败 (${r.status})`);
  return data;
}

// =========================================================================
// Workspace Navigation
// =========================================================================
window.switchTab = function (tabName) {
  document.querySelectorAll(".nav-item").forEach((btn) => btn.classList.toggle("active", btn.dataset.tab === tabName));
  document.querySelectorAll(".tab-panel").forEach((sec) => sec.classList.toggle("active", sec.id === `tab-${tabName}`));
  if (tabName === "autoevo") {
    if (!APP.evoData) loadAutoEvolution(true);
    else setTimeout(() => drawActiveEquityChart(-1), 25);
  }
  if (tabName === "learning" && !APP.evoData) {
    loadAutoEvolution(true);
  }
  if (tabName === "stock" && !APP.currentStock) {
    const def =
      APP.funnel?.buy_picks?.[0]?.symbol ||
      APP.funnel?.watchlist?.[0]?.symbol ||
      (APP.overview?.sectors?.stock_inflows || []).find((x) => isMainBoardSymbol(x.symbol))?.symbol ||
      "sh600900";
    loadStockAnalysis(def);
  }
  if (tabName === "stock" && APP.currentStock) {
    setTimeout(() => drawKlineCanvas(-1, -1), 25);
  }
};

// =========================================================================
// Top Command Tape & Market Desk (View 3)
// =========================================================================
async function loadOverview(silent = false) {
  try {
    const data = await apiGet("/api/overview");
    APP.overview = data;
    renderTopTicker(data);
    renderGateSummary(data);
    renderMacroCard(data);
    renderSentimentCard(data);
    renderMarketTable();
    renderNewsFeed(data.news);
    updateQuickChipsFromLive(data);
    if (!silent) showToast("全市场实时行情已刷新");
  } catch (err) {
    console.error(err);
    if (!silent) showToast("行情刷新失败: " + err.message);
  }
}

async function loadDailyFunnel(silent = false) {
  if ($("radarList")) $("radarList").innerHTML = `<div class="notice">正在并发运行主板筛选模型...</div>`;
  try {
    const data = await apiGet("/api/funnel");
    APP.funnel = data.funnel;
    renderDailyVerdictBanner(data.market_gate, data.funnel);
    renderRadarList(data.funnel.all_radar || []);
    if (!silent) showToast(data.funnel.action === "BUY" ? "扫描完成：发现主板候选买点" : "扫描完成：门控建议空仓");
  } catch (err) {
    if ($("radarList")) $("radarList").innerHTML = `<div class="notice notice-danger">扫描失败: ${err.message}</div>`;
  }
}

function renderTopTicker(data) {
  const idxD = data.indices_data || {};
  const sessionEl = $("sessionText");
  if (sessionEl) {
    const clean = String(idxD.session_label || "实时").replace(/[☁️🟢🔴🟡⚡]/g, "").trim();
    const hasTime = /\d{2}:\d{2}/.test(clean);
    const tm = (idxD.updated_at || "").slice(-8);
    sessionEl.textContent = (!hasTime && tm) ? `${clean} ${tm}` : clean;
  }

  const keep = ["sh000001", "sz399001", "sh000300"];
  const shortName = { sh000001: "上证", sz399001: "深成", sh000300: "沪深300" };
  const all = idxD.indices || [];
  const list = keep.map((s) => all.find((x) => x.symbol === s)).filter(Boolean);
  const items = [
    `<div class="tape-item">
      <span class="tape-lbl">成交</span>
      <span class="tape-px mono gold">${fmtNum(idxD.total_amount_yi, 0)}亿</span>
    </div>`,
    ...(list.length ? list : all.slice(0, 3)).map((x) => `
      <div class="tape-item">
        <span class="tape-lbl">${shortName[x.symbol] || x.name}</span>
        <span class="tape-px mono">${fmtNum(x.price)}</span>
        <span class="tape-chg mono ${chgClass(x.change_pct)}">${fmtPct(x.change_pct)}</span>
      </div>`),
  ];
  if (idxD.hk_tech_chg !== undefined && Math.abs(Number(idxD.hk_tech_chg || 0)) > 0.0001) {
    items.push(`<div class="tape-item"><span class="tape-lbl">恒科</span><span class="tape-chg mono ${chgClass(idxD.hk_tech_chg)}">${fmtPct(idxD.hk_tech_chg)}</span></div>`);
  }
  if ($("indicesStrip")) $("indicesStrip").innerHTML = items.join("");
}

function renderGateSummary(data) {
  const g = data.market_gate || {};
  const lp = $("gateLightPill");
  if (lp) {
    lp.textContent = String(g.light_label || "检测中").replace(/[🟢🟡🔴]/g, "").trim();
    lp.className = `badge ${g.light === "GREEN" ? "badge-up" : g.light === "RED" ? "badge-down" : "badge-gold"}`;
  }
  if ($("breakerBannerPill")) $("breakerBannerPill").textContent = String(g.breaker_label || "风控正常").replace(/[🟢🟡🔴🛡️]/g, "").trim();
  if ($("gateMaxPosPill")) $("gateMaxPosPill").textContent = `总仓上限 ${g.allowed_max_pos ?? 0}% · 单票 ${g.single_stock_cap ?? 0}%`;
}

function renderDailyVerdictBanner(gate, funnel) {
  const b = $("dailyVerdictBanner");
  if (!b) return;
  b.className = `gate-banner action-${funnel.action}`;
  $("verdictHeadline").textContent = String(funnel.headline || "").replace(/[🟢🟡🔴⚡🛡️🎯]/g, "").trim();
  $("verdictHeadline").className = `gate-headline ${funnel.action === "BUY" ? "up" : "gold"}`;
  $("verdictSubline").textContent = funnel.subline || "";

  const fc = funnel.funnel_counts || {};
  $("funnelStrip").innerHTML = `
    <span>全市场 <b>${fc.market_total || 5500}</b></span>
    <span>›</span>
    <span>主线 <b>${fc.mainline_pool || 0}</b></span>
    <span>›</span>
    <span>零排雷 <b>${fc.zero_mine_passed || 0}</b></span>
    <span>›</span>
    <span>主板可买 <b class="${funnel.action === "BUY" ? "up" : "gold"}">${fc.final_buy_count || 0}</b></span>
  `;

  const area = $("verdictPicksArea");
  const buys = funnel.buy_picks || [], watches = funnel.watchlist || [];
  let html = "";

  if (buys.length) {
    html += `<div class="picks-grid">` + buys.map((x) => `
      <div class="pick-card" onclick="jumpToStock('${x.symbol}')">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <div style="display:flex;align-items:center;gap:8px;">
            <div class="grade-box grade-${x.grade}">${x.grade}</div>
            <div>
              <span style="font-weight:700;">${x.name}</span>
              <span class="mono flat" style="font-size:11px;margin-left:4px;">${x.code}</span>
              <span class="mono ${chgClass(x.change_pct)}" style="font-weight:600;margin-left:6px;">${fmtNum(x.price)} (${fmtPct(x.change_pct)})</span>
            </div>
          </div>
          <span class="badge badge-gold mono">${fmtNum(x.alpha_score, 1)}分</span>
        </div>
        <div class="pick-kv mono">
          <div class="kv-cell"><div class="kv-lbl">低吸区</div><div class="accent">${x.ideal_entry_lo}~${x.ideal_entry_hi}</div></div>
          <div class="kv-cell"><div class="kv-lbl">止损</div><div class="down">${x.stop_loss}</div></div>
          <div class="kv-cell"><div class="kv-lbl">目标1</div><div class="up">${x.target_1}</div></div>
          <div class="kv-cell"><div class="kv-lbl">仓位</div><div class="gold">${x.suggested_position_pct}%·${x.buy_lots_100}手</div></div>
        </div>
      </div>`).join("") + `</div>`;
  }

  if (watches.length) {
    html += `<div class="picks-grid ${buys.length ? "mt-10" : ""}">` + watches.map((w) => `
      <div class="pick-card" onclick="jumpToStock('${w.symbol}')">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span><b>${w.name}</b> <span class="mono" style="font-size:11px;color:var(--text-3);">${w.code}</span></span>
          <span class="mono gold" style="font-weight:600;">${w.alpha_score}分 · <span class="${chgClass(w.change_pct)}">${fmtPct(w.change_pct)}</span></span>
        </div>
        <div class="mono" style="font-size:11px;color:var(--text-3);margin-top:5px;">
          回踩 <b class="accent">${w.ideal_entry_lo}~${w.ideal_entry_hi}</b> · BIAS5 ${fmtPct(w.bias5)}
        </div>
      </div>`).join("") + `</div>`;
  }
  area.innerHTML = html;
}

function renderMacroCard(data) {
  const m = data.macro || {}, g = data.market_gate || {}, idxD = data.indices_data || {};
  $("regimeGatePill").textContent = `${fmtNum(m.regime_gate, 2)}x`;
  $("regimeName").textContent = m.regime_name || "--";
  $("regimeName").className = "regime-val " + (m.regime_code === "M1" || m.regime_code === "M2" ? "up" : m.regime_code === "M4" ? "down" : "gold");
  $("tacticalMode").textContent = m.tactical_mode || "--";
  $("maxPosVal").textContent = `${g.allowed_max_pos ?? 0}%`;
  $("maxPosBar").style.width = `${g.allowed_max_pos ?? 0}%`;

  $("turnoverVal").innerHTML = `<span class="gold">${fmtNum(idxD.projected_amount_yi, 0)}亿</span> <span style="font-size:10.5px;color:var(--text-3);">/ ${fmtNum(idxD.total_amount_yi, 0)}亿</span>`;
  const nf = m.net_sector_flow_yi || 0;
  $("netFlowVal").innerHTML = `<span class="${chgClass(nf)}">${nf >= 0 ? "+" : ""}${fmtNum(nf, 1)}亿</span>`;
  const sp = m.style_spread || 0;
  $("styleSpreadVal").innerHTML = `<span class="mono ${sp > 0.3 ? "gold" : sp < -0.3 ? "accent" : ""}">${sp > 0 ? "+" : ""}${fmtNum(sp, 2)}%</span> <span style="font-size:10.5px;color:var(--text-3);">${sp > 0.35 ? "权重" : sp < -0.35 ? "成长" : "均衡"}</span>`;
  const hkTech = Number(m.hk_tech_chg ?? idxD.hk_tech_chg ?? 0);
  const etf300 = (idxD.etf_watch || []).find((e) => e.symbol === "sh510300");
  $("etfWatchVal").innerHTML = `<span class="${chgClass(hkTech)}">${fmtPct(hkTech)}</span> <span style="font-size:10.5px;color:var(--text-3);">/ ${etf300 ? fmtNum(etf300.amount_yi, 0) + "亿" : "--"}</span>`;

  let alertHtml = `<div class="notice notice-ok">上证${m.above_ma5 ? "站上" : "跌破"} MA5 / ${m.above_ma20 ? "站上" : "跌破"} MA20 · 主线：${(m.main_themes || []).slice(0, 3).join(" · ") || "观察"}</div>`;
  if (m.etf_national_team_signal) alertHtml = `<div class="notice notice-warn"><b>宽基 ETF 放量护盘</b>：指数具托底支撑，避开被虹吸的弱势跟风股。</div>`;
  else if (m.index_distortion_alert) alertHtml = `<div class="notice notice-danger"><b>指数失真</b>：权重撑指数而个股偏弱，严禁追高。</div>`;
  $("macroAlerts").innerHTML = alertHtml;
}

function renderSentimentGaugeSvg(temp) {
  const svg = $("sentimentGaugeSvg");
  if (!svg) return;
  const clamped = Math.max(0, Math.min(100, Number(temp || 0)));
  const r = 42, cx = 60, cy = 58;
  const arc = (a1, a2) => `M ${(cx + r * Math.cos(a1)).toFixed(1)} ${(cy + r * Math.sin(a1)).toFixed(1)} A ${r} ${r} 0 ${a2 - a1 > Math.PI ? 1 : 0} 1 ${(cx + r * Math.cos(a2)).toFixed(1)} ${(cy + r * Math.sin(a2)).toFixed(1)}`;
  const color = clamped >= 78 ? "#a78bfa" : clamped >= 55 ? "#f43f5e" : clamped >= 40 ? "#d9a441" : "#10b981";
  svg.innerHTML = `
    <path d="${arc(Math.PI, 2 * Math.PI)}" fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="7" stroke-linecap="round" />
    <path d="${arc(Math.PI, Math.PI + (clamped / 100) * Math.PI)}" fill="none" stroke="${color}" stroke-width="7" stroke-linecap="round" />
    <text x="${cx}" y="54" text-anchor="middle" fill="#edf2f7" font-family="JetBrains Mono,Consolas,monospace" font-size="20" font-weight="700">${clamped.toFixed(1)}°</text>
    <text x="${cx}" y="72" text-anchor="middle" fill="#64748b" font-size="9.5">SENTIMENT</text>
  `;
}

function renderSentimentCard(data) {
  const m = data.macro || {}, b = data.breadth || {};
  $("phaseBadge").textContent = m.phase_name || "--";
  $("phaseAdvice").textContent = m.phase_advice || "--";
  renderSentimentGaugeSvg(m.sentiment_temp);

  $("limitRatioVal").innerHTML = `<span class="up">${b.limit_up_non_st ?? 0}</span> <span class="flat">/</span> <span class="down">${b.limit_down_non_st ?? 0}</span>`;
  const brRate = Number(b.broken_limit_rate ?? m.broken_limit_rate ?? 0);
  const ylb = Number(b.yesterday_lianban_chg ?? m.yesterday_lianban_chg ?? 0);
  $("relayMicroVal").innerHTML = `<span class="${brRate >= 38 ? "down" : "gold"}">${fmtNum(brRate, 0)}%</span> <span class="flat">/</span> <span class="${chgClass(ylb)}">${fmtPct(ylb)}</span>`;

  const phases = [["P1", "冰点"], ["P2", "试错"], ["P3", "启动"], ["P4", "发酵"], ["P5", "高潮"], ["P6", "分歧"], ["P7", "退潮"]];
  $("phaseStepper").innerHTML = phases.map(([c, l]) => `<div class="phase-pill ${m.phase_code === c ? "active" : ""}">${l}</div>`).join("");

  const tot = Math.max(1, b.total || 1);
  const upW = ((b.up_count || 0) / tot) * 100, flW = ((b.flat_count || 0) / tot) * 100;
  $("breadthUpLbl").textContent = `涨 ${b.up_count} (${b.up_ratio}%)`;
  $("medianBadge").textContent = `中位数 ${fmtPct(b.median_chg)}`;
  $("breadthDownLbl").textContent = `跌 ${b.down_count}`;
  $("breadthUpBar").style.width = upW.toFixed(1) + "%";
  $("breadthFlatBar").style.width = flW.toFixed(1) + "%";
  $("breadthDownBar").style.width = Math.max(0, 100 - upW - flW).toFixed(1) + "%";
}

function renderRadarList(picks) {
  const box = $("radarList");
  if (!box) return;
  const list = (picks || []).filter((p) => isMainBoardSymbol(p.symbol));
  const use = list.length ? list : (picks || []);
  if (!use.length) {
    box.innerHTML = `<div class="notice notice-warn">暂无主板雷达标的</div>`;
    return;
  }
  box.innerHTML = use.slice(0, 10).map((p) => `
    <div class="radar-item" onclick="jumpToStock('${p.symbol}')">
      <div style="display:flex;align-items:center;gap:8px;min-width:0;">
        <div class="grade-box grade-${p.grade}">${p.grade}</div>
        <div style="min-width:0;">
          <div style="font-weight:600;font-size:12.5px;display:flex;align-items:center;gap:5px;">
            <span>${p.name}</span>
            <span class="mono" style="font-size:10.5px;color:var(--text-3);">${p.code}</span>
            ${p.qualifies_buy ? `<span class="badge badge-up" style="padding:0 5px;font-size:10px;">BUY</span>` : ""}
          </div>
          <div class="mono" style="font-size:10.5px;color:var(--text-3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
            BIAS5 ${fmtPct(p.bias5)} · 低吸 ${p.ideal_entry_lo}
          </div>
        </div>
      </div>
      <div class="mono" style="text-align:right;flex-shrink:0;">
        <div style="font-weight:700;font-size:12.5px;">
          <span class="gold">${fmtNum(p.alpha_score, 1)}</span>
          <span class="${chgClass(p.change_pct)}" style="font-size:11.5px;margin-left:5px;">${fmtPct(p.change_pct)}</span>
        </div>
        <div style="font-size:10px;color:var(--text-3);">${p.qualifies_buy ? `${p.suggested_position_pct}%·${p.buy_lots_100}手` : (p.mine_count > 0 ? `排雷 ${p.mine_count}` : "观察")}</div>
      </div>
    </div>`).join("");
}

function renderMarketTable() {
  if (!APP.overview) return;
  const sub = APP.currentSubTab, sec = APP.overview.sectors || {}, br = APP.overview.breadth || {};
  const head = $("marketTableHead"), body = $("marketTableBody");
  if (!head || !body) return;

  if (sub === "industries" || sub === "concepts") {
    const list = sub === "industries" ? (sec.industries || []) : (sec.concepts || []);
    head.innerHTML = `<tr><th>板块</th><th class="num-col">涨幅</th><th class="num-col">5日 / 20日</th><th class="num-col">宽度</th><th class="num-col">主力净流</th><th>领涨核心</th></tr>`;
    body.innerHTML = list.map((x) => {
      const l = x.leader || {};
      return `<tr>
        <td style="font-weight:600;">${x.name}</td>
        <td class="num-col mono ${chgClass(x.change_pct)}" style="font-weight:600;">${fmtPct(x.change_pct)}</td>
        <td class="num-col mono" style="font-size:11px;"><span class="${chgClass(x.d5_pct)}">${fmtPct(x.d5_pct)}</span> / <span class="${chgClass(x.d20_pct)}">${fmtPct(x.d20_pct)}</span></td>
        <td class="num-col mono">${x.breadth_pct}%</td>
        <td class="num-col mono ${chgClass(x.main_net_yi)}">${x.main_net_yi >= 0 ? "+" : ""}${fmtNum(x.main_net_yi, 2)}亿</td>
        <td>${l.name ? `<span class="clickable" onclick="jumpToStock('${l.symbol}')">${l.name}</span> <span class="mono ${chgClass(l.change_pct)}" style="font-size:11px;">${fmtPct(l.change_pct)}</span>` : "--"}</td>
      </tr>`;
    }).join("");
  } else if (sub === "sector_flow") {
    head.innerHTML = `<tr><th>行业</th><th class="num-col">均涨幅</th><th class="num-col">主力净流入</th><th class="num-col">占比</th><th>领涨核心</th></tr>`;
    body.innerHTML = (sec.sector_inflows || []).map((x) => `
      <tr>
        <td style="font-weight:600;">${x.name}</td>
        <td class="num-col mono ${chgClass(x.change_pct)}">${fmtPct(x.change_pct)}</td>
        <td class="num-col mono ${chgClass(x.net_yi)}" style="font-weight:600;">${x.net_yi >= 0 ? "+" : ""}${fmtNum(x.net_yi, 2)}亿</td>
        <td class="num-col mono ${chgClass(x.net_ratio)}">${fmtPct(x.net_ratio)}</td>
        <td><span class="clickable" onclick="jumpToStock('${x.leader_symbol}')">${x.leader_name}</span> <span class="mono ${chgClass(x.leader_chg)}">${fmtPct(x.leader_chg)}</span></td>
      </tr>`).join("");
  } else if (sub === "stock_flow") {
    head.innerHTML = `<tr><th>证券</th><th class="num-col">现价 / 涨幅</th><th class="num-col">主力净流</th><th class="num-col">超大单</th><th class="num-col">成交额</th></tr>`;
    body.innerHTML = (sec.stock_inflows || []).map((x) => `
      <tr>
        <td><span class="clickable" onclick="jumpToStock('${x.symbol}')">${x.name}</span> <span class="mono" style="font-size:10.5px;color:var(--text-3);">${x.code}</span></td>
        <td class="num-col mono">${fmtNum(x.price)} <span class="${chgClass(x.change_pct)}">${fmtPct(x.change_pct)}</span></td>
        <td class="num-col mono up" style="font-weight:600;">+${fmtNum(x.net_yi, 2)}亿</td>
        <td class="num-col mono ${chgClass(x.r0_net_yi)}">${x.r0_net_yi >= 0 ? "+" : ""}${fmtNum(x.r0_net_yi, 2)}亿</td>
        <td class="num-col mono">${fmtNum(x.amount_yi, 2)}亿</td>
      </tr>`).join("");
  } else {
    const list = sub === "gainers" ? (br.top_gainers || []) : (br.top_losers || []);
    head.innerHTML = `<tr><th>证券</th><th class="num-col">现价</th><th class="num-col">涨幅</th><th class="num-col">5日 / 10日</th><th class="num-col">换手 / 成交</th></tr>`;
    body.innerHTML = list.map((x) => `
      <tr>
        <td><span class="clickable" onclick="jumpToStock('${x.symbol}')">${x.name}</span> <span class="mono" style="font-size:10.5px;color:var(--text-3);">${x.code}</span></td>
        <td class="num-col mono">${fmtNum(x.price)}</td>
        <td class="num-col mono ${chgClass(x.change_pct)}" style="font-weight:600;">${fmtPct(x.change_pct)}</td>
        <td class="num-col mono" style="font-size:11px;"><span class="${chgClass(x.d5_pct)}">${fmtPct(x.d5_pct)}</span> / <span class="${chgClass(x.d10_pct)}">${fmtPct(x.d10_pct)}</span></td>
        <td class="num-col mono" style="font-size:11px;">${fmtNum(x.turnover_rate, 1)}% / ${fmtNum(x.amount_yi, 2)}亿</td>
      </tr>`).join("");
  }
}

function renderNewsFeed(news) {
  if (!news) return;
  $("newsBiasBadges").innerHTML = `<span class="badge badge-up mono">催化 ${news.bull_hits || 0}</span><span class="badge badge-down mono">风险 ${news.bear_hits || 0}</span>`;
  const items = news.items || [];
  $("newsFeedList").innerHTML = items.length
    ? items.map((n) => `
      <div class="wire-item ${n.sentiment}">
        <div class="wire-meta">
          <span class="mono">${(n.time || "").slice(-8)}</span>
          ${(n.signals || []).map((s) => `<span class="badge ${n.sentiment === "bull" ? "badge-up" : n.sentiment === "bear" ? "badge-down" : ""}" style="padding:0 5px;font-size:9.5px;">${s}</span>`).join("")}
        </div>
        <div>${n.text}</div>
      </div>`).join("")
    : `<div class="notice">暂无电报</div>`;
}

function updateQuickChipsFromLive(data) {
  const flows = (data.sectors?.stock_inflows || []).filter((x) => isMainBoardSymbol(x.symbol)).slice(0, 4);
  const anchors = [
    { symbol: "sh600900", name: "长江电力" },
    { symbol: "sz002463", name: "沪电股份" },
    { symbol: "sh600036", name: "招商银行" },
    { symbol: "sh600519", name: "贵州茅台" },
  ];
  const seen = new Set(), merged = [];
  for (const x of [...flows, ...anchors]) {
    if (!x.symbol || seen.has(x.symbol) || !isMainBoardSymbol(x.symbol)) continue;
    seen.add(x.symbol);
    merged.push(x);
  }
  if ($("hotQuickChips")) {
    $("hotQuickChips").innerHTML = merged.slice(0, 6).map((x) => `<button class="qchip" onclick="loadStockAnalysis('${x.symbol}')">${x.name} <span class="mono" style="opacity:.55;font-size:10px;">${x.symbol.slice(2)}</span></button>`).join("");
  }
}

// =========================================================================
// View 4: Security Terminal (TradingView K-Line + Level-2 Depth Bars)
// =========================================================================
window.jumpToStock = function (symbol) {
  if (!symbol) return;
  switchTab("stock");
  loadStockAnalysis(symbol);
};

async function loadStockAnalysis(query) {
  const q = (query || "").trim();
  if (!q) return;
  $("stockDirectInput").value = q;
  $("stockTitle").textContent = `正在加载 ${q} ...`;
  try {
    const res = await apiGet(`/api/stock?q=${encodeURIComponent(q)}`);
    APP.currentStock = res.analysis;
    renderStockAnalysis(res.analysis);
  } catch (err) {
    $("stockTitle").textContent = "加载失败";
    showToast("诊断失败: " + err.message);
  }
}

function renderStockAnalysis(a) {
  const q = a.quote, t = a.technicals, p = a.plan;
  const gCol = { S: "#f43f5e", A: "#f43f5e", B: "#d9a441", C: "#38bdf8", D: "#10b981" };
  $("stockScoreCircle").style.borderColor = gCol[a.grade] || "#d9a441";
  $("stockScoreNum").textContent = fmtNum(a.alpha_score, 1);
  $("stockScoreNum").style.color = gCol[a.grade] || "#fff";
  $("stockGradeLbl").textContent = `${a.grade} GRADE`;

  $("stockTitle").textContent = `${a.name} (${a.code})`;
  $("stockPatternPill").textContent = a.swing_pattern;
  $("stockEcoRole").textContent = a.ecological_role;
  $("stockVpPattern").textContent = t.vp_pattern;

  const cls = chgClass(q.change_pct);
  $("stockPriceBig").textContent = fmtNum(q.price);
  $("stockPriceBig").className = `sec-price mono ${cls}`;
  $("stockChgBig").textContent = `${q.change >= 0 ? "+" : ""}${fmtNum(q.change)} (${fmtPct(q.change_pct)})`;
  $("stockChgBig").className = `sec-chg mono ${cls}`;
  $("stockVerdictText").textContent = String(a.verdict || "").replace(/[☁️🟢🟡🔴⚡]/g, "").trim();

  const vwap = q.vwap ? ` · VWAP ${fmtNum(q.vwap)} (${fmtPct(q.vwap_gap_pct)})` : "";
  const dv = a.tushare_dv_ttm ? ` · 股息率 ${fmtNum(a.tushare_dv_ttm, 2)}%` : "";
  $("stockQuickStats").textContent = `成交 ${fmtNum(q.amount_yi)}亿 · 换手 ${fmtNum(q.turnover_rate)}% · 量比 ${fmtNum(q.vol_ratio)} · 单手 ${fmtYuan(p.one_lot_cost_yuan)} · 市值 ${fmtNum(q.float_mv_yi, 0)}亿 · PE ${fmtNum(q.pe_ttm, 1)}${vwap}${dv}`;

  const redWarn = t.pct_10d >= 75 || t.pct_30d >= 150;
  $("techIndicatorsStrip").innerHTML = `
    <div class="kv-cell"><div class="kv-lbl">MA5 / 10 / 20</div><div class="kv-val mono" style="font-size:11.5px;white-space:nowrap;">${t.ma5}/${t.ma10}/${t.ma20}</div></div>
    <div class="kv-cell"><div class="kv-lbl">BIAS5 / RSI14</div><div class="kv-val mono">${fmtPct(t.bias5)} / ${t.rsi14}</div></div>
    <div class="kv-cell"><div class="kv-lbl">60日获利 / 成本</div><div class="kv-val mono">${t.chip_profit_ratio}% / ${t.avg_cost_60d}</div></div>
    <div class="kv-cell"><div class="kv-lbl">10日 / 30日涨幅</div><div class="kv-val mono ${redWarn ? "up" : ""}">${fmtPct(t.pct_10d)} / ${fmtPct(t.pct_30d)}</div></div>
  `;

  $("weibiBadge").textContent = `委比 ${q.weibi >= 0 ? "+" : ""}${q.weibi}% · 外盘 ${q.active_buy_ratio}%`;
  $("weibiBadge").className = `badge mono ${q.weibi >= 0 ? "badge-up" : "badge-down"}`;
  const allVols = [...(q.asks || []), ...(q.bids || [])].map((x) => Number(x.vol || 0));
  const maxObVol = Math.max(1, ...allVols);
  const asksHtml = [...(q.asks || [])].reverse().map((x, idx) => {
    const w = Math.min(100, Math.round((Number(x.vol || 0) / maxObVol) * 100));
    return `<div class="ob-row"><div class="ob-bar ob-bar-ask" style="width:${w}%"></div><span class="flat">卖${5 - idx}</span><span class="mono down">${fmtNum(x.price)}</span><span class="mono">${Math.round(x.vol)}</span></div>`;
  }).join("");
  const bidsHtml = (q.bids || []).map((x, idx) => {
    const w = Math.min(100, Math.round((Number(x.vol || 0) / maxObVol) * 100));
    return `<div class="ob-row"><div class="ob-bar ob-bar-bid" style="width:${w}%"></div><span class="flat">买${idx + 1}</span><span class="mono up">${fmtNum(x.price)}</span><span class="mono">${Math.round(x.vol)}</span></div>`;
  }).join("");
  $("orderBookBox").innerHTML = `<div><div class="kv-lbl" style="margin-bottom:5px;">卖盘五档 (手)</div>${asksHtml}</div><div><div class="kv-lbl" style="margin-bottom:5px;">买盘五档 (手)</div>${bidsHtml}</div>`;

  let mfHtml = "";
  if (a.live_flow_today) {
    const lf = a.live_flow_today;
    mfHtml += `<div class="kv-cell" style="margin-bottom:7px;border-color:var(--up-line);"><div class="kv-lbl">今日主力净流入</div><div class="mono up" style="font-weight:700;">+${fmtNum(lf.net_yi, 2)}亿 · 超大单 ${lf.r0_net_yi >= 0 ? "+" : ""}${fmtNum(lf.r0_net_yi, 2)}亿</div></div>`;
  }
  if (a.moneyflow) {
    const mf = a.moneyflow;
    mfHtml += `<div class="kv-cell"><div class="kv-lbl">结算超大单 (${mf.date})</div><div class="mono" style="font-size:11.5px;">1日 <span class="${chgClass(mf.r0_net_wan)}">${mf.r0_net_wan >= 0 ? "+" : ""}${fmtNum(mf.r0_net_wan / 10000, 2)}亿</span> · 5日 <span class="${chgClass(mf.r0_net_5d_wan)}">${mf.r0_net_5d_wan >= 0 ? "+" : ""}${fmtNum(mf.r0_net_5d_wan / 10000, 2)}亿</span></div></div>`;
  }
  $("moneyflowDetailBox").innerHTML = mfHtml || `<div class="kv-cell"><div class="kv-lbl">内外盘对比</div><div class="mono">外盘 ${Math.round(q.outer_vol)}手 / 内盘 ${Math.round(q.inner_vol)}手</div></div>`;

  renderFactorRadarSvg(a.factors);
  if (a.mines && a.mines.length) {
    $("mineBadge").textContent = `触发 ${a.mines.length} 项排雷 (-${a.mine_penalty})`;
    $("mineBadge").className = "badge badge-up";
    $("mineAuditList").innerHTML = a.mines.map((m) => `<div class="notice notice-danger" style="margin-bottom:5px;padding:6px 8px;"><b>[${m.severity} -${m.penalty}]</b> ${m.msg}</div>`).join("");
  } else {
    $("mineBadge").textContent = "排雷全通过";
    $("mineBadge").className = "badge badge-down";
    $("mineAuditList").innerHTML = `<div class="notice notice-ok">纯主板、非ST、业绩、流动性、乖离与解禁排雷全部通过。</div><div class="mono" style="font-size:11px;color:var(--text-3);margin-top:7px;">原分 ${a.raw_weighted_score} × ${a.regime_gate}x = <b class="gold">${a.alpha_score}</b></div>`;
  }

  $("factorBarsContainer").innerHTML = ["macro", "sentiment", "industry", "flow", "technical"].map((k) => {
    const f = a.factors[k];
    return `
      <div class="fbar-row">
        <div class="fbar-head">
          <span>${f.label} <span class="mono" style="color:var(--text-3);font-size:10.5px;">${(f.weight * 100).toFixed(0)}%</span></span>
          <span class="mono ${f.score >= 70 ? "up" : f.score >= 55 ? "gold" : "flat"}" style="font-weight:700;">${fmtNum(f.score, 1)}</span>
        </div>
        <div class="fbar-track"><div class="fbar-fill" style="width:${f.score}%"></div></div>
        <div class="fbar-note">${(f.notes || []).join("；")}</div>
      </div>`;
  }).join("");

  $("evBadge").textContent = `EV ${p.ev_pct >= 0 ? "+" : ""}${p.ev_pct}% · RR ${p.rr_ratio}:1 · 胜率 ~${p.est_win_rate_pct}%`;
  $("tradingPlanGrid").innerHTML = `
    <div class="plan-cell"><div class="kv-lbl">理想低吸区间 / 禁追</div><div class="kv-val mono accent">${p.ideal_entry_lo}~${p.ideal_entry_hi}</div><div class="fbar-note">禁追 &gt; ${p.no_chase_price}</div></div>
    <div class="plan-cell" style="border-color:var(--down-line);"><div class="kv-lbl">刚性止损位</div><div class="kv-val mono down">${p.stop_loss} (${p.stop_loss_pct}%)</div><div class="fbar-note">ATR14 ${t.atr14} (${t.atr_pct}%)</div></div>
    <div class="plan-cell" style="border-color:var(--line-gold);"><div class="kv-lbl">保本 / 减半锁利</div><div class="kv-val mono gold">${p.breakeven_trigger} / ${p.half_trim_trigger}</div><div class="fbar-note">浮盈达标移保本</div></div>
    <div class="plan-cell" style="border-color:var(--up-line);"><div class="kv-lbl">目标 1 / 目标 2</div><div class="kv-val mono up">${p.target_1} (+${p.target_1_pct}%)</div><div class="fbar-note">目标2 ${p.target_2}</div></div>
    <div class="plan-cell" style="border-color:var(--line-gold);background:rgba(217,164,65,0.05);"><div class="kv-lbl">建议仓位 / 手数</div><div class="kv-val mono gold">${p.suggested_position_pct}% · ${p.buy_lots_100}手</div><div class="fbar-note">${p.buy_lots_100 > 0 ? fmtYuan(p.buy_amount_yuan) : "未达开仓闸门"}</div></div>
    <div class="plan-cell"><div class="kv-lbl">止损最大风险</div><div class="kv-val mono down">${p.buy_lots_100 > 0 ? `${fmtYuan(p.max_loss_yuan)} (${p.max_loss_acct_pct}%)` : "¥0"}</div><div class="fbar-note">严控单笔风险 ≤ 2%</div></div>
  `;

  const pb = p.t1_playbook || {};
  $("t1PlaybookBox").innerHTML = `
    <div class="plan-cell"><b class="up" style="font-size:11.5px;">次日高开</b><div style="font-size:11.5px;color:var(--text-2);margin-top:3px;">${pb.gap_up || ""}</div></div>
    <div class="plan-cell"><b class="gold" style="font-size:11.5px;">次日平开震荡</b><div style="font-size:11.5px;color:var(--text-2);margin-top:3px;">${pb.flat_open || ""}</div></div>
    <div class="plan-cell"><b class="down" style="font-size:11.5px;">次日低开防守</b><div style="font-size:11.5px;color:var(--text-2);margin-top:3px;">${pb.gap_down || ""}</div></div>
  `;
  $("invalidationBox").innerHTML = `<div class="notice notice-warn"><b>逻辑证伪离场：</b>${(p.invalidation_triggers || []).join(" ｜ ")}</div>`;

  APP.klineState = { bars: t.chart_bars || [], plan: p, livePrice: q.price };
  setTimeout(() => drawKlineCanvas(-1, -1), 25);
}

function renderFactorRadarSvg(factors) {
  const svg = $("radarSvg");
  if (!svg) return;
  const keys = ["macro", "sentiment", "industry", "flow", "technical"], labels = ["大盘", "情绪", "主线", "资金", "技术"];
  const cx = 105, cy = 88, R = 56;
  const pt = (i, r) => [cx + R * r * Math.cos(-Math.PI / 2 + (i * 2 * Math.PI) / 5), cy + R * r * Math.sin(-Math.PI / 2 + (i * 2 * Math.PI) / 5)];
  let g = "";
  for (const r of [0.33, 0.66, 1.0]) g += `<polygon points="${keys.map((_, i) => pt(i, r).map((v) => v.toFixed(1)).join(",")).join(" ")}" fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="1" />`;
  for (let i = 0; i < 5; i++) {
    const [x, y] = pt(i, 1), [lx, ly] = pt(i, 1.28);
    g += `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="rgba(255,255,255,0.08)" stroke-width="1" />`;
    g += `<text x="${lx.toFixed(1)}" y="${(ly + 4).toFixed(1)}" text-anchor="middle" fill="#94a3b8" font-size="10.5">${labels[i]}</text>`;
  }
  const pts = keys.map((k, i) => pt(i, Math.max(0.1, (factors[k]?.score || 0) / 100)).map((v) => v.toFixed(1)).join(",")).join(" ");
  svg.innerHTML = `${g}<polygon points="${pts}" fill="rgba(217, 164, 65, 0.22)" stroke="#d9a441" stroke-width="1.8" />`;
}

function drawKlineCanvas(hoverIdx = -1, hoverY = -1) {
  const canvas = $("klineCanvas"), st = APP.klineState;
  if (!canvas || !st || !st.bars || !st.bars.length) return;
  const rect = canvas.parentElement.getBoundingClientRect();
  if (rect.width < 60) return;
  const W = Math.floor(rect.width), H = Math.floor(rect.height), dpr = window.devicePixelRatio || 1;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, W, H);

  const bars = st.bars;
  const padL = 12, padR = 76, padT = 14, padB = 22;
  const plotW = W - padL - padR;
  const priceH = Math.floor((H - padT - padB) * 0.75);
  const volTop = padT + priceH + 8, volH = H - volTop - padB;

  let minP = Infinity, maxP = -Infinity, maxV = 1;
  for (const b of bars) {
    minP = Math.min(minP, b.low, b.ma20 || b.low);
    maxP = Math.max(maxP, b.high, b.ma20 || b.high);
    maxV = Math.max(maxV, b.volume || 1);
  }
  if (st.plan) {
    minP = Math.min(minP, st.plan.stop_loss);
    maxP = Math.max(maxP, st.plan.target_1);
  }
  const span = Math.max(0.01, maxP - minP);
  minP -= span * 0.06; maxP += span * 0.06;

  const yOf = (p) => padT + ((maxP - p) / (maxP - minP)) * priceH;
  const pOf = (y) => maxP - ((y - padT) / priceH) * (maxP - minP);
  const stepX = plotW / bars.length, barW = Math.max(2, Math.min(10, stepX * 0.62));

  ctx.strokeStyle = "rgba(255,255,255,0.045)"; ctx.lineWidth = 1;
  ctx.font = "10px JetBrains Mono, Consolas, monospace"; ctx.fillStyle = "#64748b";
  for (let i = 0; i <= 4; i++) {
    const p = maxP - ((maxP - minP) * i) / 4, y = yOf(p);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.fillText(p.toFixed(2), W - padR + 6, y + 3);
  }
  ctx.strokeStyle = "rgba(255,255,255,0.08)";
  ctx.beginPath(); ctx.moveTo(padL, volTop - 4); ctx.lineTo(W - padR, volTop - 4); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(W - padR, padT); ctx.lineTo(W - padR, H - padB); ctx.stroke();

  bars.forEach((b, i) => {
    const cx = padL + i * stepX + stepX / 2, isUp = b.close >= b.open;
    const col = isUp ? "#f43f5e" : "#10b981";
    ctx.strokeStyle = col; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(cx, yOf(b.high)); ctx.lineTo(cx, yOf(b.low)); ctx.stroke();
    const y1 = yOf(b.open), y2 = yOf(b.close);
    ctx.fillStyle = col;
    ctx.fillRect(cx - barW / 2, Math.min(y1, y2), barW, Math.max(1.5, Math.abs(y2 - y1)));
    const vh = (b.volume / maxV) * volH;
    ctx.fillStyle = isUp ? "rgba(244,63,94,0.34)" : "rgba(16,185,129,0.34)";
    ctx.fillRect(cx - barW / 2, volTop + volH - vh, barW, vh);
  });

  const drawMA = (key, col) => {
    ctx.strokeStyle = col; ctx.lineWidth = 1.25; ctx.beginPath();
    bars.forEach((b, i) => { const cx = padL + i * stepX + stepX / 2, y = yOf(b[key]); if (i === 0) ctx.moveTo(cx, y); else ctx.lineTo(cx, y); });
    ctx.stroke();
  };
  drawMA("ma5", "#d9a441"); drawMA("ma10", "#38bdf8"); drawMA("ma20", "#a78bfa");

  const drawRightTagLine = (price, col, prefix) => {
    const y = yOf(price);
    if (y < padT || y > padT + priceH) return;
    ctx.save();
    ctx.setLineDash([4, 4]); ctx.strokeStyle = col; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = col;
    ctx.fillRect(W - padR + 2, y - 8, padR - 5, 16);
    ctx.fillStyle = "#07090e";
    ctx.font = "bold 9.5px JetBrains Mono, Consolas, monospace";
    ctx.fillText(`${prefix}${price.toFixed(2)}`, W - padR + 5, y + 3);
    ctx.restore();
  };
  if (st.plan) {
    drawRightTagLine(st.plan.target_1, "#f43f5e", "目 ");
    drawRightTagLine(st.plan.breakeven_trigger, "#d9a441", "保 ");
    drawRightTagLine(st.plan.stop_loss, "#10b981", "损 ");
  }

  ctx.fillStyle = "#64748b"; ctx.font = "10px JetBrains Mono, Consolas, monospace";
  [0, Math.floor(bars.length / 3), Math.floor((bars.length * 2) / 3), bars.length - 1].forEach((idx) => {
    if (bars[idx]) ctx.fillText(bars[idx].date.slice(5), Math.min(W - padR - 36, padL + idx * stepX), H - 6);
  });

  if (hoverIdx >= 0 && hoverIdx < bars.length) {
    const b = bars[hoverIdx], cx = padL + hoverIdx * stepX + stepX / 2;
    ctx.save();
    ctx.setLineDash([3, 3]); ctx.strokeStyle = "rgba(148,163,184,0.45)"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(cx, padT); ctx.lineTo(cx, H - padB); ctx.stroke();
    if (hoverY >= padT && hoverY <= padT + priceH) {
      ctx.beginPath(); ctx.moveTo(padL, hoverY); ctx.lineTo(W - padR, hoverY); ctx.stroke();
      const hp = pOf(hoverY);
      ctx.setLineDash([]); ctx.fillStyle = "#263147";
      ctx.fillRect(W - padR + 2, hoverY - 8, padR - 5, 16);
      ctx.fillStyle = "#edf2f7"; ctx.font = "10px JetBrains Mono, Consolas, monospace";
      ctx.fillText(hp.toFixed(2), W - padR + 6, hoverY + 3);
    }
    ctx.restore();
    $("klineHoverInfo").textContent = `${b.date}  O:${b.open}  H:${b.high}  L:${b.low}  C:${b.close}  MA5:${b.ma5}  MA20:${b.ma20}`;
  }
}

// =========================================================================
// View 1 & View 2: Portfolio, Daily NAV Ledger, Learning Center & 167 Trades
// =========================================================================
async function loadAutoEvolution(silent = true) {
  try {
    const data = await apiGet("/api/evolution");
    APP.evoData = data;
    renderAutoEvoTab(data);
    renderLearningCenter(data);
    if (!silent) showToast("模拟盘数据、每日学习成果与进化成交已刷新");
  } catch (err) {
    console.error(err);
    if (!silent) showToast("加载进化数据失败: " + err.message);
  }
}

function buildActiveChartState() {
  const data = APP.evoData;
  if (!data) return null;
  if (APP.curveMode === "evo3y" && data.evo_trades_history?.equity_curve?.length) {
    const eth = data.evo_trades_history;
    const c = eth.equity_curve;
    $("liveSimBadge").textContent = `${eth.test_start} ~ ${eth.test_end} · ${eth.test_days}日 · ${eth.trade_count}笔`;
    return {
      labels: c.map((x) => x.date),
      series: [
        { label: `Gen ${eth.gen_id} 三年实证 (${fmtPct(eth.total_return_pct)})`, data: c.map((x) => x.cum_return_pct), color: "#f43f5e", width: 2.1, areaTop: "rgba(244, 63, 94, 0.18)" },
        { label: `沪深300 (${fmtPct(eth.hs300_return_pct)})`, data: c.map((x) => x.hs300_cum_pct), color: "#38bdf8", width: 1.4 },
      ],
    };
  }
  const sp = data.sim_portfolio || {};
  const liveCurve = sp.equity_curve || [];
  const hsLivePct = liveCurve.length ? liveCurve[liveCurve.length - 1].hs300_cum_pct : 0;
  $("liveSimBadge").textContent = `起投 ${sp.start_date || "--"} · ${liveCurve.length} 交易日`;
  return {
    labels: liveCurve.map((c) => c.date),
    series: [
      { label: `AI 模拟组合 (${fmtPct(sp.live_cum_return_pct)})`, data: liveCurve.map((c) => c.cum_return_pct), color: "#d9a441", width: 2.2, areaTop: "rgba(217, 164, 65, 0.22)" },
      { label: `沪深300 (${fmtPct(hsLivePct)})`, data: liveCurve.map((c) => c.hs300_cum_pct), color: "#38bdf8", width: 1.5 },
    ],
  };
}

function drawActiveEquityChart(hoverIdx = -1) {
  const st = buildActiveChartState();
  APP.liveChartState = st;
  const canvas = $("liveCurveCanvas"), tip = $("liveCurveTooltip");
  if (!canvas || !st) return;
  const rect = canvas.parentElement.getBoundingClientRect();
  if (rect.width < 60 || rect.height < 60) return;

  const W = Math.floor(rect.width), H = Math.floor(rect.height), dpr = window.devicePixelRatio || 1;
  canvas.width = W * dpr; canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, W, H);

  const { labels, series } = st;
  if (!labels.length) {
    ctx.fillStyle = "#64748b";
    ctx.font = "12px Inter, Microsoft YaHei, sans-serif";
    ctx.fillText("净值曲线将在首个交易日收盘结算后绘制", 20, H / 2);
    return;
  }

  let minV = Infinity, maxV = -Infinity;
  for (const s of series) for (const v of s.data) { minV = Math.min(minV, v); maxV = Math.max(maxV, v); }
  if (minV === maxV) { minV -= 1.5; maxV += 1.5; }
  const span = maxV - minV; minV -= span * 0.14; maxV += span * 0.18;

  const padL = 16, padR = 66, padT = 26, padB = 24;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const yOf = (v) => padT + ((maxV - v) / (maxV - minV)) * plotH;
  const xOf = (i) => padL + (labels.length === 1 ? plotW / 2 : (i / (labels.length - 1)) * plotW);

  ctx.strokeStyle = "rgba(255,255,255,0.045)"; ctx.lineWidth = 1;
  ctx.font = "10px JetBrains Mono, Consolas, monospace"; ctx.fillStyle = "#64748b";
  for (let i = 0; i <= 4; i++) {
    const v = maxV - ((maxV - minV) * i) / 4, y = yOf(v);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.fillText(`${v >= 0 ? "+" : ""}${v.toFixed(1)}%`, W - padR + 6, y + 3);
  }
  ctx.strokeStyle = "rgba(255,255,255,0.07)";
  ctx.beginPath(); ctx.moveTo(W - padR, padT); ctx.lineTo(W - padR, H - padB); ctx.stroke();

  if (minV < 0 && maxV > 0) {
    const y0 = yOf(0);
    ctx.save(); ctx.setLineDash([4, 4]); ctx.strokeStyle = "rgba(255,255,255,0.16)";
    ctx.beginPath(); ctx.moveTo(padL, y0); ctx.lineTo(W - padR, y0); ctx.stroke(); ctx.restore();
  }

  if (series[0] && labels.length >= 2) {
    const grad = ctx.createLinearGradient(0, padT, 0, padT + plotH);
    grad.addColorStop(0, series[0].areaTop || "rgba(217, 164, 65, 0.22)");
    grad.addColorStop(1, "rgba(0, 0, 0, 0.0)");
    ctx.beginPath();
    series[0].data.forEach((v, i) => { const x = xOf(i), y = yOf(v); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
    ctx.lineTo(xOf(labels.length - 1), padT + plotH);
    ctx.lineTo(xOf(0), padT + plotH);
    ctx.closePath(); ctx.fillStyle = grad; ctx.fill();
  }

  let lx = padL;
  series.forEach((s) => {
    ctx.strokeStyle = s.color; ctx.lineWidth = s.width || 2;
    ctx.beginPath();
    s.data.forEach((v, i) => { const x = xOf(i), y = yOf(v); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
    ctx.stroke();

    const lastI = labels.length - 1, lastV = s.data[lastI], ly = yOf(lastV);
    ctx.fillStyle = s.color;
    ctx.beginPath(); ctx.arc(xOf(lastI), ly, 3.2, 0, Math.PI * 2); ctx.fill();

    ctx.fillStyle = s.color;
    ctx.fillRect(W - padR + 2, ly - 8, padR - 5, 16);
    ctx.fillStyle = "#07090e";
    ctx.font = "bold 9.5px JetBrains Mono, Consolas, monospace";
    ctx.fillText(`${lastV >= 0 ? "+" : ""}${lastV.toFixed(1)}%`, W - padR + 5, ly + 3);

    ctx.fillStyle = s.color;
    ctx.font = "11px Inter, PingFang SC, sans-serif";
    const lg = `● ${s.label}`;
    ctx.fillText(lg, lx, 15);
    lx += ctx.measureText(lg).width + 16;
  });

  ctx.fillStyle = "#64748b"; ctx.font = "10px JetBrains Mono, Consolas, monospace";
  const idxs = labels.length <= 3 ? labels.map((_, i) => i) : [0, Math.floor(labels.length / 3), Math.floor((labels.length * 2) / 3), labels.length - 1];
  idxs.forEach((i) => {
    const x = xOf(i);
    const lbl = labels.length > 60 ? String(labels[i]).slice(2, 7) : String(labels[i]).slice(5);
    ctx.fillText(lbl, Math.max(padL, Math.min(W - padR - 36, x - 14)), H - 6);
  });

  if (hoverIdx >= 0 && hoverIdx < labels.length) {
    const hx = xOf(hoverIdx);
    ctx.save(); ctx.setLineDash([3, 3]); ctx.strokeStyle = "rgba(255,255,255,0.28)";
    ctx.beginPath(); ctx.moveTo(hx, padT); ctx.lineTo(hx, H - padB); ctx.stroke(); ctx.restore();
    series.forEach((s) => {
      ctx.fillStyle = s.color;
      ctx.beginPath(); ctx.arc(hx, yOf(s.data[hoverIdx]), 4.2, 0, Math.PI * 2); ctx.fill();
    });
    if (tip) {
      const pVal = series[0].data[hoverIdx], hVal = series[1]?.data[hoverIdx] ?? 0;
      const alpha = pVal - hVal;
      tip.style.display = "block";
      tip.innerHTML = `
        <div style="color:var(--text-3);margin-bottom:2px;">${labels[hoverIdx]}</div>
        <div>策略 <b class="gold">${fmtPct(pVal)}</b> · 沪深300 <b class="accent">${fmtPct(hVal)}</b></div>
        <div>超额 Alpha <b class="${chgClass(alpha)}">${fmtPct(alpha)}</b></div>
      `;
    }
  } else if (tip) {
    tip.style.display = "none";
  }
}

function renderSystemTelemetry(llmStatus) {
  const globalBox = $("globalBillingAlert"), sideBox = $("sideTelemetryList");
  const ts = llmStatus?.tushare_status || APP.cloudSnap?.tushare_status;
  const alerts = llmStatus?.billing_alerts || [];

  if (globalBox) {
    if (alerts.length) {
      globalBox.style.display = "block";
      globalBox.innerHTML = alerts.map((a) => {
        const cls = a.severity === "danger" ? "notice-danger" : "notice-warn";
        const link = a.top_up_url ? ` <a href="${a.top_up_url}" target="_blank" rel="noopener" style="color:var(--gold-hi);font-weight:600;margin-left:8px;">前往充值 →</a>` : "";
        return `<div class="notice ${cls}" style="margin-bottom:5px;"><b>[${a.provider}] 额度提醒：</b>${a.message}${link}</div>`;
      }).join("");
    } else {
      globalBox.style.display = "none";
    }
  }

  if (sideBox) {
    const bal = llmStatus?.deepseek_balance;
    const balStr = bal && bal.ok ? `${bal.symbol || "¥"}${Number(bal.total_balance || 0).toFixed(2)}` : "--";
    const tsStr = ts?.configured ? ((ts.unlocked || []).length ? `在线 (${ts.unlocked.length}接口)` : "已配置") : "免费通道";
    const lastUsed = llmStatus?.last_used ? String(llmStatus.last_used).split("(")[0].trim() : "Gemini/DS";
    sideBox.innerHTML = `
      <div class="tele-row"><span class="tele-key"><span class="dot"></span>AI 大脑</span><span class="tele-val mono">${lastUsed}</span></div>
      <div class="tele-row"><span class="tele-key"><span class="dot ${bal?.low_balance ? "dot-up" : "dot-gold"}"></span>DeepSeek 余额</span><span class="tele-val mono ${bal?.low_balance ? "up" : "gold"}">${balStr}</span></div>
      <div class="tele-row"><span class="tele-key"><span class="dot"></span>Tushare Pro</span><span class="tele-val mono">${tsStr}</span></div>
    `;
  }
}

window.copyConditionalOrder = async function (idx) {
  const pos = APP.evoData?.sim_portfolio?.live_positions?.[idx];
  if (!pos || !pos.conditional_orders) return;
  const co = pos.conditional_orders;
  const txt = [
    `${pos.name} (${pos.code}) 券商条件单指令`,
    `状态：${co.status_note}`,
    `1. ${co.stop_order?.type}：${co.stop_order?.trigger_cond} -> ${co.stop_order?.entrust_price}`,
    `2. ${co.trailing_order?.type}：${co.trailing_order?.trigger_cond}`,
  ].join("\n");
  try {
    await navigator.clipboard.writeText(txt);
    showToast(`已复制 ${pos.name} 条件单参数`);
  } catch {
    showToast("复制失败，请手动选中");
  }
};

function renderEvoTradesTable(headId, bodyId, mode, filter = "ALL", maxRows = 200) {
  const data = APP.evoData;
  const head = $(headId), body = $(bodyId);
  if (!data || !head || !body) return;

  if (mode === "live") {
    const trades = data.sim_portfolio?.trades || [];
    head.innerHTML = `<tr><th>日期 / 版本</th><th>方向</th><th>证券</th><th class="num-col">成交价 × 股数</th><th class="num-col">费用</th><th class="num-col">已实现盈亏</th><th>执行归因</th></tr>`;
    body.innerHTML = trades.length
      ? trades.map((t) => `
        <tr>
          <td class="mono" style="font-size:11px;">${t.date} <span class="gold">G${t.gen_id}</span></td>
          <td><span class="badge ${t.side === "BUY" ? "badge-up" : "badge-down"}" style="font-size:10px;">${t.side === "BUY" ? "买入" : "卖出"}</span></td>
          <td><span class="clickable" onclick="jumpToStock('${t.symbol || ""}')">${t.name}</span> <span class="mono" style="font-size:10.5px;color:var(--text-3);">${t.code}</span></td>
          <td class="num-col mono">${t.price} × ${t.shares}</td>
          <td class="num-col mono">${fmtYuan(t.fee_total)}</td>
          <td class="num-col mono ${t.side === "SELL" ? chgClass(t.realized_pnl) : "flat"}">${t.side === "SELL" ? `${fmtYuan(t.realized_pnl)} (${fmtPct(t.realized_pct)})` : "--"}</td>
          <td style="font-size:11.5px;color:var(--text-2);max-width:220px;">${t.reason || ""}</td>
        </tr>`).join("")
      : `<tr><td colspan="7" style="text-align:center;color:var(--text-3);padding:24px;">实盘模拟盘当前严守门控 100% 空仓（0 笔成交 · 已避开冰点/高潮波动）；点击左侧「自进化验证成交」可审阅 Gen ${data.active_gen} 全部历史实战明细</td></tr>`;
    return;
  }

  // Self-Evolution Verified Closed Trades (Gen 12 3-year 167 trades!)
  const eth = data.evo_trades_history;
  const rawTrades = eth?.trades || [];
  let filtered = rawTrades;
  if (filter === "WIN") filtered = rawTrades.filter((x) => Number(x.pnl) > 0);
  else if (filter === "LOSS") filtered = rawTrades.filter((x) => Number(x.pnl) <= 0);
  else if (filter !== "ALL") filtered = rawTrades.filter((x) => x.exit_reason === filter);

  head.innerHTML = `<tr><th>买入 → 卖出日</th><th>证券 (点击诊断)</th><th class="num-col">买入 → 卖出价</th><th class="num-col">股数</th><th class="num-col">持股</th><th class="num-col">收益率</th><th class="num-col">净盈亏 (含税费)</th><th>出场机制</th></tr>`;
  if (!filtered.length) {
    body.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--text-3);padding:22px;">当前筛选条件下无成交记录</td></tr>`;
    return;
  }

  body.innerHTML = filtered.slice(0, maxRows).map((t) => {
    const code = String(t.symbol || "").slice(2);
    const er = EXIT_REASON_LABELS[t.exit_reason] || { text: t.exit_reason || "--", cls: "" };
    return `
      <tr>
        <td class="mono" style="font-size:11px;white-space:nowrap;">${t.buy_date} <span style="color:var(--text-3);">→</span> ${t.sell_date}</td>
        <td><span class="clickable" onclick="jumpToStock('${t.symbol}')">${t.name}</span> <span class="mono" style="font-size:10.5px;color:var(--text-3);">${code}</span></td>
        <td class="num-col mono">${fmtNum(t.buy_price)} → ${fmtNum(t.sell_price)}</td>
        <td class="num-col mono">${t.shares}</td>
        <td class="num-col mono">${t.hold_days}日</td>
        <td class="num-col mono ${chgClass(t.ret_pct)}" style="font-weight:700;">${fmtPct(t.ret_pct)}</td>
        <td class="num-col mono ${chgClass(t.pnl)}" style="font-weight:600;">${t.pnl >= 0 ? "+" : ""}${fmtYuan(t.pnl)}</td>
        <td><span class="badge ${er.cls}" style="font-size:10px;">${er.text}</span></td>
      </tr>`;
  }).join("");
}

function renderAutoEvoTab(data) {
  const sp = data.sim_portfolio || {}, st = sp.stats || {};
  const activeGen = data.active_gen || 12;
  const gens = data.generations || [];
  const activeGenMeta = gens.find((g) => Number(g.gen_id) === Number(activeGen)) || gens[0];
  const am = activeGenMeta?.metrics || {};
  const strat = data.active_strategy || {};
  const eth = data.evo_trades_history;

  if ($("versionBadge")) $("versionBadge").textContent = `GEN ${activeGen}`;
  const cleanStyle = String(strat.style_name || "主板低波双擎跨牛熊复利").replace(/\(.*?\)/g, "").trim();
  if ($("sideStrategyName")) $("sideStrategyName").textContent = cleanStyle;
  if ($("sideSlotRule")) $("sideSlotRule").textContent = `${strat.max_positions || 3} × ${strat.single_pos_pct || 32}% 互斥`;
  renderSystemTelemetry(data.llm_status || APP.cloudSnap?.llm_status || null);

  const liveCurve = sp.equity_curve || [];
  const hsLivePct = liveCurve.length ? liveCurve[liveCurve.length - 1].hs300_cum_pct : 0;
  const eq = Number(sp.total_equity || sp.cash || 100000);
  const posRatio = eq > 0 ? ((Number(sp.holdings_val || 0) / eq) * 100) : 0;
  const lpos = sp.live_positions || [];
  const maxPosN = strat.max_positions || 3;

  const has3Y = am && am.alpha_vs_hs300_pct !== undefined;
  const alpha3Y = has3Y ? am.alpha_vs_hs300_pct : eth?.alpha_vs_hs300_pct;
  const ret3Y = has3Y ? am.total_return_pct : eth?.total_return_pct;
  const wr3Y = has3Y ? am.win_rate_pct : eth?.win_rate_pct;
  const dd3Y = has3Y ? am.max_drawdown_pct : eth?.max_drawdown_pct;
  const days3Y = has3Y ? am.test_days : eth?.test_days;

  $("autoEvoKpiStrip").innerHTML = `
    <div class="arch-kpi arch-kpi-hero">
      <div class="ak-lbl">实盘总权益 (CNY)</div>
      <div class="ak-val mono">${fmtYuan(eq, 2)}</div>
      <div class="ak-sub mono">现金 ${fmtYuan(sp.cash, 0)} · 持仓 ${fmtYuan(sp.holdings_val || 0, 0)}</div>
    </div>
    <div class="arch-kpi">
      <div class="ak-lbl">累计收益 vs 沪深300</div>
      <div class="ak-val mono" style="font-size:19px;">
        <span class="${chgClass(sp.live_cum_return_pct)}">${fmtPct(sp.live_cum_return_pct)}</span>
        <span class="flat" style="font-size:13px;"> / </span>
        <span class="${chgClass(hsLivePct)}">${fmtPct(hsLivePct)}</span>
      </div>
      <div class="ak-sub mono">实盘最大回撤 ${fmtPct(st.max_drawdown_pct)}</div>
    </div>
    <div class="arch-kpi">
      <div class="ak-lbl">实盘胜率 / 盈亏比</div>
      <div class="ak-val mono">${st.closed_trades ? `${st.win_rate_pct}%` : "待首单"}</div>
      <div class="ak-sub mono">平仓 ${st.closed_trades || 0} 笔 · 省 ${fmtYuan(st.avoided_loss_yuan || 0)}</div>
    </div>
    <div class="arch-kpi">
      <div class="ak-lbl">${(days3Y || 0) > 250 ? `3年实证超额 (${days3Y}日)` : "历史验证超额"}</div>
      <div class="ak-val mono up">${alpha3Y !== undefined ? fmtPct(alpha3Y) : "--"}</div>
      <div class="ak-sub mono">${ret3Y !== undefined ? `${ret3Y >= 0 ? "+" : ""}${Number(ret3Y).toFixed(1)}% · 胜${wr3Y}% · DD${Number(dd3Y).toFixed(1)}%` : "--"}</div>
    </div>
    <div class="arch-kpi">
      <div class="ak-lbl">当前风险敞口</div>
      <div class="ak-val mono ${posRatio > 0 ? "gold" : "down"}">${posRatio.toFixed(1)}%</div>
      <div class="ak-sub mono">${lpos.length} / ${maxPosN} 仓位 · ${lpos.length ? "风控盯盘中" : "空仓避险中"}</div>
    </div>
  `;

  setTimeout(() => drawActiveEquityChart(-1), 25);

  $("portfolioFootStrip").innerHTML = `
    <span>空仓规避估算 <b class="down">${fmtYuan(st.avoided_loss_yuan || 0)}</b></span>
    <span>踏空错失估算 <b class="up">${fmtYuan(st.missed_gain_yuan || 0)}</b></span>
    <span>累计交易费用 <b>${fmtYuan(st.total_fees || 0)}</b></span>
    <span>毕业达标 <b class="gold">${(data.graduation_readiness?.checks || []).filter((c) => c.passed).length} / ${(data.graduation_readiness?.checks || []).length || 6}</b></span>
  `;

  // Holdings & Conditional Orders
  $("posCountPill").textContent = `${lpos.length} / ${maxPosN} 持仓`;
  $("simOpenPosList").innerHTML = lpos.length
    ? lpos.map((p, idx) => {
      const co = p.conditional_orders;
      const coHtml = co ? `
        <div class="co-ticket">
          <div class="co-ticket-head">
            <span>券商条件单 · ${co.status_note}</span>
            <button class="btn btn-sm btn-ghost" style="padding:1px 7px;font-size:10.5px;" onclick="copyConditionalOrder(${idx})">复制指令</button>
          </div>
          <div class="mono">1. ${co.stop_order?.type}：${co.stop_order?.trigger_cond} → ${co.stop_order?.entrust_price}</div>
          <div class="mono" style="color:var(--text-2);">2. ${co.trailing_order?.type}：${co.trailing_order?.trigger_cond}</div>
        </div>` : "";
      return `
        <div class="pos-card">
          <div class="pos-top">
            <div>
              <div style="display:flex;align-items:center;gap:6px;">
                <span class="clickable" onclick="jumpToStock('${p.symbol}')">${p.name}</span>
                <span class="mono" style="font-size:10.5px;color:var(--text-3);">${p.code}</span>
                <span class="badge ${p.sellable_shares > 0 ? "badge-accent" : ""}" style="font-size:9.5px;padding:0 5px;">${p.sellable_shares > 0 ? "T+1可卖" : "锁定"}</span>
              </div>
              <div class="mono" style="font-size:10.5px;color:var(--text-3);margin-top:2px;">${p.buy_date} · ${p.shares}股 · 成本 ${p.avg_cost} → 现 ${p.current_price}</div>
            </div>
            <div class="mono" style="text-align:right;">
              <div class="${chgClass(p.pnl_pct)}" style="font-weight:700;font-size:13px;">${fmtPct(p.pnl_pct)}</div>
              <div style="font-size:10.5px;color:var(--text-3);">${p.pnl_yuan >= 0 ? "+" : ""}${fmtYuan(p.pnl_yuan)}</div>
            </div>
          </div>
          ${coHtml}
        </div>`;
    }).join("")
    : `
      <div class="cash-standby">
        <div class="cash-banner">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span style="font-weight:600;font-size:13px;">100% 现金待命 · 无风险敞口</span>
            <span class="badge badge-down mono">CASH ONLY</span>
          </div>
          <div style="font-size:11.5px;color:var(--text-2);margin-top:4px;line-height:1.55;">
            门控未放行或未触发 <span class="mono">Gen ${activeGen}</span> 低波主板买点时严守空仓，建仓后此处自动生成可复制的券商止损/移动止盈条件单。
          </div>
        </div>
        <div class="sched-grid">
          <div class="sched-cell"><div class="sched-time mono">09:40</div><div class="sched-desc">早盘开盘风控与止损执行</div></div>
          <div class="sched-cell"><div class="sched-time mono">10:30 · 13:30</div><div class="sched-desc">盘中轻量保本 / 止损哨兵</div></div>
          <div class="sched-cell sched-cell-primary"><div class="sched-time mono gold">14:10</div><div class="sched-desc">尾盘 VWAP 确认与主板建仓</div></div>
          <div class="sched-cell"><div class="sched-time mono">15:20</div><div class="sched-desc">收盘净值结算与双擎进化</div></div>
        </div>
      </div>`;

  // Daily Simulation NAV Ledger Table (newest-first!)
  $("navDaysBadge").textContent = `${liveCurve.length} 个交易日`;
  const navRows = [...liveCurve].reverse();
  $("dailyNavLedgerBody").innerHTML = navRows.length
    ? navRows.map((pt) => `
      <tr>
        <td class="mono" style="font-weight:600;white-space:nowrap;">${pt.date}</td>
        <td><span class="badge badge-gold mono" style="font-size:10px;padding:0 5px;">Gen ${pt.active_gen || activeGen}</span></td>
        <td class="num-col mono" style="font-weight:600;">${fmtYuan(pt.equity, 2)}</td>
        <td class="num-col mono">${fmtYuan(pt.cash, 0)}</td>
        <td class="num-col mono">${fmtYuan(pt.holdings_val || 0, 0)}</td>
        <td class="num-col mono ${chgClass(pt.cum_return_pct)}" style="font-weight:600;">${fmtPct(pt.cum_return_pct)}</td>
        <td class="num-col mono ${chgClass(pt.hs300_cum_pct)}">${fmtPct(pt.hs300_cum_pct)}</td>
        <td style="font-size:11.5px;color:var(--text-2);white-space:nowrap;">${pt.action_summary || "--"}</td>
      </tr>`).join("")
    : `<tr><td colspan="8" style="text-align:center;color:var(--text-3);padding:18px;">暂无每日模拟净值记录</td></tr>`;

  // Shadow Audit with Per-Stock Verification Pills
  $("shadowStatsBadge").textContent = `避险 ${st.avoided_drop_hits || 0} / 踏空 ${st.missed_rally_hits || 0}`;
  const sw = sp.shadow_watch || [];
  $("shadowList").innerHTML = sw.length
    ? sw.map((x) => {
      const pills = (x.cand_results && x.cand_results.length)
        ? x.cand_results.map((c) => `<span class="cand-pill mono">${c.name} <b class="${chgClass(c.chg_pct)}">${fmtPct(c.chg_pct)}</b></span>`).join("")
        : (x.candidates || []).map((c) => `<span class="cand-pill mono clickable" onclick="jumpToStock('${c.symbol}')">${c.name} ${fmtNum(c.price)}</span>`).join("");
      return `
        <div class="audit-item">
          <div class="audit-head">
            <span class="mono" style="color:var(--text-3);">${x.date} ${(x.time || "").slice(0, 5)}</span>
            <span class="badge ${x.verdict === "AVOIDED_DROP" ? "badge-down" : x.verdict === "MISSED_RALLY" ? "badge-up" : "badge-gold"}" style="font-size:10px;padding:0 6px;">
              ${x.evaluated ? (x.verdict === "AVOIDED_DROP" ? "避险成功" : x.verdict === "MISSED_RALLY" ? "踏空预警" : "震荡中性") : "待次日复核"}
            </span>
          </div>
          <div style="color:var(--text-2);">${String(x.evaluated ? x.detail : x.reason).replace(/[🔴🟡🟢]/g, "").trim()}</div>
          ${pills ? `<div class="cand-pills">${pills}</div>` : ""}
        </div>`;
    }).join("")
    : `<div class="notice">暂无影子空仓记录</div>`;

  // Home Dual-Track Trade Blotter
  const liveCount = (sp.trades || []).length;
  const evoCount = (eth?.trades || []).length;
  if (!APP.homeTradeTouched) {
    APP.homeTradeMode = liveCount > 0 ? "live" : "evo";
    document.querySelectorAll("#homeTradeTabs .seg-tab").forEach((b) => b.classList.toggle("active", b.dataset.htrade === APP.homeTradeMode));
  }
  if ($("homeEvoCnt")) $("homeEvoCnt").textContent = `(${evoCount})`;
  if ($("homeLiveCnt")) $("homeLiveCnt").textContent = `(${liveCount})`;
  $("simFeesBadge").textContent = APP.homeTradeMode === "evo"
    ? `3年真实税费 ${fmtYuan(eth?.total_fees || 0)}`
    : `实盘累计费用 ${fmtYuan(st.total_fees || 0)}`;
  renderEvoTradesTable("homeTradesHead", "homeTradesBody", APP.homeTradeMode, "ALL", 25);
}

function renderLearningCenter(data) {
  const activeGen = data.active_gen || 12;
  const gens = data.generations || [];
  const kb = data.knowledge_base || {};
  const falsified = kb.falsified_hypotheses || [];
  const eth = data.evo_trades_history || {};
  const journals = data.journals || [];
  const weeklies = data.weekly_reports || [];
  const totalLessons = gens.reduce((acc, g) => acc + (g.lessons || []).length, 0);

  // 4-Col Architectural Learning Strip
  const rb = eth.regime_breakdown || {};
  const bullR = rb.bull?.cum_ret_pct, sideR = rb.sideways?.cum_ret_pct, bearR = rb.bear?.cum_ret_pct;
  $("learningKpiStrip").innerHTML = `
    <div class="arch-kpi arch-kpi-hero">
      <div class="ak-lbl">每日学习同步</div>
      <div class="ak-val mono gold" style="font-size:21px;">${journals[0]?.date || "--"}</div>
      <div class="ak-sub mono">${journals.length} 篇日记 · ${weeklies.length} 份周报 · Gen ${activeGen}</div>
    </div>
    <div class="arch-kpi">
      <div class="ak-lbl">AI 进化知识库</div>
      <div class="ak-val mono" style="font-size:19px;">${falsified.length} 证伪 / ${totalLessons} 经验</div>
      <div class="ak-sub mono">实证记忆红线 · 永不重犯同类错</div>
    </div>
    <div class="arch-kpi">
      <div class="ak-lbl">自进化实证成交 (Gen ${eth.gen_id || activeGen})</div>
      <div class="ak-val mono up" style="font-size:19px;">${eth.trade_count || 0}笔 · 胜${eth.win_rate_pct ?? "--"}%</div>
      <div class="ak-sub mono">3年 ${fmtPct(eth.total_return_pct)} · PF ${eth.profit_factor ?? "--"} · DD ${Number(eth.max_drawdown_pct || 0).toFixed(1)}%</div>
    </div>
    <div class="arch-kpi">
      <div class="ak-lbl">跨牛熊收益归因</div>
      <div class="ak-val mono" style="font-size:17px;">
        <span class="up">牛 ${bullR !== undefined ? `${bullR >= 0 ? "+" : ""}${Number(bullR).toFixed(1)}%` : "--"}</span>
        <span class="flat" style="font-size:12px;"> / </span>
        <span class="down">熊 ${bearR !== undefined ? `${Number(bearR).toFixed(1)}%` : "--"}</span>
      </div>
      <div class="ak-sub mono">震荡 ${sideR !== undefined ? `${Number(sideR).toFixed(1)}%` : "--"} · 均盈${Number(eth.avg_win_pct || 0).toFixed(1)}% / 亏${Number(eth.avg_loss_pct || 0).toFixed(1)}%</div>
    </div>
  `;

  // Knowledge Base Tab 1: Falsified Hypotheses
  $("falsifiedList").innerHTML = falsified.length
    ? falsified.map((f) => `
      <div class="kb-card">
        <div class="kb-head">
          <span class="badge badge-up" style="font-size:10px;">实证证伪 · 永久禁用</span>
          <span class="mono" style="font-size:10.5px;color:var(--text-3);">${f.date || ""}</span>
        </div>
        <div class="kb-title">${escHtml(f.hypothesis)}</div>
        <div class="kb-desc">${escHtml(f.why_rejected)}</div>
      </div>`).join("")
    : `<div class="notice">暂无已证伪记录</div>`;

  // Knowledge Base Tab 2: Lessons Learned by Generation
  const gensWithLessons = gens.filter((g) => (g.lessons || []).length || (g.mutations || []).length);
  $("lessonsTimeline").innerHTML = gensWithLessons.map((g) => `
    <div class="kb-card kb-card-gold">
      <div class="kb-head">
        <span><b class="mono gold">Gen ${g.gen_id}</b> · <b style="font-size:12px;">${escHtml(g.style_name || "")}</b></span>
        <span class="mono" style="font-size:10.5px;color:var(--text-3);">${g.date_label || ""}</span>
      </div>
      ${(g.mutations || []).length ? `<div class="mono" style="font-size:10.5px;color:var(--accent);margin-bottom:4px;">改参：${escHtml(g.mutations.join(" · "))}</div>` : ""}
      ${(g.lessons || []).map((l) => `<div class="kb-desc">• ${escHtml(l)}</div>`).join("")}
    </div>`).join("");

  // Knowledge Base Tab 3: Graduation Matrix
  const grad = data.graduation_readiness;
  if ($("graduationMatrix") && grad && grad.checks) {
    $("graduationMatrix").innerHTML = `
      <div class="notice notice-warn" style="margin-bottom:9px;">
        <b>当前评级：</b>${String(grad.verdict || "").replace(/[🎓⏳✅🧪]/g, "").trim()}
      </div>
      <div class="kv-grid-2">
        ${grad.checks.map((c) => `
          <div class="grad-item ${c.passed ? "pass" : ""}">
            <div style="display:flex;justify-content:space-between;align-items:center;">
              <span style="font-size:11px;color:var(--text-2);">${c.label}</span>
              <span class="badge ${c.passed ? "badge-down" : ""}" style="font-size:9.5px;">${c.passed ? "达标" : "进行中"}</span>
            </div>
            <div class="mono" style="font-size:15px;font-weight:700;margin-top:5px;color:${c.passed ? "var(--down)" : "var(--text-1)"};">${c.current}</div>
          </div>`).join("")}
      </div>`;
  }
  updateKbBadge();

  // Exit-Reason Summary Strip + Full Filterable Self-Evolution Trade Blotter
  const er = eth.exit_reasons || {};
  $("exitReasonStrip").innerHTML = `
    <div style="display:flex;gap:12px;flex-wrap:wrap;">
      <span>移动止盈 <b class="up">${er.TRAILING_STOP || 0}</b></span>
      <span>目标止盈 <b class="up">${er.TAKE_PROFIT || 0}</b></span>
      <span>保本出场 <b class="gold">${er.BREAKEVEN_STOP || 0}</b></span>
      <span>到期换仓 <b class="accent">${er.MAX_HOLD || 0}</b></span>
      <span>刚性止损 <b class="down">${er.STOP_LOSS || 0}</b></span>
    </div>
    <div>均盈 <b class="up">${fmtPct(eth.avg_win_pct)}</b> ｜ 均亏 <b class="down">${fmtPct(eth.avg_loss_pct)}</b> ｜ 税费 <b>${fmtYuan(eth.total_fees || 0)}</b></div>
  `;
  renderEvoTradesTable("evoTradesHead", "evoTradesBody", APP.evoTradeSource, APP.evoTradeFilter, 200);

  // Generation Audit Table
  if ($("genCountBadge")) $("genCountBadge").textContent = `共 ${gens.length} 代`;
  $("versionsAuditBody").innerHTML = gens.map((g) => {
    const isAct = Number(g.gen_id) === Number(activeGen);
    const m = g.metrics || {};
    return `
      <tr style="${isAct ? "background:rgba(217,164,65,0.06);" : ""}">
        <td class="mono" style="font-weight:700;">
          <span class="${isAct ? "gold" : ""}">Gen ${g.gen_id}</span>
          ${isAct ? `<span class="badge badge-gold" style="font-size:9.5px;padding:0 5px;margin-left:4px;">ACTIVE</span>` : ""}
        </td>
        <td style="font-weight:600;">${g.style_name || "--"}</td>
        <td><span class="badge ${g.source === "live" ? "badge-up" : ""}" style="font-size:10px;">${g.source === "live" ? "实盘迭代" : "历史回测"}</span></td>
        <td class="num-col mono ${chgClass(m.total_return_pct)}">${m.total_return_pct !== undefined ? fmtPct(m.total_return_pct) : "--"}</td>
        <td class="num-col mono ${chgClass(m.alpha_vs_hs300_pct)}" style="font-weight:600;">${m.alpha_vs_hs300_pct !== undefined ? fmtPct(m.alpha_vs_hs300_pct) : "--"}</td>
        <td class="num-col mono">${m.win_rate_pct !== undefined ? `${m.win_rate_pct}% / ${m.profit_factor ?? "--"}` : "--"}</td>
        <td class="num-col mono down">${m.max_drawdown_pct !== undefined ? fmtPct(m.max_drawdown_pct) : "--"}</td>
        <td style="font-size:11.5px;color:var(--text-2);max-width:300px;">${g.summary || "--"}</td>
      </tr>`;
  }).join("");

  // Daily Journals & Weekly Reports Selectors
  const jSel = $("journalSelect"), wSel = $("weeklySelect");
  if (journals.length && jSel) {
    const cur = jSel.value;
    jSel.innerHTML = journals.map((j) => `<option value="${j.date}">${j.date} 日记</option>`).join("");
    jSel.value = journals.some((j) => j.date === cur) ? cur : journals[0].date;
  }
  if (weeklies.length && wSel) {
    const curW = wSel.value;
    wSel.innerHTML = weeklies.map((w) => `<option value="${w.id}">${w.id} 周报</option>`).join("");
    wSel.value = weeklies.some((w) => w.id === curW) ? curW : weeklies[0].id;
  } else if (wSel) {
    wSel.innerHTML = `<option value="">暂无周报</option>`;
  }

  if (APP.reportKind === "daily" && jSel?.value) loadJournalContent(jSel.value);
  else if (APP.reportKind === "weekly" && wSel?.value) loadWeeklyContent(wSel.value);
}

function updateKbBadge() {
  const b = $("kbCountBadge");
  if (!b || !APP.evoData) return;
  if (APP.kbTab === "falsified") b.textContent = `${(APP.evoData.knowledge_base?.falsified_hypotheses || []).length} 项证伪`;
  else if (APP.kbTab === "lessons") b.textContent = `${(APP.evoData.generations || []).length} 代沉淀`;
  else {
    const c = APP.evoData.graduation_readiness?.checks || [];
    b.textContent = `${c.filter((x) => x.passed).length} / ${c.length} 达标`;
  }
}

async function loadJournalContent(dateStr) {
  if (!dateStr) return;
  try {
    const res = await apiGet(`/api/evolution/journal?date=${encodeURIComponent(dateStr)}`);
    $("journalViewer").innerHTML = renderMarkdownLite(res.content || "");
  } catch {
    $("journalViewer").innerHTML = `<div class="flat">读取每日复盘报告失败</div>`;
  }
}

async function loadWeeklyContent(repId) {
  if (!repId) {
    $("journalViewer").innerHTML = `<div class="flat">暂无周度体检报告</div>`;
    return;
  }
  try {
    const res = await apiGet(`/api/evolution/weekly?id=${encodeURIComponent(repId)}`);
    $("journalViewer").innerHTML = renderMarkdownLite(res.content || "");
  } catch {
    $("journalViewer").innerHTML = `<div class="flat">读取周度体检报告失败</div>`;
  }
}

// =========================================================================
// Search & Event Bindings
// =========================================================================
function setupSearch() {
  const input = $("globalSearchInput"), dd = $("searchDropdown");
  if (!input || !dd) return;
  input.addEventListener("input", () => {
    clearTimeout(APP.searchTimer);
    const val = input.value.trim();
    if (!val) { dd.classList.remove("open"); return; }
    APP.searchTimer = setTimeout(async () => {
      try {
        const res = await apiGet(`/api/search?q=${encodeURIComponent(val)}`);
        const items = res.items || [];
        if (!items.length) { dd.classList.remove("open"); return; }
        dd.innerHTML = items.map((x) => `<div class="search-item" onclick="selectSearchItem('${x.symbol}')"><span><b>${x.name}</b> <span class="mono" style="color:var(--text-3);font-size:11px;">${x.code}</span></span><span class="badge mono" style="font-size:9.5px;">${x.symbol.slice(0, 2).toUpperCase()}</span></div>`).join("");
        dd.classList.add("open");
      } catch { dd.classList.remove("open"); }
    }, 160);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { dd.classList.remove("open"); if (input.value.trim()) jumpToStock(input.value.trim()); }
    if (e.key === "Escape") { dd.classList.remove("open"); input.blur(); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) {
      e.preventDefault();
      input.focus();
    }
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".global-search")) dd.classList.remove("open"); });
}

window.selectSearchItem = function (symbol) {
  $("searchDropdown").classList.remove("open");
  $("globalSearchInput").value = "";
  jumpToStock(symbol);
};

function startAutoRefreshLoop() {
  clearInterval(APP.timerId);
  APP.timerId = setInterval(() => {
    if (!APP.autoRefresh) return;
    APP.countdown -= 1;
    if ($("refreshCountdown")) $("refreshCountdown").textContent = `${APP.countdown}s`;
    if (APP.countdown <= 0) {
      APP.countdown = 20;
      if (APP.isCloudStatic) refreshCloudBrowserLiveTicks();
      else loadOverview(true);
    }
  }, 1000);
}

function bindEvents() {
  document.querySelectorAll(".nav-item").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));

  // Equity Curve Mode Toggle (Live vs Gen 12 3-Year)
  document.querySelectorAll("#curveModeTabs .seg-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#curveModeTabs .seg-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.curveMode = btn.dataset.cmode;
      drawActiveEquityChart(-1);
    });
  });

  // Home Dual-Track Trade Blotter Toggle
  document.querySelectorAll("#homeTradeTabs .seg-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      APP.homeTradeTouched = true;
      document.querySelectorAll("#homeTradeTabs .seg-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.homeTradeMode = btn.dataset.htrade;
      const eth = APP.evoData?.evo_trades_history;
      const st = APP.evoData?.sim_portfolio?.stats;
      if ($("simFeesBadge")) {
        $("simFeesBadge").textContent = APP.homeTradeMode === "evo"
          ? `3年真实税费 ${fmtYuan(eth?.total_fees || 0)}`
          : `实盘累计费用 ${fmtYuan(st?.total_fees || 0)}`;
      }
      renderEvoTradesTable("homeTradesHead", "homeTradesBody", APP.homeTradeMode, "ALL", 25);
    });
  });

  // Learning Center: Daily vs Weekly Reports
  document.querySelectorAll("#reportKindTabs .seg-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#reportKindTabs .seg-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.reportKind = btn.dataset.rkind;
      $("journalSelect").style.display = APP.reportKind === "daily" ? "inline-block" : "none";
      $("weeklySelect").style.display = APP.reportKind === "weekly" ? "inline-block" : "none";
      if (APP.reportKind === "daily") loadJournalContent($("journalSelect").value);
      else loadWeeklyContent($("weeklySelect").value);
    });
  });
  $("journalSelect")?.addEventListener("change", (e) => loadJournalContent(e.target.value));
  $("weeklySelect")?.addEventListener("change", (e) => loadWeeklyContent(e.target.value));

  // Learning Center: Knowledge Base Tabs
  document.querySelectorAll("#kbTabs .seg-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#kbTabs .seg-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.kbTab = btn.dataset.kbtab;
      document.querySelectorAll(".kbpanel").forEach((p) => p.classList.toggle("active", p.id === `kbpanel-${APP.kbTab}`));
      updateKbBadge();
    });
  });

  // Learning Center: Full Self-Evolution Trade Source & Filter Chips
  document.querySelectorAll("#evoTradeSourceTabs .seg-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#evoTradeSourceTabs .seg-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.evoTradeSource = btn.dataset.tsrc;
      $("evoTradeFilters").style.display = APP.evoTradeSource === "evo" ? "flex" : "none";
      $("exitReasonStrip").style.display = APP.evoTradeSource === "evo" ? "flex" : "none";
      renderEvoTradesTable("evoTradesHead", "evoTradesBody", APP.evoTradeSource, APP.evoTradeFilter, 200);
    });
  });

  document.querySelectorAll("#evoTradeFilters .fchip").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#evoTradeFilters .fchip").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.evoTradeFilter = btn.dataset.flt;
      renderEvoTradesTable("evoTradesHead", "evoTradesBody", APP.evoTradeSource, APP.evoTradeFilter, 200);
    });
  });

  // Market Sub-Tabs
  document.querySelectorAll("#marketSubTabs .seg-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#marketSubTabs .seg-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.currentSubTab = btn.dataset.sub;
      renderMarketTable();
    });
  });

  $("manualRefreshBtn")?.addEventListener("click", async () => {
    APP.countdown = 20;
    if ($("refreshCountdown")) $("refreshCountdown").textContent = "20s";
    if (APP.isCloudStatic) {
      await ensureCloudSnapshot(true);
      await Promise.all([loadAutoEvolution(true), loadOverview(true), loadDailyFunnel(true)]);
      await refreshCloudBrowserLiveTicks();
      showToast("云端快照与实时盘口已更新");
    } else {
      await Promise.all([loadAutoEvolution(true), loadOverview(true), loadDailyFunnel(true)]);
      showToast("实时行情、学习成果与交易记录已刷新");
    }
  });

  $("autoRefreshBtn")?.addEventListener("click", () => {
    APP.autoRefresh = !APP.autoRefresh;
    $("autoRefreshBtn").innerHTML = APP.autoRefresh ? `<span id="refreshCountdown">${APP.countdown}s</span>` : `<span>暂停</span>`;
  });

  $("rescanRadarBtn")?.addEventListener("click", () => loadDailyFunnel(false));
  $("stockAnalyzeBtn")?.addEventListener("click", () => loadStockAnalysis($("stockDirectInput").value));
  $("stockDirectInput")?.addEventListener("keydown", (e) => { if (e.key === "Enter") loadStockAnalysis($("stockDirectInput").value); });

  const eqCanvas = $("liveCurveCanvas");
  if (eqCanvas) {
    eqCanvas.addEventListener("mousemove", (e) => {
      const st = APP.liveChartState;
      if (!st || !st.labels.length) return;
      const rect = eqCanvas.getBoundingClientRect();
      const plotW = Math.max(1, rect.width - 82);
      const frac = Math.max(0, Math.min(1, (e.clientX - rect.left - 16) / plotW));
      const idx = st.labels.length === 1 ? 0 : Math.round(frac * (st.labels.length - 1));
      drawActiveEquityChart(idx);
    });
    eqCanvas.addEventListener("mouseleave", () => drawActiveEquityChart(-1));
  }

  const kCanvas = $("klineCanvas");
  if (kCanvas) {
    kCanvas.addEventListener("mousemove", (e) => {
      const st = APP.klineState;
      if (!st || !st.bars || !st.bars.length) return;
      const rect = kCanvas.getBoundingClientRect();
      const idx = Math.floor(((e.clientX - rect.left - 12) / Math.max(1, rect.width - 88)) * st.bars.length);
      if (idx >= 0 && idx < st.bars.length) drawKlineCanvas(idx, e.clientY - rect.top);
    });
    kCanvas.addEventListener("mouseleave", () => drawKlineCanvas(-1, -1));
  }

  window.addEventListener("resize", () => {
    if (APP.currentStock) drawKlineCanvas(-1, -1);
    if (APP.evoData) drawActiveEquityChart(-1);
  });

  if (APP.isCloudStatic && $("syncCloudEvoBtn")) {
    $("syncCloudEvoBtn").style.display = "none";
  }

  $("syncCloudEvoBtn")?.addEventListener("click", async () => {
    const btn = $("syncCloudEvoBtn");
    btn.disabled = true; btn.textContent = "同步中...";
    try {
      const res = await apiPost("/api/sync-cloud", {});
      await loadAutoEvolution(true);
      showToast(`云端同步完成 · Gen ${res.active_gen} (${res.synced_count} 文件)`);
    } catch (err) {
      showToast("同步失败: " + err.message);
    } finally {
      btn.disabled = false; btn.textContent = "同步云端";
    }
  });
}

// =========================================================================
// Boot
// =========================================================================
document.addEventListener("DOMContentLoaded", async () => {
  setupSearch();
  bindEvents();
  startAutoRefreshLoop();
  await Promise.all([
    loadAutoEvolution(true),
    loadOverview(true),
    loadDailyFunnel(true),
  ]);
  if (APP.isCloudStatic) {
    renderSystemTelemetry(APP.cloudSnap?.llm_status || null);
    refreshCloudBrowserLiveTicks();
  }
});

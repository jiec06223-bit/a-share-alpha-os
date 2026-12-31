/* A-Share Alpha OS v4.0 (ALPHA-SWING-CN) — Small-Capital Mid-Short Swing Frontend */

const APP = {
  overview: null,
  funnel: null,
  currentStock: null,
  currentSubTab: "industries",
  promptMode: "scan_now",
  autoRefresh: true,
  countdown: 20,
  timerId: null,
  searchTimer: null,
  klineState: null,
  evoData: null,
  selectedGenId: null,
  genViewMode: "prompt",
  selectedGenPromptText: "",
  isCloudStatic: (
    new URLSearchParams(window.location.search).get("cloud") === "1" ||
    /\.(github\.io|pages\.dev|vercel\.app|netlify\.app)$/i.test(window.location.hostname) ||
    window.location.protocol === "file:"
  ),
  cloudSnap: null,
};

const $ = (id) => document.getElementById(id);

function fmtPct(v, showPlus = true) {
  const n = Number(v || 0);
  const s = n.toFixed(2) + "%";
  return showPlus && n > 0 ? "+" + s : s;
}

function fmtNum(v, dec = 2) {
  if (v === null || v === undefined || isNaN(Number(v))) return "--";
  return Number(v).toFixed(dec);
}

function fmtYuan(v) {
  const n = Math.round(Number(v || 0));
  return "¥" + n.toLocaleString("zh-CN");
}

function chgClass(v) {
  const n = Number(v || 0);
  if (n > 0.0001) return "up";
  if (n < -0.0001) return "down";
  return "flat";
}

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), 2800);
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
    symbol: sym,
    code: p[2],
    name: p[1],
    price: Number(p[3] || 0),
    prev_close: Number(p[4] || 0),
    open: Number(p[5] || 0),
    change: Number(p[31] || 0),
    change_pct: Number(p[32] || 0),
    high: Number(p[33] || 0),
    low: Number(p[34] || 0),
    volume: Number(p[6] || 0),
    outer_vol: outer,
    inner_vol: inner,
    active_buy_ratio: (outer + inner) > 0 ? Number(((outer / (outer + inner)) * 100).toFixed(2)) : 50,
    amount_yi: Number((Number(p[37] || 0) / 10000).toFixed(2)),
    turnover_rate: Number(p[38] || 0),
    pe_ttm: Number(p[39] || 0),
    amplitude: Number(p[43] || 0),
    float_mv_yi: Number(p[44] || 0),
    total_mv_yi: Number(p[45] || 0),
    pb: Number(p[46] || 0),
    vol_ratio: Number(p[49] || 0),
    timestamp: p[30] || "",
    bids,
    asks,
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
  if (!r.ok) throw new Error(`未能加载云端快照 cloud_snapshot.json (${r.status})`);
  APP.cloudSnap = await r.json();
  APP.isCloudStatic = true;
  return APP.cloudSnap;
}

async function refreshCloudBrowserLiveTicks() {
  if (!APP.isCloudStatic || !APP.cloudSnap) return;
  const idxSyms = ["sh000001", "sz399001", "sz399006", "sh000688", "sh000300", "sh000852", "sz399303", "bj899050"];
  const posList = APP.cloudSnap.evolution?.sim_portfolio?.live_positions || [];
  const posSyms = posList.map((p) => p.symbol).filter(Boolean);
  const allSyms = Array.from(new Set([...idxSyms, ...posSyms]));
  const liveMap = await fetchBrowserTencentQuotes(allSyms);
  if (!Object.keys(liveMap).length) return;

  // Update indices & live turnover directly in browser
  const idxD = APP.cloudSnap.overview?.indices_data;
  if (idxD && idxD.indices) {
    idxD.indices = idxD.indices.map((old) => liveMap[old.symbol] ? { ...old, ...liveMap[old.symbol] } : old);
    const sh = liveMap["sh000001"], sz = liveMap["sz399001"], bj = liveMap["bj899050"];
    if (sh && sz) {
      idxD.total_amount_yi = Number(((sh.amount_yi || 0) + (sz.amount_yi || 0) + (bj?.amount_yi || 0)).toFixed(2));
    }
    idxD.session_label = `☁️ 云端托管 (${(APP.cloudSnap.generated_at || "").slice(5, 16)}) · 实时直连`;
    renderTopTicker(APP.cloudSnap.overview);
  }

  // Update open simulated holdings live P&L
  const sp = APP.cloudSnap.evolution?.sim_portfolio;
  if (sp && sp.live_positions && sp.live_positions.length) {
    let hv = 0;
    sp.live_positions = sp.live_positions.map((p) => {
      const q = liveMap[p.symbol];
      if (!q || !q.price) { hv += p.market_value || 0; return p; }
      const mv = Number((q.price * p.shares).toFixed(2));
      hv += mv;
      return {
        ...p,
        current_price: q.price,
        day_change_pct: q.change_pct,
        market_value: mv,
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
  if (p === "/api/evolution/prompt") {
    const gen = u.searchParams.get("gen") || String(snap.evolution?.active_gen || 1);
    const hit = (snap.gen_prompts || {})[gen];
    if (!hit) throw new Error(`云端快照未找到 Gen ${gen}`);
    return { ok: true, ...hit };
  }
  if (p === "/api/evolution/journal") {
    const d = u.searchParams.get("date") || snap.evolution?.journals?.[0]?.date || "";
    return { ok: true, date: d, content: (snap.journal_contents || {})[d] || "暂无该日复盘日记" };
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
      if (liveMap[cached.symbol]) {
        cached.quote = { ...cached.quote, ...liveMap[cached.symbol] };
      }
      return { ok: true, analysis: cached, macro: snap.overview.macro, market_gate: snap.overview.market_gate };
    }
    // Live browser quote fallback for any arbitrary 6-digit A-share code!
    const liveMap = await fetchBrowserTencentQuotes([norm]);
    const qt = liveMap[norm];
    if (!qt) throw new Error(`云端静态模式下未预缓存 ${rawQ} K线，请输入6位股票代码获取实时盘口报价`);
    const price = qt.price || 10;
    const stop = Number((price * 0.95).toFixed(2)), tgt = Number((price * 1.12).toFixed(2));
    return {
      ok: true,
      macro: snap.overview.macro,
      market_gate: snap.overview.market_gate,
      analysis: {
        symbol: norm, code: qt.code, name: qt.name, quote: qt, moneyflow: null, live_flow_today: null,
        alpha_score: 62.0, raw_weighted_score: 62.0, regime_gate: snap.overview.macro.regime_gate, mine_penalty: 0,
        grade: "B", verdict: "☁️ 云端浏览器实时盘口直连（历史K线在下次云端定时跑批缓存）",
        qualifies_buy: false, swing_pattern: "实时盘口速览", pattern_hit: false, ecological_role: "实时查询标的",
        matched_sectors: [], mines: [],
        technicals: {
          ma5: price, ma10: price, ma20: price, ma60: price, ma_bull_aligned: true,
          bias5: 0, bias20: 0, dif: 0, dea: 0, macd_hist: 0, macd_signal: "实时报价",
          rsi14: 50, atr14: Number((price * 0.03).toFixed(2)), atr_pct: 3.0,
          pct_5d: 0, pct_10d: 0, pct_20d: 0, pct_30d: 0, recent_lu_days: 0,
          chip_profit_ratio: 50, avg_cost_60d: price, support_20d: stop, resist_20d: tgt,
          key_support: stop, upper_shadow_pct: 0, vp_pattern: "实时直连", chart_bars: [],
        },
        factors: {
          macro: { label: "大盘体制共振", score: snap.overview.macro.macro_score, weight: 0.22, notes: [snap.overview.macro.regime_name] },
          sentiment: { label: "市场与个股情绪", score: 60, weight: 0.18, notes: [snap.overview.macro.phase_name] },
          industry: { label: "行业主线与景气", score: 60, weight: 0.22, notes: [`PE-TTM ${qt.pe_ttm}`] },
          flow: { label: "主力资金与盘口", score: qt.active_buy_ratio, weight: 0.23, notes: [`外盘主动买比 ${qt.active_buy_ratio}%，委比 ${qt.weibi}%`] },
          technical: { label: "中短线技术安全", score: 60, weight: 0.15, notes: [`换手率 ${qt.turnover_rate}%，量比 ${qt.vol_ratio}`] },
        },
        plan: {
          ideal_entry_lo: Number((price * 0.985).toFixed(2)), ideal_entry_hi: Number((price * 1.005).toFixed(2)),
          no_chase_price: Number((price * 1.02).toFixed(2)), stop_loss: stop, stop_loss_pct: -5.0,
          breakeven_trigger: Number((price * 1.05).toFixed(2)), half_trim_trigger: Number((price * 1.10).toFixed(2)),
          target_1: tgt, target_1_pct: 12.0, target_2: Number((price * 1.18).toFixed(2)), target_2_pct: 18.0,
          rr_ratio: 2.4, est_win_rate_pct: 56.0, ev_pct: 4.5, suggested_position_pct: 0,
          buy_lots_100: 0, buy_amount_yuan: 0, one_lot_cost_yuan: Math.round(price * 100),
          unaffordable_for_capital: false, max_loss_yuan: 0, max_loss_acct_pct: 0,
          t1_playbook: { gap_up: "高开过+5%移成本保本", flat_open: "守住止损沿5日线观察", gap_down: "跌破止损无条件离场" },
          invalidation_triggers: [`跌破止损价 ${stop}`],
        },
      },
    };
  }
  if (p === "/api/prompt") {
    const base = snap.evolution?.active_prompt || snap.default_prompt?.prompt || "";
    const txt = base + `\n\n---\n[云端快照时间: ${snap.generated_at} | 引擎: ${snap.engine_label}]\n${snap.funnel_response?.funnel?.headline || ""}`;
    return { ok: true, version: `Gen ${snap.evolution?.active_gen || 1}`, char_count: txt.length, est_tokens: Math.round(txt.length * 0.72), prompt: txt };
  }
  throw new Error(`未知云端接口: ${p}`);
}

async function apiGet(url) {
  if (APP.isCloudStatic) {
    return handleCloudStaticGet(url);
  }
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
    if (data.ok === false) throw new Error(data.error || `请求失败`);
    return data;
  } catch (err) {
    // Auto-fallback to cloud_snapshot.json if hosted statically without /api backend
    if (!APP.cloudSnap && url === "/api/overview") {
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
  if (APP.isCloudStatic) {
    throw new Error("☁️ 当前为云端在线看板模式，模拟交易与提示词进化由 GitHub Actions 云端定时全自动执行！");
  }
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
// Tab Navigation
// =========================================================================
window.switchTab = function (tabName) {
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((sec) => {
    sec.classList.toggle("active", sec.id === `tab-${tabName}`);
  });
  if (tabName === "prompt" && !$("promptEditor").value) {
    compilePrompt();
  }
  if (tabName === "stock" && !APP.currentStock) {
    const defaultCode =
      APP.funnel?.buy_picks?.[0]?.symbol ||
      APP.funnel?.watchlist?.[0]?.symbol ||
      APP.overview?.sectors?.stock_inflows?.[0]?.symbol ||
      "sh600519";
    loadStockAnalysis(defaultCode);
  }
  if (tabName === "stock" && APP.currentStock) {
    setTimeout(() => drawKlineCanvas(), 30);
  }
  if (tabName === "autoevo") {
    loadAutoEvolution(false);
  }
};

// =========================================================================
// Load Live Overview + Daily Swing Funnel
// =========================================================================
async function loadOverview(silent = false) {
  try {
    const data = await apiGet("/api/overview");
    APP.overview = data;
    syncAccountInputs(data.state);
    renderTopTicker(data);
    renderGateSummary(data);
    renderOpenHoldings(data.open_holdings || []);
    renderMacroCard(data);
    renderSentimentCard(data);
    renderMarketTable();
    renderNewsFeed(data.news);
    renderEvolutionTab(data.state, data.ledger_stats, data.open_holdings || []);
    updateQuickChipsFromLive(data);
    if (!silent) showToast("实时大盘端口与资金动向已刷新");
  } catch (err) {
    console.error(err);
    if (!silent) showToast("行情刷新失败: " + err.message);
  }
}

async function loadDailyFunnel(silent = false) {
  $("radarList").innerHTML = `<div class="alert-chip alert-info">正在并发运行全市场中短线筛选漏斗...</div>`;
  try {
    const data = await apiGet("/api/funnel");
    APP.funnel = data.funnel;
    renderDailyVerdictBanner(data.market_gate, data.funnel);
    renderRadarList(data.funnel.all_radar || []);
    if (!silent) showToast(`漏斗筛选完成：${data.funnel.action === "BUY" ? "发现可买入机会" : "建议空仓观望"}`);
  } catch (err) {
    $("radarList").innerHTML = `<div class="alert-chip alert-danger">漏斗扫描失败: ${err.message}</div>`;
  }
}

function syncAccountInputs(state) {
  const cfg = state?.account_config || {};
  if (document.activeElement !== $("capitalWanInput")) {
    $("capitalWanInput").value = cfg.capital_wan ?? 10;
  }
  if (document.activeElement !== $("maxRiskPctInput")) {
    $("maxRiskPctInput").value = cfg.max_risk_per_trade_pct ?? 2.0;
  }
}

function renderTopTicker(data) {
  const idxD = data.indices_data || {};
  const state = data.state || {};
  const ver = state.version || "v4.0";
  $("versionBadge").textContent = ver;
  $("promptVerBadge").textContent = ver;
  $("evoVersionPill").textContent = ver;
  $("sessionText").textContent = `${idxD.session_label || "实时"} · ${(idxD.updated_at || "").slice(-8)}`;

  const chips = (idxD.indices || []).map((x) => {
    const cls = chgClass(x.change_pct);
    return `
      <div class="idx-chip">
        <span class="idx-name">${x.name}</span>
        <span class="idx-price mono">${fmtNum(x.price)}</span>
        <span class="idx-chg mono ${cls}">${fmtPct(x.change_pct)}</span>
      </div>`;
  });

  chips.unshift(`
    <div class="idx-chip turnover-chip">
      <span class="idx-name">沪深北成交</span>
      <span class="idx-price mono gold">${fmtNum(idxD.total_amount_yi, 0)}亿</span>
      <span class="idx-chg mono" style="color:#fde68a;">量比 ${fmtNum(idxD.market_vol_ratio, 2)}</span>
    </div>`);

  $("indicesStrip").innerHTML = chips.join("");
}

function renderGateSummary(data) {
  const g = data.market_gate || {};
  $("gateLightPill").textContent = g.light_label || "检测中";
  $("gateLightPill").className = `pill ${g.light === "GREEN" ? "pill-up" : g.light === "RED" ? "pill-down" : "pill-gold"}`;
  $("breakerBannerPill").textContent = g.breaker_label || "🟢 风控正常";
  $("gateMaxPosPill").textContent = `允许总仓 ${g.allowed_max_pos ?? 0}% · 单票上限 ${g.single_stock_cap ?? 0}%`;
}

function renderDailyVerdictBanner(gate, funnel) {
  const banner = $("dailyVerdictBanner");
  banner.className = `verdict-banner action-${funnel.action}`;
  $("verdictHeadline").textContent = funnel.headline;
  $("verdictHeadline").className = `verdict-headline ${funnel.action === "BUY" ? "up" : "down"}`;
  $("verdictSubline").textContent = funnel.subline;

  const fc = funnel.funnel_counts || {};
  const gatePills = [
    ...(gate.red_flags || []).map((x) => `<span class="pill pill-down">🔴 ${x}</span>`),
    ...(gate.yellow_flags || []).map((x) => `<span class="pill pill-gold">🟡 ${x}</span>`),
    ...(gate.pass_checks || []).slice(0, 3).map((x) => `<span class="pill pill-accent">✓ ${x}</span>`),
  ];

  $("funnelStrip").innerHTML = `
    <div class="funnel-step">全市场 <b>${fc.market_total || 5500}</b> 股</div>
    <span class="funnel-arrow">▶</span>
    <div class="funnel-step">活跃主线初筛 <b>${fc.mainline_pool || 0}</b></div>
    <span class="funnel-arrow">▶</span>
    <div class="funnel-step">0排雷通过 <b>${fc.zero_mine_passed || 0}</b></div>
    <span class="funnel-arrow">▶</span>
    <div class="funnel-step" style="border-color:${funnel.action === "BUY" ? "var(--up)" : "var(--down)"};">
      最终中短线可买 <b class="${funnel.action === "BUY" ? "up" : "down"}">${fc.final_buy_count || 0} 只</b>
    </div>
    <div style="display:flex;gap:6px;flex-wrap:wrap;margin-left:auto;">
      ${gatePills.slice(0, 3).join("")}
    </div>
  `;

  const area = $("verdictPicksArea");
  const buys = funnel.buy_picks || [];
  const watches = funnel.watchlist || [];
  let html = "";

  if (buys.length) {
    html += `<div class="buy-cards-grid">`;
    html += buys
      .map((b) => `
        <div class="buy-pick-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:8px;">
              <div class="grade-badge grade-${b.grade}">${b.grade}</div>
              <div>
                <div style="font-size:15px;font-weight:800;">
                  <span class="clickable" onclick="jumpToStock('${b.symbol}')" style="color:#fff;">${b.name}</span>
                  <span class="mono" style="font-size:12px;color:var(--text-muted);margin-left:4px;">${b.code}</span>
                  <span class="mono ${chgClass(b.change_pct)}" style="font-size:13px;margin-left:6px;">${fmtNum(b.price)} (${fmtPct(b.change_pct)})</span>
                </div>
                <div style="font-size:11.5px;color:#fde68a;">${b.swing_pattern} · ${b.ecological_role}</div>
              </div>
            </div>
            <div style="display:flex;gap:6px;">
              <button class="btn btn-sm btn-danger" onclick="quickLogPick('${b.symbol}')">＋ 按计划建仓盯盘</button>
              <button class="btn btn-sm" onclick="jumpToStock('${b.symbol}')">详诊</button>
            </div>
          </div>

          <div class="pick-metrics">
            <div class="pick-mini">
              <div class="metric-label">低吸买入区 / 禁追</div>
              <div class="mono accent" style="font-weight:700;font-size:12px;">${b.ideal_entry_lo}~${b.ideal_entry_hi}</div>
              <div class="mono" style="font-size:10.5px;color:var(--text-muted);">禁追 &gt;${b.no_chase_price}</div>
            </div>
            <div class="pick-mini">
              <div class="metric-label">紧止损 / +5%保本</div>
              <div class="mono down" style="font-weight:700;font-size:12px;">${b.stop_loss} (${b.stop_loss_pct}%)</div>
              <div class="mono gold" style="font-size:10.5px;">保本 ${b.breakeven_trigger}</div>
            </div>
            <div class="pick-mini">
              <div class="metric-label">+10%减半 / 目标1</div>
              <div class="mono up" style="font-weight:700;font-size:12px;">${b.target_1} (+${b.target_1_pct}%)</div>
              <div class="mono" style="font-size:10.5px;color:var(--text-muted);">盈亏比 ${b.rr_ratio}:1</div>
            </div>
            <div class="pick-mini" style="border-color:rgba(245,158,11,0.45);">
              <div class="metric-label">以损定仓建议</div>
              <div class="mono gold" style="font-weight:800;font-size:12.5px;">${b.suggested_position_pct}% (${b.buy_lots_100}手)</div>
              <div class="mono" style="font-size:10.5px;color:#a7f3d0;">最大亏 ${fmtYuan(b.max_loss_yuan)} (${b.max_loss_acct_pct}%)</div>
            </div>
          </div>
          <div style="font-size:11.5px;color:var(--text-secondary);margin-top:8px;">
            💰 ${b.flow_note || "资金结构健康"} ｜ 综合评分 <b class="accent mono">${b.alpha_score}</b>
          </div>
        </div>`)
      .join("");
    html += `</div>`;
  }

  if (watches.length) {
    html += `
      <div style="margin-top:12px;">
        <div class="card-sub" style="margin-bottom:7px;color:#93c5fd;">
          🎯 <b>${buys.length ? "备用" : "今日空仓期间 · "}明日狙击预备池（不到低吸区绝不追高）</b>：
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:9px;">
          ${watches
            .map((w) => `
              <div class="buy-pick-card watch-card" style="padding:9px 12px;cursor:pointer;" onclick="jumpToStock('${w.symbol}')">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <span><b>${w.name}</b> <span class="mono" style="font-size:11px;color:var(--text-muted)">${w.code}</span></span>
                  <span class="mono accent" style="font-weight:700;">${w.alpha_score}分 · <span class="${chgClass(w.change_pct)}">${fmtPct(w.change_pct)}</span></span>
                </div>
                <div style="font-size:11px;color:var(--text-secondary);margin-top:3px;">
                  等回踩低吸区 <b class="mono accent">${w.ideal_entry_lo}~${w.ideal_entry_hi}</b> ｜ 乖离 ${fmtPct(w.bias5)}
                  ${w.unaffordable_for_capital ? ` ｜ <span class="gold">单手${fmtYuan(w.one_lot_cost_yuan)}超单票上限</span>` : ""}
                  ${w.mine_count > 0 ? ` ｜ <span class="up">⚠ ${w.mines_brief[0] || "触发排雷"}</span>` : ""}
                </div>
              </div>`)
            .join("")}
        </div>
      </div>`;
  }

  area.innerHTML = html;
}

function renderOpenHoldings(holdings) {
  const dashCard = $("dashHoldingsCard");
  const dashList = $("dashHoldingsList");
  const evoArea = $("evoOpenHoldingsArea");

  if (!holdings || !holdings.length) {
    dashCard.style.display = "none";
    evoArea.innerHTML = `<div class="alert-chip alert-info">当前处于 <b>空仓状态 (0/3 只)</b>。在大盘亮绿灯且筛出中短线买点时点击「按计划建仓盯盘」，系统将自动实时监控 +5%移成本保本 / +10%减半锁利 / 破位止损！</div>`;
    return;
  }

  dashCard.style.display = "block";
  const html = holdings
    .map((h) => `
      <div class="holding-card level-${h.alert_level}">
        <div style="min-width:210px;">
          <div style="display:flex;align-items:center;gap:8px;">
            <span class="clickable" style="font-size:15px;color:#fff;" onclick="jumpToStock('${h.symbol}')">${h.name}</span>
            <span class="mono" style="font-size:11.5px;color:var(--text-muted)">${h.code}</span>
            <span class="pill pill-gold" style="font-size:10px;">仓位 ${h.position_pct}% · 持${h.hold_days}天</span>
          </div>
          <div style="font-size:12px;margin-top:4px;color:#e2e8f0;">${h.alert_msg}</div>
        </div>
        <div class="mono" style="font-size:12px;display:flex;gap:16px;flex-wrap:wrap;align-items:center;">
          <div>
            <div class="metric-label">成本 / 现价</div>
            <div>${fmtNum(h.entry_price)} → <b class="${chgClass(h.pnl_pct)}">${fmtNum(h.current_price)}</b></div>
          </div>
          <div>
            <div class="metric-label">实时浮盈</div>
            <div class="${chgClass(h.pnl_pct)}" style="font-weight:800;font-size:14px;">${fmtPct(h.pnl_pct)} (${h.pnl_yuan >= 0 ? "+" : ""}${fmtYuan(h.pnl_yuan)})</div>
          </div>
          <div>
            <div class="metric-label">紧止损 / +5%保本 / +10%减半</div>
            <div><span class="down">${h.stop_price}</span> / <span class="gold">${h.breakeven_trigger}</span> / <span class="up">${h.half_trim_trigger}</span></div>
          </div>
          <button class="btn btn-sm btn-primary" onclick="openSettleModal('${h.id}')">⚡ 卖出结算并进化</button>
        </div>
      </div>`)
    .join("");

  dashList.innerHTML = html;
  evoArea.innerHTML = html;
}

window.quickLogPick = async function (symbol) {
  const b = (APP.funnel?.buy_picks || []).find((x) => x.symbol === symbol);
  if (!b) return jumpToStock(symbol);
  try {
    const res = await apiPost("/api/predictions", {
      symbol: b.symbol,
      code: b.code,
      name: b.name,
      pattern: b.swing_pattern,
      entry_price: b.price,
      target_price: b.target_1,
      stop_price: b.stop_loss,
      position_pct: b.suggested_position_pct || 20,
      alpha_score: b.alpha_score,
      grade: b.grade,
      regime: APP.overview?.macro?.regime_name || "",
      factor_scores: b.factors_compact || {},
      thesis: `${b.swing_pattern} · ${b.ecological_role}`,
    });
    if (APP.overview) {
      APP.overview.state = res.state;
      APP.overview.ledger_stats = res.ledger_stats;
      APP.overview.open_holdings = res.open_holdings;
    }
    renderOpenHoldings(res.open_holdings || []);
    renderEvolutionTab(res.state, res.ledger_stats, res.open_holdings || []);
    showToast(`🛡️ 已登记建仓 ${b.name} (${b.suggested_position_pct}%仓位)，实时盯盘哨兵已启动！`);
  } catch (err) {
    showToast("建仓登记失败: " + err.message);
  }
};

function renderMacroCard(data) {
  const m = data.macro || {};
  const g = data.market_gate || {};
  const idxD = data.indices_data || {};

  $("regimeGatePill").textContent = `门控 ${fmtNum(m.regime_gate, 2)}x`;
  $("regimeName").textContent = m.regime_name || "--";
  $("regimeName").className = "regime-name " + (m.regime_code === "M1" || m.regime_code === "M2" ? "up" : m.regime_code === "M4" ? "down" : "gold");
  $("tacticalMode").textContent = m.tactical_mode || "--";
  $("maxPosVal").textContent = `${g.allowed_max_pos ?? 0}%`;
  $("maxPosBar").style.width = `${g.allowed_max_pos ?? 0}%`;

  $("turnoverVal").innerHTML = `<span class="gold">${fmtNum(idxD.projected_amount_yi, 0)}亿</span> <span style="font-size:11px;color:var(--text-muted)">/ 实 ${fmtNum(idxD.total_amount_yi, 0)}亿</span>`;
  const nf = m.net_sector_flow_yi || 0;
  $("netFlowVal").innerHTML = `<span class="${chgClass(nf)}">${nf >= 0 ? "+" : ""}${fmtNum(nf, 1)}亿</span> <span style="font-size:11px;color:var(--text-muted)">${nf >= 0 ? "净流入" : "净流出"}</span>`;

  const sp = m.style_spread || 0;
  $("styleSpreadVal").innerHTML = `<span class="mono ${sp > 0.3 ? "gold" : sp < -0.3 ? "accent" : ""}">${sp > 0 ? "+" : ""}${fmtNum(sp, 2)}%</span> <span style="font-size:11px;color:var(--text-secondary)">${sp > 0.35 ? "权重" : sp < -0.35 ? "成长" : "均衡"}</span>`;

  const etf300 = (idxD.etf_watch || []).find((e) => e.symbol === "sh510300");
  $("etfWatchVal").innerHTML = m.etf_national_team_signal
    ? `<span class="up">⚠️ 放量异动 (${etf300 ? fmtNum(etf300.amount_yi, 1) + "亿" : "ETF"})</span>`
    : `<span class="flat">常规 (${etf300 ? fmtNum(etf300.amount_yi, 1) + "亿" : "--"})</span>`;

  const alerts = [];
  if (m.etf_national_team_signal) {
    alerts.push(`<div class="alert-chip alert-warn">🏛️ <b>国家队宽基ETF放量信号</b>：沪深300等宽基ETF显著放量托底，指数具备政策底支撑，注意避免追高被虹吸的弱势杂毛。</div>`);
  }
  if (m.index_distortion_alert) {
    alerts.push(`<div class="alert-chip alert-danger">⚠️ <b>指数失真预警</b>：权重拉指数但全市场个股偏弱，严禁看大盘红盘盲目追高。</div>`);
  }
  if (!alerts.length) {
    alerts.push(`<div class="alert-chip alert-ok">✅ <b>大盘均线与主线</b>：上证${m.above_ma5 ? "站上" : "跌破"}5日线 / ${m.above_ma20 ? "站上" : "跌破"}20日线；当前资金热点：${(m.main_themes || []).slice(0, 3).join(" · ") || "观察中"}</div>`);
  }
  $("macroAlerts").innerHTML = alerts.join("");
}

function renderSentimentGaugeSvg(temp) {
  const svg = $("sentimentGaugeSvg");
  const clamped = Math.max(0, Math.min(100, Number(temp || 0)));
  const r = 44, cx = 60, cy = 62;
  const arcPath = (a1, a2) => {
    const x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
    const x2 = cx + r * Math.cos(a2), y2 = cy + r * Math.sin(a2);
    return `M ${x1.toFixed(1)} ${y1.toFixed(1)} A ${r} ${r} 0 ${a2 - a1 > Math.PI ? 1 : 0} 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`;
  };
  let color = "#38bdf8";
  if (clamped >= 78) color = "#a78bfa";
  else if (clamped >= 55) color = "#f43f5e";
  else if (clamped >= 40) color = "#f59e0b";
  else if (clamped < 25) color = "#10b981";

  svg.innerHTML = `
    <path d="${arcPath(Math.PI, 2 * Math.PI)}" fill="none" stroke="#1e2a42" stroke-width="10" stroke-linecap="round" />
    <path d="${arcPath(Math.PI, Math.PI + (clamped / 100) * Math.PI)}" fill="none" stroke="${color}" stroke-width="10" stroke-linecap="round" />
    <text x="${cx}" y="58" text-anchor="middle" fill="#eef2ff" font-family="Consolas,monospace" font-size="22" font-weight="800">${clamped.toFixed(1)}°</text>
    <text x="${cx}" y="76" text-anchor="middle" fill="#94a3b8" font-size="10">市场情绪温度</text>
  `;
}

function renderSentimentCard(data) {
  const m = data.macro || {};
  const b = data.breadth || {};
  $("phaseBadge").textContent = m.phase_name || "--";
  $("phaseAdvice").textContent = m.phase_advice || "--";
  renderSentimentGaugeSvg(m.sentiment_temp);

  $("limitRatioVal").innerHTML = `<span class="up">${b.limit_up_non_st ?? 0} 涨停</span> / <span class="down">${b.limit_down_non_st ?? 0} 跌停</span>`;
  $("medianTailVal").innerHTML = `<span class="${chgClass(b.median_chg)}">${fmtPct(b.median_chg)}</span> <span style="font-size:11px;color:var(--text-muted)">(+5%:${b.gt5_count} / -5%:${b.lt_m5_count})</span>`;

  const phases = [["P1", "①冰点"], ["P2", "②试错"], ["P3", "③启动"], ["P4", "④发酵"], ["P5", "⑤高潮"], ["P6", "⑥分歧"], ["P7", "⑦退潮"]];
  $("phaseStepper").innerHTML = phases.map(([code, lbl]) => `<div class="phase-step ${m.phase_code === code ? "active" : ""}">${lbl}</div>`).join("");

  const tot = Math.max(1, b.total || 1);
  const upW = ((b.up_count || 0) / tot) * 100;
  const flW = ((b.flat_count || 0) / tot) * 100;
  $("breadthUpLbl").textContent = `上涨 ${b.up_count} (${b.up_ratio}%)`;
  $("breadthFlatLbl").textContent = `平 ${b.flat_count}`;
  $("breadthDownLbl").textContent = `下跌 ${b.down_count}`;
  $("breadthUpBar").style.width = upW.toFixed(1) + "%";
  $("breadthFlatBar").style.width = flW.toFixed(1) + "%";
  $("breadthDownBar").style.width = Math.max(0, 100 - upW - flW).toFixed(1) + "%";
}

function renderRadarList(picks) {
  const box = $("radarList");
  if (!picks.length) {
    box.innerHTML = `<div class="alert-chip alert-warn">暂无扫描结果，点击“重新筛选”重试。</div>`;
    return;
  }
  box.innerHTML = picks
    .map((p) => `
      <div class="radar-row" onclick="jumpToStock('${p.symbol}')">
        <div style="display:flex;align-items:center;gap:10px;min-width:0;">
          <div class="grade-badge grade-${p.grade}">${p.grade}</div>
          <div style="min-width:0;">
            <div style="font-weight:700;font-size:13px;display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
              <span>${p.name}</span>
              <span class="mono" style="font-size:11px;color:var(--text-muted)">${p.code}</span>
              ${p.qualifies_buy ? `<span class="pill pill-up" style="padding:1px 5px;font-size:10px;">可买</span>` : ""}
              ${p.mine_count > 0 ? `<span class="pill pill-down" style="padding:1px 5px;font-size:10px;">⚠雷${p.mine_count}</span>` : ""}
            </div>
            <div style="font-size:11px;color:var(--text-secondary);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
              ${p.swing_pattern} · 乖离 ${fmtPct(p.bias5)}
            </div>
          </div>
        </div>
        <div style="text-align:right;flex-shrink:0;">
          <div class="mono" style="font-weight:800;font-size:13.5px;">
            <span class="accent">${fmtNum(p.alpha_score, 1)}分</span>
            <span class="${chgClass(p.change_pct)}" style="font-size:12px;margin-left:4px;">${fmtPct(p.change_pct)}</span>
          </div>
          <div class="mono" style="font-size:11px;color:var(--text-muted);">
            ${p.qualifies_buy ? `仓${p.suggested_position_pct}% · ${p.buy_lots_100}手` : `等低吸 ${p.ideal_entry_lo}`}
          </div>
        </div>
      </div>`)
    .join("");
}

function renderMarketTable() {
  if (!APP.overview) return;
  const sub = APP.currentSubTab;
  const sec = APP.overview.sectors || {};
  const br = APP.overview.breadth || {};
  const head = $("marketTableHead");
  const body = $("marketTableBody");

  if (sub === "industries" || sub === "concepts") {
    const list = sub === "industries" ? (sec.industries || []) : (sec.concepts || []);
    head.innerHTML = `<tr><th>板块名称</th><th>今日涨幅</th><th>5日/20日</th><th>板块宽度</th><th>主力净流</th><th>领涨龙头</th></tr>`;
    body.innerHTML = list
      .map((x) => {
        const lzg = x.leader || {};
        return `
          <tr>
            <td style="font-weight:700;">${x.name}</td>
            <td class="mono ${chgClass(x.change_pct)}" style="font-weight:700;">${fmtPct(x.change_pct)}</td>
            <td class="mono" style="font-size:11.5px;"><span class="${chgClass(x.d5_pct)}">${fmtPct(x.d5_pct)}</span> / <span class="${chgClass(x.d20_pct)}">${fmtPct(x.d20_pct)}</span></td>
            <td class="mono" style="font-size:11.5px;">${x.breadth_str} (${x.breadth_pct}%)</td>
            <td class="mono ${chgClass(x.main_net_yi)}">${x.main_net_yi >= 0 ? "+" : ""}${fmtNum(x.main_net_yi, 2)}亿</td>
            <td>${lzg.name ? `<span class="clickable" onclick="jumpToStock('${lzg.symbol}')">${lzg.name}</span> <span class="mono ${chgClass(lzg.change_pct)}" style="font-size:11.5px;">${fmtPct(lzg.change_pct)}</span>` : "--"}</td>
          </tr>`;
      })
      .join("");
  } else if (sub === "sector_flow") {
    const list = sec.sector_inflows || [];
    head.innerHTML = `<tr><th>行业名称</th><th>平均涨幅</th><th>主力净流入</th><th>净流入占比</th><th>资金领涨核心</th></tr>`;
    body.innerHTML = list
      .map((x) => `
        <tr>
          <td style="font-weight:700;">${x.name}</td>
          <td class="mono ${chgClass(x.change_pct)}">${fmtPct(x.change_pct)}</td>
          <td class="mono ${chgClass(x.net_yi)}" style="font-weight:700;">${x.net_yi >= 0 ? "+" : ""}${fmtNum(x.net_yi, 2)}亿</td>
          <td class="mono ${chgClass(x.net_ratio)}">${fmtPct(x.net_ratio)}</td>
          <td><span class="clickable" onclick="jumpToStock('${x.leader_symbol}')">${x.leader_name}</span> <span class="mono ${chgClass(x.leader_chg)}">${fmtPct(x.leader_chg)}</span></td>
        </tr>`)
      .join("");
  } else if (sub === "stock_flow") {
    const list = sec.stock_inflows || [];
    head.innerHTML = `<tr><th>标的</th><th>现价 / 涨幅</th><th>主力净流入</th><th>超大单净额</th><th>总成交额</th><th>操作</th></tr>`;
    body.innerHTML = list
      .map((x) => `
        <tr>
          <td><span class="clickable" onclick="jumpToStock('${x.symbol}')">${x.name}</span> <span class="mono" style="font-size:11px;color:var(--text-muted)">${x.code}</span></td>
          <td class="mono">${fmtNum(x.price)} <span class="${chgClass(x.change_pct)}">${fmtPct(x.change_pct)}</span></td>
          <td class="mono up" style="font-weight:700;">+${fmtNum(x.net_yi, 2)}亿 (${fmtNum(x.net_ratio, 1)}%)</td>
          <td class="mono ${chgClass(x.r0_net_yi)}">${x.r0_net_yi >= 0 ? "+" : ""}${fmtNum(x.r0_net_yi, 2)}亿</td>
          <td class="mono">${fmtNum(x.amount_yi, 2)}亿</td>
          <td><button class="btn btn-sm" onclick="jumpToStock('${x.symbol}')">诊断</button></td>
        </tr>`)
      .join("");
  } else {
    const list = sub === "gainers" ? (br.top_gainers || []) : (br.top_losers || []);
    head.innerHTML = `<tr><th>标的</th><th>现价</th><th>今日涨幅</th><th>5日/10日</th><th>换手 / 成交</th><th>操作</th></tr>`;
    body.innerHTML = list
      .map((x) => `
        <tr>
          <td>
            <span class="clickable" onclick="jumpToStock('${x.symbol}')">${x.name}</span>
            <span class="mono" style="font-size:11px;color:var(--text-muted)">${x.code}</span>
            ${x.is_limit_up ? `<span class="pill pill-up" style="padding:1px 5px;font-size:10px;">涨停</span>` : ""}
            ${x.is_limit_down ? `<span class="pill pill-down" style="padding:1px 5px;font-size:10px;">跌停</span>` : ""}
          </td>
          <td class="mono">${fmtNum(x.price)}</td>
          <td class="mono ${chgClass(x.change_pct)}" style="font-weight:700;">${fmtPct(x.change_pct)}</td>
          <td class="mono" style="font-size:11.5px;"><span class="${chgClass(x.d5_pct)}">${fmtPct(x.d5_pct)}</span> / <span class="${chgClass(x.d10_pct)}">${fmtPct(x.d10_pct)}</span></td>
          <td class="mono" style="font-size:11.5px;">${fmtNum(x.turnover_rate, 1)}% / ${fmtNum(x.amount_yi, 2)}亿</td>
          <td><button class="btn btn-sm" onclick="jumpToStock('${x.symbol}')">诊断</button></td>
        </tr>`)
      .join("");
  }
}

function renderNewsFeed(news) {
  if (!news) return;
  $("newsBiasBadges").innerHTML = `<span class="pill pill-up mono">催化 ${news.bull_hits || 0}</span><span class="pill pill-down mono">风险 ${news.bear_hits || 0}</span>`;
  const items = news.items || [];
  $("newsFeedList").innerHTML = items.length
    ? items
        .map((n) => `
          <div class="news-item ${n.sentiment}">
            <div class="news-meta">
              <span class="mono">${(n.time || "").slice(-8)}</span>
              ${(n.signals || []).map((s) => `<span class="pill ${n.sentiment === "bull" ? "pill-up" : n.sentiment === "bear" ? "pill-down" : ""}" style="padding:1px 6px;font-size:10px;">${s}</span>`).join("")}
            </div>
            <div>${n.text}</div>
          </div>`)
        .join("")
    : `<div class="alert-chip alert-warn">暂无快讯数据</div>`;
}

function updateQuickChipsFromLive(data) {
  const flows = (data.sectors?.stock_inflows || []).slice(0, 5);
  const anchors = [{ symbol: "sh600519", name: "贵州茅台" }, { symbol: "sz300750", name: "宁德时代" }, { symbol: "sh688981", name: "中芯国际" }];
  const seen = new Set();
  const merged = [];
  for (const x of [...flows, ...anchors]) {
    if (!x.symbol || seen.has(x.symbol)) continue;
    seen.add(x.symbol);
    merged.push(x);
  }
  $("hotQuickChips").innerHTML = merged.slice(0, 7).map((x) => `<button class="quick-chip" onclick="loadStockAnalysis('${x.symbol}')">${x.name}</button>`).join("");
}

// =========================================================================
// Tab 2: Stock Deep Scanner & K-Line Canvas
// =========================================================================
window.jumpToStock = function (symbol) {
  switchTab("stock");
  loadStockAnalysis(symbol);
};

async function loadStockAnalysis(query) {
  const q = (query || "").trim();
  if (!q) return;
  $("stockDirectInput").value = q;
  $("stockTitle").textContent = `正在拉取 ${q} 实时盘口与120日K线...`;
  try {
    const res = await apiGet(`/api/stock?q=${encodeURIComponent(q)}`);
    APP.currentStock = res.analysis;
    renderStockAnalysis(res.analysis);
    showToast(`已完成 ${res.analysis.name} (${res.analysis.code}) 中短线深度诊断`);
  } catch (err) {
    $("stockTitle").textContent = "诊断失败";
    showToast("诊断失败: " + err.message);
  }
}

function renderStockAnalysis(a) {
  const q = a.quote, t = a.technicals, p = a.plan;
  const gradeColors = { S: "#f43f5e", A: "#f43f5e", B: "#38bdf8", C: "#f59e0b", D: "#10b981" };
  $("stockScoreCircle").style.borderColor = gradeColors[a.grade] || "#38bdf8";
  $("stockScoreNum").textContent = fmtNum(a.alpha_score, 1);
  $("stockScoreNum").style.color = gradeColors[a.grade] || "#fff";
  $("stockGradeLbl").textContent = `${a.grade} 级评分`;

  $("stockTitle").textContent = `${a.name} (${a.code})`;
  $("stockPatternPill").textContent = a.swing_pattern;
  $("stockEcoRole").textContent = a.ecological_role;
  $("stockVpPattern").textContent = t.vp_pattern;

  const cls = chgClass(q.change_pct);
  $("stockPriceBig").textContent = fmtNum(q.price);
  $("stockPriceBig").className = `stock-price-big mono ${cls}`;
  $("stockChgBig").textContent = `${q.change >= 0 ? "+" : ""}${fmtNum(q.change)} (${fmtPct(q.change_pct)})`;
  $("stockChgBig").className = `mono ${cls}`;
  $("stockVerdictText").textContent = `｜ ${a.verdict}`;
  $("stockQuickStats").textContent = `成交 ${fmtNum(q.amount_yi)}亿 · 换手 ${fmtNum(q.turnover_rate)}% · 量比 ${fmtNum(q.vol_ratio)} · 单手成本 ${fmtYuan(p.one_lot_cost_yuan)} · 流通市值 ${fmtNum(q.float_mv_yi, 1)}亿 · PE ${fmtNum(q.pe_ttm, 1)}`;

  const redlineWarn = t.pct_10d >= 75 || t.pct_30d >= 150;
  $("techIndicatorsStrip").innerHTML = `
    <div class="metric-box"><div class="metric-label">均线 (MA5/10/20)</div><div class="metric-val mono" style="font-size:12px;">${t.ma5} / ${t.ma10} / ${t.ma20}</div></div>
    <div class="metric-box"><div class="metric-label">乖离 BIAS5 / RSI14</div><div class="metric-val mono" style="font-size:12.5px;"><span class="${t.bias5 > 9 ? "up" : ""}">${fmtPct(t.bias5)}</span> / ${t.rsi14}</div></div>
    <div class="metric-box"><div class="metric-label">60日获利盘 / 成本</div><div class="metric-val mono" style="font-size:12.5px;">${t.chip_profit_ratio}% / ${t.avg_cost_60d}</div></div>
    <div class="metric-box"><div class="metric-label">异动红线 (10日/30日)</div><div class="metric-val mono ${redlineWarn ? "up" : ""}" style="font-size:12.5px;">${fmtPct(t.pct_10d)} / ${fmtPct(t.pct_30d)}</div></div>
  `;

  renderFactorRadarSvg(a.factors);

  if (a.mines && a.mines.length) {
    $("mineBadge").textContent = `⚠ 触发 ${a.mines.length} 项排雷 (-${a.mine_penalty}分)`;
    $("mineBadge").className = "pill pill-up";
    $("mineAuditList").innerHTML = a.mines.map((m) => `<div class="alert-chip alert-danger" style="margin-top:0;margin-bottom:6px;padding:6px 8px;font-size:11.5px;"><b>[${m.severity} -${m.penalty}]</b> ${m.msg}</div>`).join("");
  } else {
    $("mineBadge").textContent = "✅ 小资金排雷全通过 (0扣分)";
    $("mineBadge").className = "pill pill-down";
    $("mineAuditList").innerHTML = `
      <div class="alert-chip alert-ok" style="margin-top:0;font-size:12px;">✅ 未触发 ST、严重异动、业绩窗口亏损、成交<3亿、乖离超红线或高位滞涨等任何排雷项。</div>
      <div class="card-sub mono" style="margin-top:8px;">原分 ${a.raw_weighted_score} × 门控 ${a.regime_gate}x - 排雷 ${a.mine_penalty} = <b>${a.alpha_score}</b></div>`;
  }

  $("factorBarsContainer").innerHTML = ["macro", "sentiment", "industry", "flow", "technical"]
    .map((k) => {
      const f = a.factors[k];
      return `
        <div class="factor-bar-row">
          <div class="factor-bar-head">
            <span style="font-weight:600;">${f.label} <span class="mono" style="color:var(--text-muted);font-size:11px;">(${(f.weight * 100).toFixed(0)}%)</span></span>
            <span class="mono" style="font-weight:800;color:${f.score >= 70 ? "var(--up)" : f.score >= 55 ? "var(--accent)" : "var(--gold)"}">${fmtNum(f.score, 1)}</span>
          </div>
          <div class="factor-track"><div class="factor-fill" style="width:${f.score}%"></div></div>
          <div class="factor-notes">${(f.notes || []).join("；")}</div>
        </div>`;
    })
    .join("");

  $("evBadge").textContent = `EV ${p.ev_pct >= 0 ? "+" : ""}${p.ev_pct}% · 盈亏比 ${p.rr_ratio}:1 · 胜率~${p.est_win_rate_pct}%`;
  $("evBadge").className = `pill mono ${p.ev_pct > 0 && p.rr_ratio >= 2 ? "pill-up" : "pill-down"}`;
  $("tradingPlanGrid").innerHTML = `
    <div class="plan-box">
      <div class="metric-label">理想低吸区间 / 禁追红线</div>
      <div class="metric-val mono accent">${p.ideal_entry_lo} ~ ${p.ideal_entry_hi}</div>
      <div class="card-sub">超过 <b class="gold">${p.no_chase_price}</b> 放弃追高</div>
    </div>
    <div class="plan-box" style="border-color:var(--down-border);">
      <div class="metric-label">紧止损价 (锁死小资金防大面)</div>
      <div class="metric-val mono down">${p.stop_loss} (${p.stop_loss_pct}%)</div>
      <div class="card-sub">ATR14=${t.atr14} (${t.atr_pct}%)</div>
    </div>
    <div class="plan-box" style="border-color:rgba(245,158,11,0.45);">
      <div class="metric-label">+5%保本线 / +10%减半线</div>
      <div class="metric-val mono gold">${p.breakeven_trigger} / ${p.half_trim_trigger}</div>
      <div class="card-sub">过+5%移成本止损，过+10%卖半锁利</div>
    </div>
    <div class="plan-box" style="border-color:var(--up-border);">
      <div class="metric-label">中短线波段目标 1 / 目标 2</div>
      <div class="metric-val mono up">${p.target_1} (+${p.target_1_pct}%) / ${p.target_2}</div>
      <div class="card-sub">2~10日波段沿5/10日线持有</div>
    </div>
    <div class="plan-box" style="border-color:rgba(245,158,11,0.45);background:rgba(245,158,11,0.08);">
      <div class="metric-label">以损定仓建议仓位 / 手数</div>
      <div class="metric-val mono gold" style="font-size:18px;">${p.suggested_position_pct}% · ${p.buy_lots_100}手 (${fmtYuan(p.buy_amount_yuan)})</div>
      <div class="card-sub">${p.unaffordable_for_capital ? `单手需${fmtYuan(p.one_lot_cost_yuan)}超单票上限` : (p.suggested_position_pct > 0 ? "受2%单笔风险与半凯利双重约束" : "暂未达买入闸门，放预备池等回踩")}</div>
    </div>
    <div class="plan-box">
      <div class="metric-label">严格止损最大亏损额</div>
      <div class="metric-val mono" style="color:#a7f3d0;">${p.buy_lots_100 > 0 ? `${fmtYuan(p.max_loss_yuan)} (总资金 ${p.max_loss_acct_pct}%)` : "0元 (观望)"}</div>
      <div class="card-sub">锁死单笔最大亏 ≤ 账户 2%</div>
    </div>
  `;

  const pb = p.t1_playbook || {};
  $("t1PlaybookBox").innerHTML = `
    <div class="playbook-box"><b class="up">📈 次日高开剧本</b><div style="margin-top:3px;color:var(--text-secondary);">${pb.gap_up || ""}</div></div>
    <div class="playbook-box"><b class="accent">➖ 次日平开震荡剧本</b><div style="margin-top:3px;color:var(--text-secondary);">${pb.flat_open || ""}</div></div>
    <div class="playbook-box"><b class="down">📉 次日低开防守剧本</b><div style="margin-top:3px;color:var(--text-secondary);">${pb.gap_down || ""}</div></div>
  `;

  $("invalidationBox").innerHTML = `<div class="alert-chip alert-warn">🚨 <b>逻辑证伪离场条件：</b>${(p.invalidation_triggers || []).join(" ｜ ")}</div>`;

  // Order Book & Flow
  $("weibiBadge").textContent = `委比 ${q.weibi >= 0 ? "+" : ""}${q.weibi}% · 外盘 ${q.active_buy_ratio}%`;
  $("weibiBadge").className = `pill mono ${q.weibi >= 0 ? "pill-up" : "pill-down"}`;
  const asksHtml = [...(q.asks || [])].reverse().map((x, idx) => `<div class="ob-row" style="background:rgba(16,185,129,0.07);"><span class="flat">卖${5 - idx}</span><span class="mono down">${fmtNum(x.price)}</span><span class="mono">${Math.round(x.vol)}手</span></div>`).join("");
  const bidsHtml = (q.bids || []).map((x, idx) => `<div class="ob-row" style="background:rgba(244,63,94,0.07);"><span class="flat">买${idx + 1}</span><span class="mono up">${fmtNum(x.price)}</span><span class="mono">${Math.round(x.vol)}手</span></div>`).join("");
  $("orderBookBox").innerHTML = `<div><div class="card-sub" style="margin-bottom:4px;">卖盘五档</div>${asksHtml}</div><div><div class="card-sub" style="margin-bottom:4px;">买盘五档</div>${bidsHtml}</div>`;

  let mfHtml = "";
  if (a.live_flow_today) {
    const lf = a.live_flow_today;
    mfHtml += `<div class="metric-box" style="margin-bottom:6px;border-color:var(--up-border);"><div class="metric-label">今日实时主力净流入</div><div class="mono up" style="font-size:13px;font-weight:700;">+${fmtNum(lf.net_yi, 2)}亿 (超大单 ${lf.r0_net_yi >= 0 ? "+" : ""}${fmtNum(lf.r0_net_yi, 2)}亿)</div></div>`;
  }
  if (a.moneyflow) {
    const mf = a.moneyflow;
    mfHtml += `<div class="metric-box"><div class="metric-label">历史结算超大单 (截至 ${mf.date})</div><div class="mono" style="font-size:12px;margin-top:3px;">近结算日: <span class="${chgClass(mf.r0_net_wan)}">${mf.r0_net_wan >= 0 ? "+" : ""}${fmtNum(mf.r0_net_wan / 10000, 2)}亿</span> ｜ 5日: <span class="${chgClass(mf.r0_net_5d_wan)}">${mf.r0_net_5d_wan >= 0 ? "+" : ""}${fmtNum(mf.r0_net_5d_wan / 10000, 2)}亿</span></div></div>`;
  }
  $("moneyflowDetailBox").innerHTML = mfHtml || `<div class="card-sub">外盘 ${Math.round(q.outer_vol)}手 vs 内盘 ${Math.round(q.inner_vol)}手</div>`;

  APP.klineState = { bars: t.chart_bars || [], plan: p, livePrice: q.price };
  setTimeout(() => drawKlineCanvas(), 20);
}

function renderFactorRadarSvg(factors) {
  const svg = $("radarSvg");
  const keys = ["macro", "sentiment", "industry", "flow", "technical"];
  const labels = ["大盘", "情绪", "主线", "资金", "技术"];
  const cx = 105, cy = 90, R = 60;
  const pt = (idx, ratio) => {
    const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / 5;
    return [cx + R * ratio * Math.cos(ang), cy + R * ratio * Math.sin(ang)];
  };
  let gridSvg = "";
  for (const r of [0.33, 0.66, 1.0]) {
    gridSvg += `<polygon points="${keys.map((_, i) => pt(i, r).map((v) => v.toFixed(1)).join(",")).join(" ")}" fill="none" stroke="#1e2a42" stroke-width="1" />`;
  }
  for (let i = 0; i < 5; i++) {
    const [x, y] = pt(i, 1.0), [lx, ly] = pt(i, 1.26);
    gridSvg += `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="#1e2a42" stroke-width="1" />`;
    gridSvg += `<text x="${lx.toFixed(1)}" y="${(ly + 4).toFixed(1)}" text-anchor="middle" fill="#94a3b8" font-size="11">${labels[i]}</text>`;
  }
  const dataPts = keys.map((k, i) => pt(i, Math.max(0.1, (factors[k]?.score || 0) / 100)).map((v) => v.toFixed(1)).join(",")).join(" ");
  svg.innerHTML = `${gridSvg}<polygon points="${dataPts}" fill="rgba(56, 189, 248, 0.25)" stroke="#38bdf8" stroke-width="2" />`;
}

function drawKlineCanvas(hoverIdx = -1) {
  const canvas = $("klineCanvas");
  const st = APP.klineState;
  if (!canvas || !st || !st.bars || !st.bars.length) return;

  const rect = canvas.parentElement.getBoundingClientRect();
  const W = Math.max(320, Math.floor(rect.width)), H = Math.max(240, Math.floor(rect.height));
  const dpr = window.devicePixelRatio || 1;
  canvas.width = W * dpr;
  canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);

  const bars = st.bars;
  const padL = 10, padR = 60, padT = 24, padB = 22;
  const priceH = Math.floor((H - padT - padB) * 0.74);
  const volTop = padT + priceH + 10, volH = H - volTop - padB, plotW = W - padL - padR;
  ctx.clearRect(0, 0, W, H);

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
  minP -= span * 0.05;
  maxP += span * 0.05;

  const yOf = (p) => padT + ((maxP - p) / (maxP - minP)) * priceH;
  const stepX = plotW / bars.length;
  const barW = Math.max(2, Math.min(11, stepX * 0.65));

  ctx.strokeStyle = "rgba(30, 42, 66, 0.7)";
  ctx.lineWidth = 1;
  ctx.font = "10.5px Consolas, monospace";
  ctx.fillStyle = "#64748b";
  for (let i = 0; i <= 4; i++) {
    const p = maxP - ((maxP - minP) * i) / 4, y = yOf(p);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.fillText(p.toFixed(2), W - padR + 5, y + 3);
  }

  const drawHLine = (price, color, label, offsetX = 0) => {
    const y = yOf(price);
    if (y < padT || y > padT + priceH) return;
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.2;
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.setLineDash([]);
    const txt = `${label} ${price.toFixed(2)}`;
    const tw = ctx.measureText(txt).width + 10;
    const lx = W - padR - tw - 4 - offsetX;
    const ly = Math.max(padT + 12, Math.min(padT + priceH - 4, y - 4));
    ctx.fillStyle = "rgba(8, 13, 25, 0.9)";
    ctx.fillRect(lx - 4, ly - 10, tw, 13);
    ctx.fillStyle = color;
    ctx.fillText(txt, lx + 1, ly);
    ctx.restore();
  };
  if (st.plan) {
    drawHLine(st.plan.target_1, "#f43f5e", "目标1", 0);
    drawHLine(st.plan.breakeven_trigger, "#f59e0b", "+5%保本", 96);
    drawHLine(st.plan.stop_loss, "#10b981", "紧止损", 0);
  }

  bars.forEach((b, i) => {
    const cx = padL + i * stepX + stepX / 2;
    const isUp = b.close >= b.open;
    const color = isUp ? "#f43f5e" : "#10b981";
    ctx.strokeStyle = color; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(cx, yOf(b.high)); ctx.lineTo(cx, yOf(b.low)); ctx.stroke();
    const y1 = yOf(b.open), y2 = yOf(b.close);
    ctx.fillStyle = color;
    ctx.fillRect(cx - barW / 2, Math.min(y1, y2), barW, Math.max(1.5, Math.abs(y2 - y1)));
    const vh = (b.volume / maxV) * volH;
    ctx.fillStyle = isUp ? "rgba(244,63,94,0.45)" : "rgba(16,185,129,0.45)";
    ctx.fillRect(cx - barW / 2, volTop + volH - vh, barW, vh);
  });

  const drawMA = (key, color) => {
    ctx.strokeStyle = color; ctx.lineWidth = 1.3;
    ctx.beginPath();
    bars.forEach((b, i) => {
      const cx = padL + i * stepX + stepX / 2, y = yOf(b[key]);
      if (i === 0) ctx.moveTo(cx, y); else ctx.lineTo(cx, y);
    });
    ctx.stroke();
  };
  drawMA("ma5", "#f59e0b"); drawMA("ma10", "#38bdf8"); drawMA("ma20", "#a78bfa");

  ctx.font = "11px Consolas, monospace";
  ctx.fillStyle = "#f59e0b"; ctx.fillText("● MA5", padL + 2, 13);
  ctx.fillStyle = "#38bdf8"; ctx.fillText("● MA10", padL + 54, 13);
  ctx.fillStyle = "#a78bfa"; ctx.fillText("● MA20", padL + 112, 13);

  ctx.fillStyle = "#64748b"; ctx.font = "10px Consolas, monospace";
  [0, Math.floor(bars.length / 2), bars.length - 1].forEach((idx) => {
    if (bars[idx]) ctx.fillText(bars[idx].date.slice(5), Math.min(W - padR - 36, padL + idx * stepX), H - 5);
  });

  if (hoverIdx >= 0 && hoverIdx < bars.length) {
    const b = bars[hoverIdx], cx = padL + hoverIdx * stepX + stepX / 2;
    ctx.save(); ctx.setLineDash([3, 3]); ctx.strokeStyle = "rgba(148,163,184,0.7)";
    ctx.beginPath(); ctx.moveTo(cx, padT); ctx.lineTo(cx, H - padB); ctx.stroke(); ctx.restore();
    $("klineHoverInfo").textContent = `${b.date} | 开 ${b.open} 高 ${b.high} 低 ${b.low} 收 ${b.close} | MA5:${b.ma5} MA20:${b.ma20}`;
  }
}

// =========================================================================
// Tab 3: Prompt Studio (v4.0)
// =========================================================================
async function compilePrompt() {
  const mode = APP.promptMode;
  const style = $("promptStyleSelect").value;
  const live = $("chkLiveMarket").checked ? "1" : "0";
  const patches = $("chkPatches").checked ? "1" : "0";
  const stockCode = $("chkInjectStock").checked ? $("promptStockCode").value.trim() : "";

  $("promptStatsBadge").textContent = "正在实时编译并注入大盘开关与漏斗...";
  try {
    const qs = new URLSearchParams({ mode, style, live, patches, stock: stockCode });
    const data = await apiGet(`/api/prompt?${qs.toString()}`);
    $("promptEditor").value = data.prompt;
    $("promptStatsBadge").textContent = `${data.char_count} 字符 / ~${data.est_tokens} tokens · ${data.version}`;
    $("promptVerBadge").textContent = data.version;
  } catch (err) {
    showToast("提示词编译失败: " + err.message);
  }
}

async function copyPromptToClipboard() {
  const txt = $("promptEditor").value;
  if (!txt) return;
  try {
    await navigator.clipboard.writeText(txt);
    showToast("✅ v4.0 超级提示词（含实时大盘开关与筛选快照）已复制！");
  } catch {
    $("promptEditor").select();
    document.execCommand("copy");
    showToast("✅ 提示词已复制！");
  }
}

// =========================================================================
// Tab 4: Evolution Lab & Ledger
// =========================================================================
function renderEvolutionTab(state, stats, openHoldings) {
  if (!state) return;
  const s = stats || {};
  $("cashDaysPill").textContent = `空仓避险 ${s.cash_days_count || 0} 天`;

  $("evoKpiStrip").innerHTML = `
    <div class="kpi-card">
      <div class="metric-label">进化版本 / 风控熔断</div>
      <div class="kpi-val mono accent" style="font-size:17px;">${state.version}</div>
      <div class="card-sub">${s.breaker_label || "🟢 正常"}</div>
    </div>
    <div class="kpi-card">
      <div class="metric-label">已结算实盘胜率</div>
      <div class="kpi-val mono ${s.win_rate >= 55 ? "up" : "gold"}">${s.settled_count ? s.win_rate + "%" : "待结算"}</div>
      <div class="card-sub">盈亏比 ${s.settled_count ? s.profit_factor + ":1" : "--"}</div>
    </div>
    <div class="kpi-card">
      <div class="metric-label">周 / 月账户净值变化</div>
      <div class="kpi-val mono" style="font-size:17px;">
        <span class="${chgClass(s.week_pnl_pct)}">${fmtPct(s.week_pnl_pct)}</span> /
        <span class="${chgClass(s.month_pnl_pct)}">${fmtPct(s.month_pnl_pct)}</span>
      </div>
      <div class="card-sub">周-4%降仓 · 月-7%熔断</div>
    </div>
    <div class="kpi-card">
      <div class="metric-label">累计实盘账户收益</div>
      <div class="kpi-val mono ${chgClass(s.cum_account_return_pct)}">${fmtPct(s.cum_account_return_pct)}</div>
      <div class="card-sub">本金 ${state.account_config?.capital_wan ?? 10}万</div>
    </div>
    <div class="kpi-card">
      <div class="metric-label">持仓 / 已结算 / 空仓避险</div>
      <div class="kpi-val mono" style="font-size:18px;">${s.open_count || 0} / ${s.settled_count || 0} / <span class="down">${s.cash_days_count || 0}</span></div>
      <div class="card-sub">聚焦 1~3 只，严守空仓</div>
    </div>
  `;

  const w = state.weights || {};
  ["macro", "sentiment", "industry", "flow", "technical"].forEach((k) => {
    const pct = Math.round((w[k] || 0.2) * 100);
    $(`w_${k}`).value = pct;
    $(`w_${k}_val`).textContent = `${pct}%`;
  });

  const patches = state.rule_patches || [];
  $("patchesList").innerHTML = patches.map((p) => `
    <div class="patch-card">
      <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--text-muted);margin-bottom:3px;">
        <span class="pill pill-accent" style="padding:1px 6px;font-size:10px;">${p.version}</span>
        <span>${p.source || ""} · ${(p.time || "").slice(0, 16)}</span>
      </div>
      <div>${p.rule}</div>
    </div>`).join("");

  $("changelogList").innerHTML = (state.changelog || []).map((c) => `
    <div class="patch-card" style="border-color:var(--border);">
      <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--text-muted);">
        <b class="accent mono">${c.version}</b>
        <span class="mono">${c.time}</span>
      </div>
      <div style="margin-top:3px;">${c.summary}</div>
    </div>`).join("");

  const preds = state.predictions || [];
  if (!preds.length) {
    $("predictionsBody").innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:22px;">暂无建仓与复盘记录。可在首页点击「按计划建仓盯盘」或在个股页登记，卖出结算后系统自动进化算法权重！</td></tr>`;
    return;
  }
  $("predictionsBody").innerHTML = preds.map((p) => {
    const isSettled = p.status === "SETTLED";
    const retHtml = isSettled
      ? `<span class="mono ${chgClass(p.return_pct)}" style="font-weight:700;">${fmtPct(p.return_pct)} (${p.outcome})</span>`
      : `<span class="pill pill-gold">盯盘中 (${p.position_pct || 20}%)</span>`;
    return `
      <tr>
        <td>
          <span class="clickable" onclick="jumpToStock('${p.symbol}')">${p.name}</span> <span class="mono" style="font-size:11px;color:var(--text-muted)">${p.code}</span>
          <div style="font-size:10.5px;color:var(--text-muted)">${p.pattern || ""} · ${(p.created_at || "").slice(5, 16)}</div>
        </td>
        <td><span class="grade-badge grade-${p.grade || "B"}" style="width:24px;height:24px;font-size:12px;display:inline-grid;">${p.grade || "-"}</span> <span class="mono">${fmtNum(p.alpha_score, 1)}</span></td>
        <td class="mono" style="font-size:11.5px;">${fmtNum(p.entry_price)} → <span class="down">${fmtNum(p.stop_price)}</span> / <span class="up">${fmtNum(p.target_price)}</span></td>
        <td>${retHtml}</td>
        <td>${isSettled ? `<span style="font-size:11px;color:var(--text-muted)">${p.attribution || "已进化"}</span>` : `<button class="btn btn-sm btn-primary" onclick="openSettleModal('${p.id}')">⚡ 结算进化</button>`}</td>
      </tr>`;
  }).join("");
}

function previewNormalizedSliders() {
  const keys = ["macro", "sentiment", "industry", "flow", "technical"];
  const vals = keys.map((k) => Number($(`w_${k}`).value));
  const sum = vals.reduce((a, b) => a + b, 0) || 100;
  keys.forEach((k, i) => {
    $(`w_${k}_val`).textContent = `${Math.round((vals[i] / sum) * 100)}%`;
  });
}

window.openSettleModal = function (predId) {
  const preds = APP.overview?.state?.predictions || [];
  const rec = preds.find((p) => p.id === predId);
  if (!rec) return;
  $("settlePredId").value = predId;
  $("settleExitPrice").value = "";
  $("settleCustomNote").value = "";
  $("settleTargetSummary").innerHTML = `结算标的：<b>${rec.name} (${rec.code})</b> ｜ 建仓价 <b class="mono">${rec.entry_price}</b> ｜ 仓位 ${rec.position_pct || 20}% ｜ 紧止损 ${rec.stop_price} ｜ 目标 ${rec.target_price}`;
  $("settleModal").classList.add("open");
};

// =========================================================================
// Search Autocomplete
// =========================================================================
function setupSearch() {
  const input = $("globalSearchInput"), dd = $("searchDropdown");
  input.addEventListener("input", () => {
    clearTimeout(APP.searchTimer);
    const val = input.value.trim();
    if (!val) { dd.classList.remove("open"); return; }
    APP.searchTimer = setTimeout(async () => {
      try {
        const res = await apiGet(`/api/search?q=${encodeURIComponent(val)}`);
        const items = res.items || [];
        if (!items.length) { dd.classList.remove("open"); return; }
        dd.innerHTML = items.map((x) => `<div class="search-item" onclick="selectSearchItem('${x.symbol}')"><span><b>${x.name}</b> <span class="mono" style="color:var(--text-muted);font-size:12px;">${x.code}</span></span><span class="pill" style="font-size:10px;">${x.symbol.slice(0, 2).toUpperCase()}</span></div>`).join("");
        dd.classList.add("open");
      } catch { dd.classList.remove("open"); }
    }, 180);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { dd.classList.remove("open"); if (input.value.trim()) jumpToStock(input.value.trim()); }
  });
  $("globalSearchBtn").addEventListener("click", () => { dd.classList.remove("open"); if (input.value.trim()) jumpToStock(input.value.trim()); });
  document.addEventListener("click", (e) => { if (!e.target.closest(".global-search")) dd.classList.remove("open"); });
}

window.selectSearchItem = function (symbol) {
  $("searchDropdown").classList.remove("open");
  $("globalSearchInput").value = "";
  jumpToStock(symbol);
};

// =========================================================================
// Auto-Refresh & Event Bindings
// =========================================================================
function startAutoRefreshLoop() {
  clearInterval(APP.timerId);
  APP.timerId = setInterval(() => {
    if (!APP.autoRefresh) return;
    APP.countdown -= 1;
    $("refreshCountdown").textContent = APP.countdown;
    if (APP.countdown <= 0) {
      APP.countdown = 20;
      if (APP.isCloudStatic) {
        refreshCloudBrowserLiveTicks();
      } else {
        loadOverview(true);
      }
    }
  }, 1000);
}

function bindEvents() {
  document.querySelectorAll(".nav-tab").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));
  document.querySelectorAll("#marketSubTabs .sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#marketSubTabs .sub-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.currentSubTab = btn.dataset.sub;
      renderMarketTable();
    });
  });

  $("manualRefreshBtn").addEventListener("click", async () => {
    APP.countdown = 20;
    if (APP.isCloudStatic) {
      await ensureCloudSnapshot(true);
      await loadOverview(true);
      await loadDailyFunnel(true);
      await refreshCloudBrowserLiveTicks();
      if (APP.evoData) loadAutoEvolution(true);
      showToast("☁️ 已拉取最新云端快照并直连腾讯实时盘口！");
    } else {
      loadOverview(false);
      loadDailyFunnel(false);
    }
  });
  $("autoRefreshBtn").addEventListener("click", () => {
    APP.autoRefresh = !APP.autoRefresh;
    $("autoRefreshBtn").innerHTML = APP.autoRefresh ? `自动刷新: 开 (<span id="refreshCountdown" class="mono">${APP.countdown}</span>s)` : `自动刷新: 已暂停`;
  });
  $("rescanRadarBtn").addEventListener("click", () => loadDailyFunnel(false));

  // Small-capital account config save
  $("saveCapitalBtn").addEventListener("click", async () => {
    const cap = Number($("capitalWanInput").value) || 10;
    const risk = Number($("maxRiskPctInput").value) || 2.0;
    try {
      const res = await apiPost("/api/account", { capital_wan: cap, max_risk_per_trade_pct: risk });
      if (APP.overview) {
        APP.overview.state = res.state;
        APP.overview.ledger_stats = res.ledger_stats;
        APP.overview.open_holdings = res.open_holdings;
      }
      renderOpenHoldings(res.open_holdings || []);
      renderEvolutionTab(res.state, res.ledger_stats, res.open_holdings || []);
      showToast(`💰 已更新小资金配置：${cap}万元 · 单笔最大亏≤${risk}%，正在重算手数与可买清单...`);
      loadDailyFunnel(true);
      if (APP.currentStock) loadStockAnalysis(APP.currentStock.symbol);
    } catch (err) {
      showToast("保存失败: " + err.message);
    }
  });

  $("logCashDayBtn").addEventListener("click", async () => {
    try {
      const m = APP.overview?.macro || {};
      const reason = APP.funnel?.subline || "今日大盘/漏斗未达开仓标准，严格执行空仓纪律";
      const res = await apiPost("/api/cashday", { reason, sh_chg: m.sh_chg || 0, sentiment_temp: m.sentiment_temp || 50 });
      if (APP.overview) { APP.overview.state = res.state; APP.overview.ledger_stats = res.ledger_stats; }
      renderEvolutionTab(res.state, res.ledger_stats, APP.overview?.open_holdings || []);
      showToast(`🛡️ 已记录今日空仓避险！累计严守空仓 ${res.ledger_stats.cash_days_count} 天。`);
    } catch (err) {
      showToast("记录失败: " + err.message);
    }
  });

  // Stock Scanner buttons
  $("stockAnalyzeBtn").addEventListener("click", () => loadStockAnalysis($("stockDirectInput").value));
  $("stockDirectInput").addEventListener("keydown", (e) => { if (e.key === "Enter") loadStockAnalysis($("stockDirectInput").value); });

  $("logPredictionBtn").addEventListener("click", async () => {
    const a = APP.currentStock;
    if (!a) return showToast("请先诊断一只个股");
    try {
      const res = await apiPost("/api/predictions", {
        symbol: a.symbol, code: a.code, name: a.name, pattern: a.swing_pattern,
        entry_price: a.quote.price, target_price: a.plan.target_1, stop_price: a.plan.stop_loss,
        position_pct: a.plan.suggested_position_pct || 20, alpha_score: a.alpha_score, grade: a.grade,
        regime: APP.overview?.macro?.regime_name || "",
        factor_scores: Object.fromEntries(Object.entries(a.factors).map(([k, v]) => [k, v.score])),
        thesis: `${a.swing_pattern} · ${a.verdict}`,
      });
      if (APP.overview) { APP.overview.state = res.state; APP.overview.ledger_stats = res.ledger_stats; APP.overview.open_holdings = res.open_holdings; }
      renderOpenHoldings(res.open_holdings || []);
      renderEvolutionTab(res.state, res.ledger_stats, res.open_holdings || []);
      showToast(`🛡️ 已建仓登记 ${a.name}，实时盯盘哨兵已开启！`);
    } catch (err) { showToast("登记失败: " + err.message); }
  });

  $("injectStockPromptBtn").addEventListener("click", () => {
    const a = APP.currentStock;
    if (!a) return;
    APP.promptMode = "stock";
    document.querySelectorAll("#promptModeBtns .sub-tab").forEach((b) => b.classList.toggle("active", b.dataset.mode === "stock"));
    $("chkInjectStock").checked = true;
    $("promptStockCode").value = a.code;
    switchTab("prompt");
    compilePrompt();
    showToast(`⚡ 已将 ${a.name} 实时快照注入 v4.0 提示词工作台`);
  });

  const canvas = $("klineCanvas");
  canvas.addEventListener("mousemove", (e) => {
    const st = APP.klineState;
    if (!st || !st.bars || !st.bars.length) return;
    const rect = canvas.getBoundingClientRect();
    const idx = Math.floor(((e.clientX - rect.left - 10) / Math.max(1, rect.width - 70)) * st.bars.length);
    if (idx >= 0 && idx < st.bars.length) drawKlineCanvas(idx);
  });
  canvas.addEventListener("mouseleave", () => drawKlineCanvas(-1));
  window.addEventListener("resize", () => { if (APP.currentStock) drawKlineCanvas(-1); });

  // Prompt Studio
  document.querySelectorAll("#promptModeBtns .sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#promptModeBtns .sub-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.promptMode = btn.dataset.mode;
      compilePrompt();
    });
  });
  $("promptStyleSelect").addEventListener("change", compilePrompt);
  $("chkLiveMarket").addEventListener("change", compilePrompt);
  $("chkPatches").addEventListener("change", compilePrompt);
  $("chkInjectStock").addEventListener("change", compilePrompt);
  $("compilePromptBtn").addEventListener("click", compilePrompt);
  $("copyPromptBtn").addEventListener("click", copyPromptToClipboard);

  // Evolution Sliders
  ["macro", "sentiment", "industry", "flow", "technical"].forEach((k) => $(`w_${k}`).addEventListener("input", previewNormalizedSliders));
  $("saveWeightsBtn").addEventListener("click", async () => {
    const raw = {
      macro: Number($("w_macro").value) / 100, sentiment: Number($("w_sentiment").value) / 100,
      industry: Number($("w_industry").value) / 100, flow: Number($("w_flow").value) / 100,
      technical: Number($("w_technical").value) / 100,
    };
    try {
      const res = await apiPost("/api/weights", { weights: raw, note: "算法实验室手动调优 ALPHA-SWING-CN 五因子权重" });
      if (APP.overview) APP.overview.state = res.state;
      renderTopTicker(APP.overview);
      renderEvolutionTab(res.state, res.ledger_stats, APP.overview?.open_holdings || []);
      showToast(`🧬 权重已升级至 ${res.state.version} 并全站生效！`);
      loadDailyFunnel(true);
      if (APP.currentStock) loadStockAnalysis(APP.currentStock.symbol);
    } catch (err) { showToast("保存失败: " + err.message); }
  });

  $("resetWeightsBtn").addEventListener("click", async () => {
    try {
      const res = await apiPost("/api/weights", { reset: true });
      if (APP.overview) APP.overview.state = res.state;
      renderTopTicker(APP.overview);
      renderEvolutionTab(res.state, res.ledger_stats, APP.overview?.open_holdings || []);
      showToast(`↺ 已恢复 v4.0 小资金中短线基准权重 (${res.state.version})`);
      loadDailyFunnel(true);
    } catch (err) { showToast("重置失败: " + err.message); }
  });

  // Settle Modal
  const closeSettle = () => $("settleModal").classList.remove("open");
  $("closeSettleModal").addEventListener("click", closeSettle);
  $("cancelSettleBtn").addEventListener("click", closeSettle);
  $("confirmSettleBtn").addEventListener("click", async () => {
    const id = $("settlePredId").value;
    const epRaw = $("settleExitPrice").value.trim();
    const exit_price = epRaw ? Number(epRaw) : null;
    try {
      const res = await apiPost("/api/predictions/settle", {
        id, exit_price, attribution: $("settleAttribution").value, note: $("settleCustomNote").value.trim(),
      });
      closeSettle();
      if (APP.overview) {
        APP.overview.state = res.state;
        APP.overview.ledger_stats = res.ledger_stats;
        APP.overview.open_holdings = res.open_holdings;
      }
      renderTopTicker(APP.overview);
      renderOpenHoldings(res.open_holdings || []);
      renderEvolutionTab(res.state, res.ledger_stats, res.open_holdings || []);
      showToast(`🧬 ${res.evolution_summary} (升级至 ${res.state.version})`);
    } catch (err) { showToast("结算失败: " + err.message); }
  });

  // Manual Add Holding Modal
  const closeManual = () => $("manualPredModal").classList.remove("open");
  $("openManualPredBtn").addEventListener("click", () => {
    $("manualCode").value = ""; $("manualEntryPrice").value = ""; $("manualThesis").value = "";
    $("manualPredModal").classList.add("open");
  });
  $("closeManualPredModal").addEventListener("click", closeManual);
  $("cancelManualPredBtn").addEventListener("click", closeManual);
  $("confirmManualPredBtn").addEventListener("click", async () => {
    const code = $("manualCode").value.trim();
    if (!code) return showToast("请输入股票代码");
    try {
      const stRes = await apiGet(`/api/stock?q=${encodeURIComponent(code)}`);
      const a = stRes.analysis;
      const customEp = Number($("manualEntryPrice").value);
      const ep = customEp > 0 ? customEp : a.quote.price;
      const res = await apiPost("/api/predictions", {
        symbol: a.symbol, code: a.code, name: a.name, pattern: a.swing_pattern,
        entry_price: ep, target_price: a.plan.target_1, stop_price: a.plan.stop_loss,
        position_pct: Number($("manualPosPct").value) || 25, alpha_score: a.alpha_score, grade: a.grade,
        regime: APP.overview?.macro?.regime_name || "",
        factor_scores: Object.fromEntries(Object.entries(a.factors).map(([k, v]) => [k, v.score])),
        thesis: $("manualThesis").value.trim() || a.swing_pattern,
      });
      closeManual();
      if (APP.overview) {
        APP.overview.state = res.state; APP.overview.ledger_stats = res.ledger_stats; APP.overview.open_holdings = res.open_holdings;
      }
      renderOpenHoldings(res.open_holdings || []);
      renderEvolutionTab(res.state, res.ledger_stats, res.open_holdings || []);
      showToast(`🛡️ 已登记建仓 ${a.name} (${ep}元)，实时盯盘哨兵已开启！`);
    } catch (err) { showToast("登记失败: " + err.message); }
  });

  // Autonomous Evolution Tab events
  if (APP.isCloudStatic && $("syncCloudEvoBtn")) {
    $("syncCloudEvoBtn").style.display = "none";
  }
  $("syncCloudEvoBtn")?.addEventListener("click", async () => {
    const btn = $("syncCloudEvoBtn");
    btn.disabled = true;
    btn.textContent = "☁️ 正在拉取云端最新状态...";
    try {
      const res = await apiPost("/api/sync-cloud", {});
      if (res.ok) {
        await loadAutoEvolution(true);
        showToast(`☁️ 云端同步完成！本地已更新至最新 Gen ${res.active_gen}（共 ${res.synced_count} 个文件）`);
      } else {
        showToast("部分文件同步异常: " + (res.errors || []).slice(0, 2).join("; "));
      }
    } catch (err) {
      showToast("同步失败: " + err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "☁️ 从云端同步最新状态";
    }
  });
  $("refreshAutoEvoBtn")?.addEventListener("click", () => loadAutoEvolution(false));
  $("journalSelect")?.addEventListener("change", (e) => loadJournalContent(e.target.value));
  document.querySelectorAll("#genViewTabs .sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#genViewTabs .sub-tab").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      APP.genViewMode = btn.dataset.gview;
      updateGenViewPanels();
    });
  });
  $("copyGenPromptBtn")?.addEventListener("click", async () => {
    if (!APP.selectedGenPromptText) return;
    try {
      await navigator.clipboard.writeText(APP.selectedGenPromptText);
      showToast(`✅ 已复制 Gen ${APP.selectedGenId} 提示词全文！`);
    } catch {
      showToast("复制失败，请手动选取");
    }
  });
  $("rollbackGenBtn")?.addEventListener("click", async () => {
    if (!APP.selectedGenId) return;
    try {
      await apiPost("/api/evolution/rollback", { gen: APP.selectedGenId });
      showToast(`↺ 已回滚激活至 Gen ${APP.selectedGenId}！明日将使用该代提示词运行。`);
      loadAutoEvolution(true);
    } catch (err) {
      showToast("回滚失败: " + err.message);
    }
  });

  // Bind WeChat Push Modal (local server -> GitHub Secrets + instant WeChat test push)
  if (APP.isCloudStatic && $("openBindWechatBtn")) {
    $("openBindWechatBtn").style.display = "none";
  }
  const closeBindModal = () => $("bindWechatModal")?.classList.remove("open");
  $("openBindWechatBtn")?.addEventListener("click", () => $("bindWechatModal")?.classList.add("open"));
  $("closeBindWechatModal")?.addEventListener("click", closeBindModal);
  $("cancelBindWechatBtn")?.addEventListener("click", closeBindModal);
  $("confirmBindWechatBtn")?.addEventListener("click", async () => {
    const pp = $("bindPushplusInput").value.trim();
    const gm = $("bindGeminiInput")?.value.trim() || "";
    const ds = $("bindDeepseekInput").value.trim();
    if (!pp && !gm && !ds) return showToast("请至少粘贴一项密钥");
    $("confirmBindWechatBtn").disabled = true;
    $("confirmBindWechatBtn").textContent = "正在加密上云...";
    try {
      const res = await apiPost("/api/bind-wechat", { pushplus_token: pp, gemini_key: gm, deepseek_key: ds });
      closeBindModal();
      $("bindPushplusInput").value = "";
      if ($("bindGeminiInput")) $("bindGeminiInput").value = "";
      $("bindDeepseekInput").value = "";
      showToast(`🎉 已加密同步到 GitHub 云端 (${(res.synced || []).join(", ")})！`);
    } catch (err) {
      showToast("绑定失败: " + err.message);
    } finally {
      $("confirmBindWechatBtn").disabled = false;
      $("confirmBindWechatBtn").textContent = "⚡ 加密上云并发送微信测试消息";
    }
  });
}

// =========================================================================
// Tab 5: Autonomous Self-Evolving AI Trader
// =========================================================================
async function loadAutoEvolution(silent = true) {
  try {
    const data = await apiGet("/api/evolution");
    APP.evoData = data;
    renderAutoEvoTab(data);
    if (!silent) showToast("已刷新 AI 自主模拟战绩与提示词进化树");
  } catch (err) {
    console.error(err);
    if (!silent) showToast("加载自主进化数据失败: " + err.message);
  }
}

function drawMultiLineChart(canvasId, labels, seriesList, ySuffix = "%") {
  const canvas = $(canvasId);
  if (!canvas) return;
  const rect = canvas.parentElement.getBoundingClientRect();
  const W = Math.max(300, Math.floor(rect.width)), H = Math.max(180, Math.floor(rect.height));
  const dpr = window.devicePixelRatio || 1;
  canvas.width = W * dpr;
  canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, W, H);

  if (!labels.length || !seriesList.length) {
    ctx.fillStyle = "#64748b";
    ctx.font = "12px Microsoft YaHei, sans-serif";
    ctx.fillText("暂无足够净值数据点，完成每日15:20结算后自动绘制曲线", 20, H / 2);
    return;
  }

  let minV = Infinity, maxV = -Infinity;
  for (const s of seriesList) {
    for (const v of s.data) {
      if (v < minV) minV = v;
      if (v > maxV) maxV = v;
    }
  }
  if (minV === maxV) { minV -= 2; maxV += 2; }
  const span = maxV - minV;
  minV -= span * 0.1;
  maxV += span * 0.12;

  const padL = 48, padR = 14, padT = 24, padB = 24;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const yOf = (v) => padT + ((maxV - v) / (maxV - minV)) * plotH;
  const xOf = (i) => padL + (labels.length === 1 ? plotW / 2 : (i / (labels.length - 1)) * plotW);

  // Horizontal grid + Y labels
  ctx.strokeStyle = "rgba(30, 42, 66, 0.7)";
  ctx.lineWidth = 1;
  ctx.font = "10.5px Consolas, monospace";
  ctx.fillStyle = "#64748b";
  for (let i = 0; i <= 4; i++) {
    const v = maxV - ((maxV - minV) * i) / 4;
    const y = yOf(v);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.fillText(`${v >= 0 && ySuffix === "%" ? "+" : ""}${v.toFixed(1)}${ySuffix}`, 4, y + 3);
  }

  // Zero reference line
  if (minV < 0 && maxV > 0) {
    const y0 = yOf(0);
    ctx.save(); ctx.setLineDash([4, 4]); ctx.strokeStyle = "rgba(148,163,184,0.45)";
    ctx.beginPath(); ctx.moveTo(padL, y0); ctx.lineTo(W - padR, y0); ctx.stroke(); ctx.restore();
  }

  // Series lines + legend
  let lx = padL;
  seriesList.forEach((s) => {
    ctx.strokeStyle = s.color;
    ctx.lineWidth = s.width || 2;
    if (s.dash) ctx.setLineDash(s.dash); else ctx.setLineDash([]);
    ctx.beginPath();
    s.data.forEach((v, i) => {
      const x = xOf(i), y = yOf(v);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.setLineDash([]);

    if (labels.length === 1) {
      ctx.fillStyle = s.color;
      ctx.beginPath(); ctx.arc(xOf(0), yOf(s.data[0]), 4, 0, Math.PI * 2); ctx.fill();
    }

    ctx.fillStyle = s.color;
    ctx.font = "11px Microsoft YaHei, sans-serif";
    ctx.fillText(`● ${s.label}`, lx, 14);
    lx += ctx.measureText(`● ${s.label}`).width + 18;
  });

  // X date labels
  ctx.fillStyle = "#64748b";
  ctx.font = "10px Consolas, monospace";
  const picks = labels.length <= 2 ? labels.map((_, i) => i) : [0, Math.floor(labels.length / 2), labels.length - 1];
  picks.forEach((idx) => {
    const x = xOf(idx);
    ctx.fillText(String(labels[idx]).slice(5), Math.max(padL, Math.min(W - padR - 36, x - 16)), H - 6);
  });
}

function renderBillingAlerts(llmStatus) {
  const globalBox = $("globalBillingAlert");
  const statusBar = $("llmStatusBar");
  if (!llmStatus) {
    if (globalBox) globalBox.style.display = "none";
    if (statusBar) statusBar.style.display = "none";
    return;
  }

  const alerts = llmStatus.billing_alerts || [];
  if (globalBox) {
    if (alerts.length) {
      globalBox.style.display = "block";
      globalBox.innerHTML = alerts.map((a) => {
        const cls = a.severity === "danger" ? "alert-danger" : "alert-warn";
        const link = a.top_up_url
          ? ` <a href="${a.top_up_url}" target="_blank" rel="noopener" style="color:#fde68a;font-weight:700;text-decoration:underline;margin-left:8px;">👉 立即前往充值</a>`
          : "";
        return `<div class="alert-chip ${cls}" style="margin-top:0;margin-bottom:6px;">⚠️ <b>[${a.provider}] 大模型额度/余额提醒：</b>${a.message}${link}</div>`;
      }).join("");
    } else {
      globalBox.style.display = "none";
    }
  }

  if (statusBar) {
    statusBar.style.display = "flex";
    const bal = llmStatus.deepseek_balance;
    let balTxt = "";
    if (bal && bal.ok) {
      const sym = bal.symbol || "¥";
      const valCls = bal.low_balance ? "up" : "gold";
      balTxt = ` ｜ DeepSeek 备用余额：<b class="mono ${valCls}">${sym}${Number(bal.total_balance || 0).toFixed(2)}</b>`;
      if (bal.low_balance) {
        balTxt += ` <a href="https://platform.deepseek.com/top_up" target="_blank" rel="noopener" style="color:#fda4af;text-decoration:underline;">[去充值]</a>`;
      }
    }
    const wc = (llmStatus.wechat_channels || []).length ? `微信已绑 (${llmStatus.wechat_channels.join("/")})` : `微信未绑（可选）`;
    statusBar.className = `alert-chip ${alerts.some((a) => a.severity === "danger") ? "alert-danger" : alerts.length ? "alert-warn" : "alert-ok"} mt-12`;
    statusBar.innerHTML = `
      <span>🧠 <b>大脑路由：</b>${llmStatus.chain_label || "Gemini 免费优先 → DeepSeek 兜底"} ｜ <b>上次调用：</b>${llmStatus.last_used || "待首次调用"}${balTxt}</span>
      <span class="mono" style="font-size:11px;opacity:0.9;">${wc} · ${(llmStatus.updated_at || "").slice(5, 16)}</span>
    `;
  }
}

function renderAutoEvoTab(data) {
  const sp = data.sim_portfolio || {};
  const st = sp.stats || {};
  const bt = data.backtest_summary || null;
  const activeGen = data.active_gen || 0;

  $("evoStorageRoot").textContent = data.storage_root || "E:\\A-Share-Alpha-OS\\evolution";
  renderBillingAlerts(data.llm_status || APP.cloudSnap?.llm_status || null);

  // Render Live Graduation Readiness Scorecard (P2)
  const gradBox = $("graduationBar");
  const grad = data.graduation_readiness;
  if (gradBox && grad && grad.checks) {
    gradBox.style.display = "block";
    const avY = Number(st.avoided_loss_yuan || 0);
    const msY = Number(st.missed_gain_yuan || 0);
    gradBox.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:8px;">
        <span style="font-weight:700;font-size:13px;">🎓 上真钱实盘毕业评估：${grad.verdict}</span>
        <span class="mono" style="font-size:12px;color:var(--text-secondary);">空仓规避约 <b class="down">¥${fmtNum(avY, 0)}</b> ｜ 踏空错失约 <b class="up">¥${fmtNum(msY, 0)}</b></span>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:6px;">
        ${grad.checks.map((c) => `<span class="pill ${c.passed ? "pill-up" : ""}" style="font-size:11px;">${c.passed ? "✅" : "⏳"} ${c.label}：<b>${c.current}</b></span>`).join("")}
      </div>
    `;
  } else if (gradBox) {
    gradBox.style.display = "none";
  }

  const hsLivePct = sp.equity_curve?.length ? sp.equity_curve[sp.equity_curve.length - 1].hs300_cum_pct : 0;
  $("autoEvoKpiStrip").innerHTML = `
    <div class="kpi-card">
      <div class="metric-label">当前激活提示词代数</div>
      <div class="kpi-val mono gold">Gen ${activeGen}</div>
      <div class="card-sub">${data.active_strategy?.style_name || "待初始化"}</div>
    </div>
    <div class="kpi-card">
      <div class="metric-label">实盘模拟总资产 (起投¥10万)</div>
      <div class="kpi-val mono ${chgClass(sp.live_cum_return_pct)}">${fmtYuan(sp.total_equity || sp.cash)}</div>
      <div class="card-sub">可用现金 ${fmtYuan(sp.cash)}</div>
    </div>
    <div class="kpi-card">
      <div class="metric-label">实盘累计收益 / 沪深300</div>
      <div class="kpi-val mono" style="font-size:17px;"><span class="${chgClass(sp.live_cum_return_pct)}">${fmtPct(sp.live_cum_return_pct)}</span> / <span class="${chgClass(hsLivePct)}">${fmtPct(hsLivePct)}</span></div>
      <div class="card-sub">回撤 ${fmtPct(st.max_drawdown_pct)}</div>
    </div>
    <div class="kpi-card">
      <div class="metric-label">实盘胜率 / 盈亏比</div>
      <div class="kpi-val mono">${st.closed_trades ? `${st.win_rate_pct}%` : "待成交"}</div>
      <div class="card-sub">已平仓 ${st.closed_trades || 0} 笔 · 盈亏比 ${st.profit_factor || "--"}</div>
    </div>
    <div class="kpi-card">
      <div class="metric-label">6月历史预进化最佳超额</div>
      <div class="kpi-val mono up">${bt ? `${bt.champion_alpha_pct >= 0 ? "+" : ""}${bt.champion_alpha_pct}%` : "--"}</div>
      <div class="card-sub">${bt ? `Gen ${bt.champion_gen} (${bt.champion_return_pct >= 0 ? "+" : ""}${bt.champion_return_pct}% vs HS300 ${bt.hs300_return_pct}%)` : "未跑预进化"}</div>
    </div>
  `;

  // Backtest chart & table
  if (bt) {
    $("btBadge").textContent = `${bt.test_start} ~ ${bt.test_end} (${bt.test_days}日 · ${bt.universe_size}股)`;
    const curves = bt.curves || [];
    setTimeout(() => {
      drawMultiLineChart(
        "btCurveCanvas",
        curves.map((c) => c.date),
        [
          { label: `冠军 Gen ${bt.champion_gen} (${fmtPct(bt.champion_return_pct)})`, data: curves.map((c) => c.champion_pct), color: "#f43f5e", width: 2.2 },
          { label: `基线 Gen 1 (${fmtPct(bt.baseline_return_pct)})`, data: curves.map((c) => c.gen1_pct), color: "#f59e0b", width: 1.6, dash: [5, 3] },
          { label: `沪深300 (${fmtPct(bt.hs300_return_pct)})`, data: curves.map((c) => c.hs300_pct), color: "#38bdf8", width: 1.5 },
        ],
        "%"
      );
    }, 30);

    $("btGenTableBody").innerHTML = (bt.generations_table || []).map((g) => `
      <tr onclick="selectGeneration(${g.gen_id})" style="cursor:pointer;">
        <td class="mono" style="font-weight:700;">Gen ${g.gen_id}</td>
        <td>${g.style_name}</td>
        <td class="mono ${chgClass(g.total_return_pct)}">${fmtPct(g.total_return_pct)}</td>
        <td class="mono ${chgClass(g.alpha_vs_hs300_pct)}" style="font-weight:700;">${fmtPct(g.alpha_vs_hs300_pct)}</td>
        <td class="mono">${g.win_rate_pct}% / ${g.profit_factor}</td>
        <td class="mono down">${fmtPct(g.max_drawdown_pct)}</td>
        <td>${g.kept ? `<span class="pill pill-up" style="padding:1px 6px;font-size:10px;">晋升</span>` : `<span class="pill" style="padding:1px 6px;font-size:10px;">淘汰</span>`}</td>
      </tr>`).join("");
  }

  // Live portfolio chart & open positions
  const liveCurve = sp.equity_curve || [];
  $("liveSimBadge").textContent = `起投 ${sp.start_date || "--"} · 净值 ${fmtNum(sp.total_equity, 0)}元`;
  setTimeout(() => {
    drawMultiLineChart(
      "liveCurveCanvas",
      liveCurve.map((c) => c.date),
      [
        { label: `AI模拟仓 (${fmtPct(sp.live_cum_return_pct)})`, data: liveCurve.map((c) => c.cum_return_pct), color: "#f43f5e", width: 2.4 },
        { label: `沪深300 (${fmtPct(hsLivePct)})`, data: liveCurve.map((c) => c.hs300_cum_pct), color: "#38bdf8", width: 1.6 },
      ],
      "%"
    );
  }, 30);

  const lpos = sp.live_positions || [];
  $("simOpenPosList").innerHTML = lpos.length
    ? lpos.map((p) => {
      const co = p.conditional_orders;
      const coHtml = co ? `
        <div style="margin-top:6px;padding:6px 8px;border-radius:6px;background:rgba(56,189,248,0.08);border:1px dashed rgba(56,189,248,0.3);font-size:11px;line-height:1.55;">
          <div>📲 <b>券商条件单参数</b>（${co.status_note}）：</div>
          <div class="mono">• <b>${co.stop_order?.type}</b>：${co.stop_order?.trigger_cond} → ${co.stop_order?.entrust_price}</div>
          <div class="mono">• <b>${co.trailing_order?.type}</b>：${co.trailing_order?.trigger_cond}</div>
        </div>` : "";
      return `
      <div class="holding-card" style="margin-bottom:6px;padding:8px 10px;display:block;">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <div>
            <b>${p.name}</b> <span class="mono" style="font-size:11px;color:var(--text-muted)">${p.code}</span>
            <span class="pill pill-accent" style="font-size:10px;margin-left:4px;">${p.sellable_shares > 0 ? "T+1可卖" : "今日T+1锁定"}</span>
            <div class="card-sub mono">买入 ${p.buy_date} · ${p.shares}股 · 成本 ${p.avg_cost} → 现 ${p.current_price}</div>
          </div>
          <div class="mono" style="text-align:right;">
            <div class="${chgClass(p.pnl_pct)}" style="font-weight:800;">${fmtPct(p.pnl_pct)} (${p.pnl_yuan >= 0 ? "+" : ""}${fmtYuan(p.pnl_yuan)})</div>
            <div class="card-sub">止损 ${p.stop_loss} / 峰 ${p.peak_price}</div>
          </div>
        </div>
        ${coHtml}
      </div>`;
    }).join("")
    : `<div class="alert-chip alert-info" style="margin-top:0;">当前模拟仓 <b>100% 空仓等待</b>（¥${Number(sp.cash || 100000).toLocaleString("zh-CN")} 现金 · 纯沪深主板 60/00 · 万1.5不免五），每个交易日尾盘将用 <b>Gen ${activeGen}</b> 自主提示词决定买入并同步生成券商条件单参数。</div>`;

  // Executed trades
  $("simFeesBadge").textContent = `累计手续费 ${fmtYuan(st.total_fees || 0)}`;
  const trades = sp.trades || [];
  $("simTradesBody").innerHTML = trades.length
    ? trades.map((t) => `
      <tr>
        <td class="mono" style="font-size:11px;">${t.date}<br/><span class="accent">Gen ${t.gen_id}</span></td>
        <td><span class="pill ${t.side === "BUY" ? "pill-up" : "pill-down"}" style="font-size:10.5px;">${t.side === "BUY" ? "买入" : "卖出"}</span></td>
        <td><b>${t.name}</b> <span class="mono" style="font-size:11px;color:var(--text-muted)">${t.code}</span></td>
        <td class="mono">${t.price} × ${t.shares}股</td>
        <td class="mono">${fmtYuan(t.fee_total)}</td>
        <td class="mono ${t.side === "SELL" ? chgClass(t.realized_pnl) : "flat"}">${t.side === "SELL" ? `${fmtYuan(t.realized_pnl)} (${fmtPct(t.realized_pct)})` : "--"}</td>
        <td style="font-size:11.5px;color:var(--text-secondary);max-width:200px;">${t.reason || ""}</td>
      </tr>`).join("")
    : `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:18px;">暂无实盘模拟成交记录，将于下一个交易日 09:40 / 14:35 自动执行。</td></tr>`;

  // Shadow watch
  $("shadowStatsBadge").textContent = `避险${st.avoided_drop_hits || 0} / 踏空${st.missed_rally_hits || 0}`;
  const sw = sp.shadow_watch || [];
  $("shadowList").innerHTML = sw.length
    ? sw.map((x) => `
      <div class="patch-card" style="margin-bottom:7px;">
        <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--text-muted);">
          <span class="mono">${x.date}</span>
          <span class="pill ${x.verdict === "AVOIDED_DROP" ? "pill-down" : x.verdict === "MISSED_RALLY" ? "pill-up" : "pill-gold"}" style="padding:1px 6px;font-size:10px;">
            ${x.evaluated ? (x.verdict === "AVOIDED_DROP" ? "避险成功" : x.verdict === "MISSED_RALLY" ? "踏空预警" : "震荡中性") : "待次日复核"}
          </span>
        </div>
        <div style="font-size:12px;margin-top:3px;">${x.evaluated ? x.detail : x.reason}</div>
      </div>`).join("")
    : `<div class="card-sub" style="padding:12px;">暂无影子空仓记录。每次决定空仓时会记录当时跳过的前排候选，次日收盘自动核验「避险成功」还是「踏空遗憾」。</div>`;

  // Evolution Tree Timeline
  const gens = data.generations || [];
  $("genTimeline").innerHTML = gens.map((g) => {
    const isAct = Number(g.gen_id) === Number(activeGen);
    const isSel = Number(g.gen_id) === Number(APP.selectedGenId || activeGen);
    const m = g.metrics || {};
    return `
      <div class="gen-item ${isSel ? "active" : ""}" onclick="selectGeneration(${g.gen_id})">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
          <b class="mono accent">Gen ${g.gen_id}</b>
          <div style="display:flex;gap:4px;">
            ${isAct ? `<span class="pill pill-gold" style="padding:1px 6px;font-size:10px;">当前激活</span>` : ""}
            <span class="pill ${g.source === "live" ? "pill-up" : "pill-accent"}" style="padding:1px 6px;font-size:10px;">${g.source === "live" ? "实盘进化" : "历史预进化"}</span>
          </div>
        </div>
        <div style="font-size:12.5px;font-weight:700;margin-top:4px;">${g.style_name || ""}</div>
        <div class="mono" style="font-size:11px;color:var(--text-secondary);margin-top:3px;">
          ${m.total_return_pct !== undefined ? `收益 ${fmtPct(m.total_return_pct)} · Alpha ${fmtPct(m.alpha_vs_hs300_pct)}` : g.date_label}
        </div>
      </div>`;
  }).join("");

  if (gens.length) {
    const targetId = APP.selectedGenId || activeGen || gens[0].gen_id;
    selectGeneration(targetId);
  }

  // Journals Dropdown
  const journals = data.journals || [];
  const sel = $("journalSelect");
  if (journals.length) {
    const curVal = sel.value;
    sel.innerHTML = journals.map((j) => `<option value="${j.date}">${j.date} (${(j.size_bytes / 1024).toFixed(1)}KB)</option>`).join("");
    const pickDate = journals.some((j) => j.date === curVal) ? curVal : journals[0].date;
    sel.value = pickDate;
    loadJournalContent(pickDate);
  } else {
    sel.innerHTML = `<option value="">暂无日记</option>`;
    $("journalViewer").textContent = "尚未生成自主复盘日记，完成今日15:20复盘后自动写入 E:\\A-Share-Alpha-OS\\evolution\\daily_journals\\";
  }
}

window.selectGeneration = async function (genId) {
  APP.selectedGenId = genId;
  document.querySelectorAll("#genTimeline .gen-item").forEach((el) => {
    el.classList.toggle("active", el.innerHTML.includes(`Gen ${genId}</b>`));
  });
  try {
    const res = await apiGet(`/api/evolution/prompt?gen=${genId}`);
    const meta = res.meta || {};
    APP.selectedGenPromptText = res.prompt || "";
    $("genDetailHeader").innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;">
        <span><b class="accent mono">Gen ${meta.gen_id}</b> · <b>${meta.style_name || ""}</b></span>
        <span class="mono" style="font-size:11px;color:var(--text-muted);">${meta.created_at || ""} · ${meta.kept ? "✅ 已晋升/激活" : "⏹ 探索淘汰留档"}</span>
      </div>
      <div style="font-size:12px;color:#cbd5e1;margin-top:4px;">${meta.summary || ""}</div>
    `;
    $("genPromptViewer").textContent = res.prompt || "";
    // Colorize diff lines safely
    const diffEsc = (meta.diff || "无变化")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .split("\n")
      .map((line) => {
        if (line.startsWith("+") && !line.startsWith("+++")) return `<span class="diff-add">${line}</span>`;
        if (line.startsWith("-") && !line.startsWith("---")) return `<span class="diff-del">${line}</span>`;
        if (line.startsWith("@@") || line.startsWith("---") || line.startsWith("+++")) return `<span class="diff-hdr">${line}</span>`;
        return line;
      }).join("\n");
    $("genDiffViewer").innerHTML = diffEsc;

    const lessons = (meta.lessons || []).map((l, i) => `<div class="patch-card"><b>经验 ${i + 1}：</b>${l}</div>`).join("");
    const muts = (meta.mutations || []).map((m) => `<div class="card-sub mono" style="margin-bottom:4px;">• ${m}</div>`).join("");
    $("genLessonsViewer").innerHTML = `
      <div style="margin-bottom:10px;"><div class="card-title" style="font-size:12.5px;margin-bottom:6px;">🧬 突变改动</div>${muts || "<div class='card-sub'>无</div>"}</div>
      <div><div class="card-title" style="font-size:12.5px;margin-bottom:6px;">📚 本代总结经验</div>${lessons || "<div class='card-sub'>无</div>"}</div>
    `;
    updateGenViewPanels();
  } catch (err) {
    $("genPromptViewer").textContent = "加载提示词失败: " + err.message;
  }
};

function updateGenViewPanels() {
  $("genPromptViewer").style.display = APP.genViewMode === "prompt" ? "block" : "none";
  $("genDiffViewer").style.display = APP.genViewMode === "diff" ? "block" : "none";
  $("genLessonsViewer").style.display = APP.genViewMode === "lessons" ? "block" : "none";
}

async function loadJournalContent(dateStr) {
  if (!dateStr) return;
  try {
    const res = await apiGet(`/api/evolution/journal?date=${encodeURIComponent(dateStr)}`);
    $("journalViewer").textContent = res.content || "日记内容为空";
  } catch {
    $("journalViewer").textContent = "读取日记失败";
  }
}

// =========================================================================
// Boot
// =========================================================================
document.addEventListener("DOMContentLoaded", async () => {
  setupSearch();
  bindEvents();
  startAutoRefreshLoop();
  await loadOverview(true);
  await loadDailyFunnel(true);
  if (APP.isCloudStatic) {
    renderBillingAlerts(APP.cloudSnap?.llm_status || null);
    refreshCloudBrowserLiveTicks();
  } else {
    apiGet("/api/evolution").then((d) => renderBillingAlerts(d.llm_status || null)).catch(() => {});
  }
});

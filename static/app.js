/* A-Share Alpha OS — Institutional Luxury 3-View Frontend */

const APP = {
  overview: null,
  funnel: null,
  currentStock: null,
  currentSubTab: "industries",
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
  el._t = setTimeout(() => el.classList.remove("show"), 2600);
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
  if (!r.ok) throw new Error(`未能加载云端快照 (${r.status})`);
  APP.cloudSnap = await r.json();
  APP.isCloudStatic = true;
  return APP.cloudSnap;
}

async function refreshCloudBrowserLiveTicks() {
  if (!APP.isCloudStatic || !APP.cloudSnap) return;
  const idxSyms = ["sh000001", "sz399001", "sz399006", "sh000300", "sh000852", "bj899050"];
  const posList = APP.cloudSnap.evolution?.sim_portfolio?.live_positions || [];
  const posSyms = posList.map((p) => p.symbol).filter(Boolean);
  const allSyms = Array.from(new Set([...idxSyms, ...posSyms]));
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
    const liveMap = await fetchBrowserTencentQuotes([norm]);
    const qt = liveMap[norm];
    if (!qt) throw new Error(`云端模式下未缓存 ${rawQ} K线，请输入6位主板代码获取实时盘口`);
    const price = qt.price || 10;
    const stop = Number((price * 0.945).toFixed(2)), tgt = Number((price * 1.15).toFixed(2));
    return {
      ok: true,
      macro: snap.overview.macro,
      market_gate: snap.overview.market_gate,
      analysis: {
        symbol: norm, code: qt.code, name: qt.name, quote: qt, moneyflow: null, live_flow_today: null,
        alpha_score: 62.0, raw_weighted_score: 62.0, regime_gate: snap.overview.macro.regime_gate, mine_penalty: 0,
        grade: "B", verdict: "云端浏览器实时盘口直连（历史K线在下次云端定时跑批缓存）",
        qualifies_buy: false, swing_pattern: "实时盘口速览", pattern_hit: false, ecological_role: "实时查询标的",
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
          macro: { label: "大盘体制共振", score: snap.overview.macro.macro_score, weight: 0.22, notes: [snap.overview.macro.regime_name] },
          sentiment: { label: "市场与个股情绪", score: 60, weight: 0.18, notes: [snap.overview.macro.phase_name] },
          industry: { label: "行业主线与景气", score: 60, weight: 0.22, notes: [`PE-TTM ${qt.pe_ttm}`] },
          flow: { label: "主力资金与盘口", score: qt.active_buy_ratio, weight: 0.23, notes: [`外盘主动买比 ${qt.active_buy_ratio}%，委比 ${qt.weibi}%`] },
          technical: { label: "中短线技术安全", score: 60, weight: 0.15, notes: [`换手率 ${qt.turnover_rate}%，量比 ${qt.vol_ratio}`] },
        },
        plan: {
          ideal_entry_lo: Number((price * 0.985).toFixed(2)), ideal_entry_hi: Number((price * 1.005).toFixed(2)),
          no_chase_price: Number((price * 1.02).toFixed(2)), stop_loss: stop, stop_loss_pct: -5.5,
          breakeven_trigger: Number((price * 1.04).toFixed(2)), half_trim_trigger: Number((price * 1.08).toFixed(2)),
          target_1: tgt, target_1_pct: 15.0, target_2: Number((price * 1.2).toFixed(2)), target_2_pct: 20.0,
          rr_ratio: 2.7, est_win_rate_pct: 60.0, ev_pct: 5.1, suggested_position_pct: 0,
          buy_lots_100: 0, buy_amount_yuan: 0, one_lot_cost_yuan: Math.round(price * 100),
          unaffordable_for_capital: false, max_loss_yuan: 0, max_loss_acct_pct: 0,
          t1_playbook: { gap_up: "高开过+4%自动上移成本保本", flat_open: "守住止损沿5日线观察", gap_down: "跌破止损无条件离场" },
          invalidation_triggers: [`跌破止损价 ${stop}`],
        },
      },
    };
  }
  throw new Error(`未知云端接口: ${p}`);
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
  if (APP.isCloudStatic) {
    throw new Error("当前为云端静态看板，模拟交易与进化由 GitHub Actions 自动调度执行");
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
// 3-View Tab Navigation
// =========================================================================
window.switchTab = function (tabName) {
  document.querySelectorAll(".nav-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((sec) => {
    sec.classList.toggle("active", sec.id === `tab-${tabName}`);
  });
  if (tabName === "autoevo") {
    if (!APP.evoData) loadAutoEvolution(true);
    else setTimeout(() => redrawEvolutionCharts(), 30);
  }
  if (tabName === "stock" && !APP.currentStock) {
    const defaultCode =
      APP.funnel?.buy_picks?.[0]?.symbol ||
      APP.funnel?.watchlist?.[0]?.symbol ||
      (APP.overview?.sectors?.stock_inflows || []).find((x) => isMainBoardSymbol(x.symbol))?.symbol ||
      "sh600900";
    loadStockAnalysis(defaultCode);
  }
  if (tabName === "stock" && APP.currentStock) {
    setTimeout(() => drawKlineCanvas(), 30);
  }
};

// =========================================================================
// View 2: Overview + Daily Main-Board Screener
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
    if (!silent) showToast("全市场指数与资金流已刷新");
  } catch (err) {
    console.error(err);
    if (!silent) showToast("行情刷新失败: " + err.message);
  }
}

async function loadDailyFunnel(silent = false) {
  const radarEl = $("radarList");
  if (radarEl) radarEl.innerHTML = `<div class="alert-chip alert-info">正在并发运行纯主板中短线筛选...</div>`;
  try {
    const data = await apiGet("/api/funnel");
    APP.funnel = data.funnel;
    renderDailyVerdictBanner(data.market_gate, data.funnel);
    renderRadarList(data.funnel.all_radar || []);
    if (!silent) showToast(`筛选完成：${data.funnel.action === "BUY" ? "发现符合条件买点" : "当前建议空仓观望"}`);
  } catch (err) {
    if (radarEl) radarEl.innerHTML = `<div class="alert-chip alert-danger">漏斗扫描失败: ${err.message}</div>`;
  }
}

function renderTopTicker(data) {
  const idxD = data.indices_data || {};
  const sessionEl = $("sessionText");
  if (sessionEl) {
    const cleanLabel = String(idxD.session_label || "实时行情").replace(/[☁️🟢🔴🟡⚡]/g, "").trim();
    const hasTime = /\d{2}:\d{2}/.test(cleanLabel);
    const tm = (idxD.updated_at || "").slice(-8);
    sessionEl.textContent = (!hasTime && tm) ? `${cleanLabel} · ${tm}` : cleanLabel;
  }

  const keepSyms = ["sh000001", "sz399001", "sh000300", "sh000852", "sz399006"];
  const allIdx = idxD.indices || [];
  const ordered = keepSyms.map((s) => allIdx.find((x) => x.symbol === s)).filter(Boolean);
  const displayList = ordered.length ? ordered : allIdx.slice(0, 5);

  const chips = [
    `<div class="idx-chip">
      <span class="idx-name">两市成交</span>
      <span class="idx-price mono gold">${fmtNum(idxD.total_amount_yi, 0)}亿</span>
      <span class="idx-chg mono flat">量比 ${fmtNum(idxD.market_vol_ratio, 2)}</span>
    </div>`,
    ...displayList.map((x) => `
      <div class="idx-chip">
        <span class="idx-name">${x.name}</span>
        <span class="idx-price mono">${fmtNum(x.price)}</span>
        <span class="idx-chg mono ${chgClass(x.change_pct)}">${fmtPct(x.change_pct)}</span>
      </div>`),
  ];

  if (idxD.hk_tech_chg !== undefined && idxD.hk_tech_chg !== null && Math.abs(Number(idxD.hk_tech_chg)) > 0.0001) {
    chips.push(`
      <div class="idx-chip">
        <span class="idx-name">恒生科技</span>
        <span class="idx-chg mono ${chgClass(idxD.hk_tech_chg)}">${fmtPct(idxD.hk_tech_chg)}</span>
      </div>`);
  }

  const strip = $("indicesStrip");
  if (strip) strip.innerHTML = chips.join("");
}

function renderGateSummary(data) {
  const g = data.market_gate || {};
  const lightEl = $("gateLightPill");
  if (lightEl) {
    lightEl.textContent = String(g.light_label || "检测中").replace(/[🟢🟡🔴]/g, "").trim();
    lightEl.className = `pill ${g.light === "GREEN" ? "pill-up" : g.light === "RED" ? "pill-down" : "pill-gold"}`;
  }
  const brkEl = $("breakerBannerPill");
  if (brkEl) brkEl.textContent = String(g.breaker_label || "风控正常").replace(/[🟢🟡🔴🛡️]/g, "").trim();
  const maxEl = $("gateMaxPosPill");
  if (maxEl) maxEl.textContent = `总仓上限 ${g.allowed_max_pos ?? 0}% · 单票 ${g.single_stock_cap ?? 0}%`;
}

function renderDailyVerdictBanner(gate, funnel) {
  const banner = $("dailyVerdictBanner");
  if (!banner) return;
  banner.className = `verdict-banner action-${funnel.action}`;
  const headline = String(funnel.headline || "").replace(/[🟢🟡🔴⚡🛡️🎯]/g, "").trim();
  $("verdictHeadline").textContent = headline;
  $("verdictHeadline").className = `verdict-headline ${funnel.action === "BUY" ? "up" : "gold"}`;
  $("verdictSubline").textContent = funnel.subline || "";

  const fc = funnel.funnel_counts || {};
  const gatePills = [
    ...(gate.red_flags || []).map((x) => `<span class="pill pill-down">${x}</span>`),
    ...(gate.yellow_flags || []).map((x) => `<span class="pill pill-gold">${x}</span>`),
    ...(gate.pass_checks || []).slice(0, 2).map((x) => `<span class="pill pill-accent">${x}</span>`),
  ];

  $("funnelStrip").innerHTML = `
    <div class="funnel-step">全市场 <b>${fc.market_total || 5500}</b></div>
    <span class="funnel-arrow">›</span>
    <div class="funnel-step">活跃主线 <b>${fc.mainline_pool || 0}</b></div>
    <span class="funnel-arrow">›</span>
    <div class="funnel-step">零排雷 <b>${fc.zero_mine_passed || 0}</b></div>
    <span class="funnel-arrow">›</span>
    <div class="funnel-step" style="border-color:${funnel.action === "BUY" ? "var(--up-border)" : "var(--border-gold)"};">
      主板可买 <b class="${funnel.action === "BUY" ? "up" : "gold"}">${fc.final_buy_count || 0} 只</b>
    </div>
    <div style="display:flex;gap:6px;flex-wrap:wrap;margin-left:auto;">
      ${gatePills.slice(0, 2).join("")}
    </div>
  `;

  const area = $("verdictPicksArea");
  const buys = funnel.buy_picks || [];
  const watches = funnel.watchlist || [];
  let html = "";

  if (buys.length) {
    html += `<div class="buy-cards-grid">`;
    html += buys.map((b) => `
      <div class="buy-pick-card" onclick="jumpToStock('${b.symbol}')" style="cursor:pointer;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;">
            <div class="grade-badge grade-${b.grade}">${b.grade}</div>
            <div>
              <div style="font-size:14.5px;font-weight:700;">
                <span>${b.name}</span>
                <span class="mono" style="font-size:11.5px;color:var(--text-muted);margin-left:5px;">${b.code}</span>
                <span class="mono ${chgClass(b.change_pct)}" style="font-size:13px;margin-left:8px;">${fmtNum(b.price)} (${fmtPct(b.change_pct)})</span>
              </div>
              <div style="font-size:11.5px;color:var(--gold-soft);margin-top:1px;">${b.swing_pattern} · ${b.ecological_role}</div>
            </div>
          </div>
          <span class="pill pill-gold mono">评分 ${fmtNum(b.alpha_score, 1)}</span>
        </div>

        <div class="pick-metrics">
          <div class="pick-mini">
            <div class="metric-label">低吸区 / 禁追</div>
            <div class="mono accent" style="font-weight:600;font-size:12px;">${b.ideal_entry_lo}~${b.ideal_entry_hi}</div>
            <div class="mono" style="font-size:10.5px;color:var(--text-muted);">禁追 &gt;${b.no_chase_price}</div>
          </div>
          <div class="pick-mini">
            <div class="metric-label">止损 / 保本</div>
            <div class="mono down" style="font-weight:600;font-size:12px;">${b.stop_loss} (${b.stop_loss_pct}%)</div>
            <div class="mono gold" style="font-size:10.5px;">保本 ${b.breakeven_trigger}</div>
          </div>
          <div class="pick-mini">
            <div class="metric-label">目标1 / 盈亏比</div>
            <div class="mono up" style="font-weight:600;font-size:12px;">${b.target_1} (+${b.target_1_pct}%)</div>
            <div class="mono" style="font-size:10.5px;color:var(--text-muted);">RR ${b.rr_ratio}:1</div>
          </div>
          <div class="pick-mini" style="border-color:var(--border-gold);">
            <div class="metric-label">建议仓位</div>
            <div class="mono gold" style="font-weight:700;font-size:12px;">${b.suggested_position_pct}% · ${b.buy_lots_100}手</div>
            <div class="mono" style="font-size:10.5px;color:var(--text-secondary);">最大亏 ${fmtYuan(b.max_loss_yuan)}</div>
          </div>
        </div>
      </div>`).join("");
    html += `</div>`;
  }

  if (watches.length) {
    html += `
      <div style="margin-top:14px;">
        <div class="card-sub" style="margin-bottom:8px;color:var(--text-secondary);">
          ${buys.length ? "备选预备池" : "空仓观望期 · 主板预备观察池（未达低吸区绝不追高）"}
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:9px;">
          ${watches.map((w) => `
            <div class="buy-pick-card watch-card" style="padding:10px 13px;" onclick="jumpToStock('${w.symbol}')">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span><b>${w.name}</b> <span class="mono" style="font-size:11px;color:var(--text-muted)">${w.code}</span></span>
                <span class="mono gold" style="font-weight:600;font-size:12px;">${w.alpha_score}分 · <span class="${chgClass(w.change_pct)}">${fmtPct(w.change_pct)}</span></span>
              </div>
              <div style="font-size:11.5px;color:var(--text-muted);margin-top:4px;">
                回踩区 <b class="mono accent">${w.ideal_entry_lo}~${w.ideal_entry_hi}</b> · 乖离 ${fmtPct(w.bias5)}
                ${w.mine_count > 0 ? ` · <span class="up">排雷提示: ${w.mines_brief?.[0] || "谨慎"}</span>` : ""}
              </div>
            </div>`).join("")}
        </div>
      </div>`;
  }

  area.innerHTML = html;
}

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
  $("netFlowVal").innerHTML = `<span class="${chgClass(nf)}">${nf >= 0 ? "+" : ""}${fmtNum(nf, 1)}亿</span>`;

  const sp = m.style_spread || 0;
  $("styleSpreadVal").innerHTML = `<span class="mono ${sp > 0.3 ? "gold" : sp < -0.3 ? "accent" : ""}">${sp > 0 ? "+" : ""}${fmtNum(sp, 2)}%</span> <span style="font-size:11px;color:var(--text-muted)">${sp > 0.35 ? "权重" : sp < -0.35 ? "成长" : "均衡"}</span>`;

  const hkTech = Number(m.hk_tech_chg ?? idxD.hk_tech_chg ?? 0);
  const etf300 = (idxD.etf_watch || []).find((e) => e.symbol === "sh510300");
  $("etfWatchVal").innerHTML = `<span class="${chgClass(hkTech)}">${fmtPct(hkTech)}</span> <span style="font-size:11px;color:var(--text-muted)">/ ETF ${etf300 ? fmtNum(etf300.amount_yi, 0) + "亿" : "--"}</span>`;

  const alerts = [];
  if (m.etf_national_team_signal) {
    alerts.push(`<div class="alert-chip alert-warn"><b>宽基 ETF 放量托底</b>：沪深300等宽基放量护盘，聚焦主板核心，避免追高弱势跟风。</div>`);
  } else if (m.index_distortion_alert) {
    alerts.push(`<div class="alert-chip alert-danger"><b>指数失真提示</b>：权重撑指数而个股中位数偏弱，严禁看红盘追高。</div>`);
  } else {
    alerts.push(`<div class="alert-chip alert-ok">上证${m.above_ma5 ? "站上" : "跌破"} MA5 / ${m.above_ma20 ? "站上" : "跌破"} MA20 · 主线：${(m.main_themes || []).slice(0, 3).join(" · ") || "观察中"}</div>`);
  }
  $("macroAlerts").innerHTML = alerts.join("");
}

function renderSentimentGaugeSvg(temp) {
  const svg = $("sentimentGaugeSvg");
  if (!svg) return;
  const clamped = Math.max(0, Math.min(100, Number(temp || 0)));
  const r = 43, cx = 60, cy = 60;
  const arcPath = (a1, a2) => {
    const x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
    const x2 = cx + r * Math.cos(a2), y2 = cy + r * Math.sin(a2);
    return `M ${x1.toFixed(1)} ${y1.toFixed(1)} A ${r} ${r} 0 ${a2 - a1 > Math.PI ? 1 : 0} 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`;
  };
  let color = "#e5a93c";
  if (clamped >= 78) color = "#a78bfa";
  else if (clamped >= 55) color = "#f43f5e";
  else if (clamped >= 40) color = "#e5a93c";
  else if (clamped < 25) color = "#10b981";

  svg.innerHTML = `
    <path d="${arcPath(Math.PI, 2 * Math.PI)}" fill="none" stroke="rgba(255,255,255,0.08)" stroke-width="8" stroke-linecap="round" />
    <path d="${arcPath(Math.PI, Math.PI + (clamped / 100) * Math.PI)}" fill="none" stroke="${color}" stroke-width="8" stroke-linecap="round" />
    <text x="${cx}" y="56" text-anchor="middle" fill="#f1f5f9" font-family="JetBrains Mono,Consolas,monospace" font-size="21" font-weight="700">${clamped.toFixed(1)}°</text>
    <text x="${cx}" y="74" text-anchor="middle" fill="#64748b" font-size="10">市场情绪温度</text>
  `;
}

function renderSentimentCard(data) {
  const m = data.macro || {};
  const b = data.breadth || {};
  $("phaseBadge").textContent = m.phase_name || "--";
  $("phaseAdvice").textContent = m.phase_advice || "--";
  renderSentimentGaugeSvg(m.sentiment_temp);

  $("limitRatioVal").innerHTML = `<span class="up">${b.limit_up_non_st ?? 0}</span> <span class="flat">/</span> <span class="down">${b.limit_down_non_st ?? 0}</span>`;
  const brRate = Number(b.broken_limit_rate ?? m.broken_limit_rate ?? 0);
  const ylb = Number(b.yesterday_lianban_chg ?? m.yesterday_lianban_chg ?? 0);
  $("relayMicroVal").innerHTML = `<span class="${brRate >= 38 ? "down" : "gold"}">${fmtNum(brRate, 0)}%</span> <span class="flat">/</span> <span class="${chgClass(ylb)}">${fmtPct(ylb)}</span>`;

  const phases = [["P1", "冰点"], ["P2", "试错"], ["P3", "启动"], ["P4", "发酵"], ["P5", "高潮"], ["P6", "分歧"], ["P7", "退潮"]];
  $("phaseStepper").innerHTML = phases.map(([code, lbl]) => `<div class="phase-step ${m.phase_code === code ? "active" : ""}">${lbl}</div>`).join("");

  const tot = Math.max(1, b.total || 1);
  const upW = ((b.up_count || 0) / tot) * 100;
  const flW = ((b.flat_count || 0) / tot) * 100;
  $("breadthUpLbl").textContent = `上涨 ${b.up_count} (${b.up_ratio}%)`;
  $("medianBadge").textContent = `中位数 ${fmtPct(b.median_chg)}`;
  $("breadthDownLbl").textContent = `下跌 ${b.down_count}`;
  $("breadthUpBar").style.width = upW.toFixed(1) + "%";
  $("breadthFlatBar").style.width = flW.toFixed(1) + "%";
  $("breadthDownBar").style.width = Math.max(0, 100 - upW - flW).toFixed(1) + "%";
}

function renderRadarList(picks) {
  const box = $("radarList");
  if (!box) return;
  const mainPicks = (picks || []).filter((p) => isMainBoardSymbol(p.symbol));
  const list = mainPicks.length ? mainPicks : (picks || []);
  if (!list.length) {
    box.innerHTML = `<div class="alert-chip alert-warn">暂无主板雷达标的，点击右上角重新扫描。</div>`;
    return;
  }
  box.innerHTML = list.slice(0, 12).map((p) => `
    <div class="radar-row" onclick="jumpToStock('${p.symbol}')">
      <div style="display:flex;align-items:center;gap:10px;min-width:0;">
        <div class="grade-badge grade-${p.grade}">${p.grade}</div>
        <div style="min-width:0;">
          <div style="font-weight:600;font-size:13px;display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span>${p.name}</span>
            <span class="mono" style="font-size:11px;color:var(--text-muted)">${p.code}</span>
            ${p.qualifies_buy ? `<span class="pill pill-up" style="padding:1px 6px;font-size:10px;">可买</span>` : ""}
            ${p.mine_count > 0 ? `<span class="pill pill-down" style="padding:1px 6px;font-size:10px;">雷${p.mine_count}</span>` : ""}
          </div>
          <div style="font-size:11px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
            ${p.swing_pattern} · 乖离 ${fmtPct(p.bias5)}
          </div>
        </div>
      </div>
      <div style="text-align:right;flex-shrink:0;">
        <div class="mono" style="font-weight:700;font-size:13px;">
          <span class="gold">${fmtNum(p.alpha_score, 1)}</span>
          <span class="${chgClass(p.change_pct)}" style="font-size:11.5px;margin-left:5px;">${fmtPct(p.change_pct)}</span>
        </div>
        <div class="mono" style="font-size:11px;color:var(--text-muted);">
          ${p.qualifies_buy ? `仓${p.suggested_position_pct}% · ${p.buy_lots_100}手` : `低吸 ${p.ideal_entry_lo}`}
        </div>
      </div>
    </div>`).join("");
}

function renderMarketTable() {
  if (!APP.overview) return;
  const sub = APP.currentSubTab;
  const sec = APP.overview.sectors || {};
  const br = APP.overview.breadth || {};
  const head = $("marketTableHead");
  const body = $("marketTableBody");
  if (!head || !body) return;

  if (sub === "industries" || sub === "concepts") {
    const list = sub === "industries" ? (sec.industries || []) : (sec.concepts || []);
    head.innerHTML = `<tr><th>板块</th><th>今日涨幅</th><th>5日 / 20日</th><th>宽度</th><th>主力净流</th><th>领涨核心</th></tr>`;
    body.innerHTML = list.map((x) => {
      const lzg = x.leader || {};
      return `
        <tr>
          <td style="font-weight:600;">${x.name}</td>
          <td class="mono ${chgClass(x.change_pct)}" style="font-weight:600;">${fmtPct(x.change_pct)}</td>
          <td class="mono" style="font-size:11.5px;"><span class="${chgClass(x.d5_pct)}">${fmtPct(x.d5_pct)}</span> / <span class="${chgClass(x.d20_pct)}">${fmtPct(x.d20_pct)}</span></td>
          <td class="mono" style="font-size:11.5px;">${x.breadth_pct}%</td>
          <td class="mono ${chgClass(x.main_net_yi)}">${x.main_net_yi >= 0 ? "+" : ""}${fmtNum(x.main_net_yi, 2)}亿</td>
          <td>${lzg.name ? `<span class="clickable" onclick="jumpToStock('${lzg.symbol}')">${lzg.name}</span> <span class="mono ${chgClass(lzg.change_pct)}" style="font-size:11.5px;">${fmtPct(lzg.change_pct)}</span>` : "--"}</td>
        </tr>`;
    }).join("");
  } else if (sub === "sector_flow") {
    const list = sec.sector_inflows || [];
    head.innerHTML = `<tr><th>行业</th><th>平均涨幅</th><th>主力净流入</th><th>净流入占比</th><th>领涨核心</th></tr>`;
    body.innerHTML = list.map((x) => `
      <tr>
        <td style="font-weight:600;">${x.name}</td>
        <td class="mono ${chgClass(x.change_pct)}">${fmtPct(x.change_pct)}</td>
        <td class="mono ${chgClass(x.net_yi)}" style="font-weight:600;">${x.net_yi >= 0 ? "+" : ""}${fmtNum(x.net_yi, 2)}亿</td>
        <td class="mono ${chgClass(x.net_ratio)}">${fmtPct(x.net_ratio)}</td>
        <td><span class="clickable" onclick="jumpToStock('${x.leader_symbol}')">${x.leader_name}</span> <span class="mono ${chgClass(x.leader_chg)}">${fmtPct(x.leader_chg)}</span></td>
      </tr>`).join("");
  } else if (sub === "stock_flow") {
    const list = sec.stock_inflows || [];
    head.innerHTML = `<tr><th>标的</th><th>现价 / 涨幅</th><th>主力净流入</th><th>超大单</th><th>成交额</th><th></th></tr>`;
    body.innerHTML = list.map((x) => `
      <tr>
        <td><span class="clickable" onclick="jumpToStock('${x.symbol}')">${x.name}</span> <span class="mono" style="font-size:11px;color:var(--text-muted)">${x.code}</span></td>
        <td class="mono">${fmtNum(x.price)} <span class="${chgClass(x.change_pct)}">${fmtPct(x.change_pct)}</span></td>
        <td class="mono up" style="font-weight:600;">+${fmtNum(x.net_yi, 2)}亿</td>
        <td class="mono ${chgClass(x.r0_net_yi)}">${x.r0_net_yi >= 0 ? "+" : ""}${fmtNum(x.r0_net_yi, 2)}亿</td>
        <td class="mono">${fmtNum(x.amount_yi, 2)}亿</td>
        <td><button class="btn btn-sm btn-ghost" onclick="jumpToStock('${x.symbol}')">诊断</button></td>
      </tr>`).join("");
  } else {
    const list = sub === "gainers" ? (br.top_gainers || []) : (br.top_losers || []);
    head.innerHTML = `<tr><th>标的</th><th>现价</th><th>今日涨幅</th><th>5日 / 10日</th><th>换手 / 成交</th><th></th></tr>`;
    body.innerHTML = list.map((x) => `
      <tr>
        <td>
          <span class="clickable" onclick="jumpToStock('${x.symbol}')">${x.name}</span>
          <span class="mono" style="font-size:11px;color:var(--text-muted)">${x.code}</span>
          ${x.is_limit_up ? `<span class="pill pill-up" style="padding:1px 5px;font-size:10px;">涨停</span>` : ""}
          ${x.is_limit_down ? `<span class="pill pill-down" style="padding:1px 5px;font-size:10px;">跌停</span>` : ""}
        </td>
        <td class="mono">${fmtNum(x.price)}</td>
        <td class="mono ${chgClass(x.change_pct)}" style="font-weight:600;">${fmtPct(x.change_pct)}</td>
        <td class="mono" style="font-size:11.5px;"><span class="${chgClass(x.d5_pct)}">${fmtPct(x.d5_pct)}</span> / <span class="${chgClass(x.d10_pct)}">${fmtPct(x.d10_pct)}</span></td>
        <td class="mono" style="font-size:11.5px;">${fmtNum(x.turnover_rate, 1)}% / ${fmtNum(x.amount_yi, 2)}亿</td>
        <td><button class="btn btn-sm btn-ghost" onclick="jumpToStock('${x.symbol}')">诊断</button></td>
      </tr>`).join("");
  }
}

function renderNewsFeed(news) {
  if (!news) return;
  $("newsBiasBadges").innerHTML = `<span class="pill pill-up mono">催化 ${news.bull_hits || 0}</span><span class="pill pill-down mono">风险 ${news.bear_hits || 0}</span>`;
  const items = news.items || [];
  $("newsFeedList").innerHTML = items.length
    ? items.map((n) => `
      <div class="news-item ${n.sentiment}">
        <div class="news-meta">
          <span class="mono">${(n.time || "").slice(-8)}</span>
          ${(n.signals || []).map((s) => `<span class="pill ${n.sentiment === "bull" ? "pill-up" : n.sentiment === "bear" ? "pill-down" : "pill-subtle"}" style="padding:1px 6px;font-size:10px;">${s}</span>`).join("")}
        </div>
        <div>${n.text}</div>
      </div>`).join("")
    : `<div class="alert-chip alert-warn">暂无电报数据</div>`;
}

function updateQuickChipsFromLive(data) {
  const flows = (data.sectors?.stock_inflows || []).filter((x) => isMainBoardSymbol(x.symbol)).slice(0, 4);
  const anchors = [
    { symbol: "sh600900", name: "长江电力" },
    { symbol: "sz002463", name: "沪电股份" },
    { symbol: "sh600036", name: "招商银行" },
    { symbol: "sh600519", name: "贵州茅台" },
  ];
  const seen = new Set();
  const merged = [];
  for (const x of [...flows, ...anchors]) {
    if (!x.symbol || seen.has(x.symbol) || !isMainBoardSymbol(x.symbol)) continue;
    seen.add(x.symbol);
    merged.push(x);
  }
  const el = $("hotQuickChips");
  if (el) {
    el.innerHTML = merged.slice(0, 6).map((x) => `<button class="quick-chip" onclick="loadStockAnalysis('${x.symbol}')">${x.name}</button>`).join("");
  }
}

// =========================================================================
// View 3: Individual Stock Diagnosis & K-Line Canvas
// =========================================================================
window.jumpToStock = function (symbol) {
  switchTab("stock");
  loadStockAnalysis(symbol);
};

async function loadStockAnalysis(query) {
  const q = (query || "").trim();
  if (!q) return;
  $("stockDirectInput").value = q;
  $("stockTitle").textContent = `正在诊断 ${q} ...`;
  try {
    const res = await apiGet(`/api/stock?q=${encodeURIComponent(q)}`);
    APP.currentStock = res.analysis;
    renderStockAnalysis(res.analysis);
  } catch (err) {
    $("stockTitle").textContent = "诊断失败";
    showToast("诊断失败: " + err.message);
  }
}

function renderStockAnalysis(a) {
  const q = a.quote, t = a.technicals, p = a.plan;
  const gradeColors = { S: "#f43f5e", A: "#f43f5e", B: "#e5a93c", C: "#38bdf8", D: "#10b981" };
  $("stockScoreCircle").style.borderColor = gradeColors[a.grade] || "#e5a93c";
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
  $("stockVerdictText").textContent = String(a.verdict || "").replace(/[☁️🟢🟡🔴⚡]/g, "").trim();

  const vwapTxt = q.vwap ? ` · 均价线 ${fmtNum(q.vwap)} (${fmtPct(q.vwap_gap_pct)})` : "";
  const dvTxt = a.tushare_dv_ttm ? ` · 股息率 ${fmtNum(a.tushare_dv_ttm, 2)}%` : "";
  $("stockQuickStats").textContent = `成交 ${fmtNum(q.amount_yi)}亿 · 换手 ${fmtNum(q.turnover_rate)}% · 量比 ${fmtNum(q.vol_ratio)} · 单手 ${fmtYuan(p.one_lot_cost_yuan)} · 市值 ${fmtNum(q.float_mv_yi, 0)}亿 · PE ${fmtNum(q.pe_ttm, 1)}${vwapTxt}${dvTxt}`;

  const redlineWarn = t.pct_10d >= 75 || t.pct_30d >= 150;
  $("techIndicatorsStrip").innerHTML = `
    <div class="metric-box"><div class="metric-label">MA5 / 10 / 20</div><div class="metric-val mono" style="font-size:11.5px;white-space:nowrap;">${t.ma5}/${t.ma10}/${t.ma20}</div></div>
    <div class="metric-box"><div class="metric-label">乖离 BIAS5 / RSI14</div><div class="metric-val mono" style="font-size:12px;">${fmtPct(t.bias5)} / ${t.rsi14}</div></div>
    <div class="metric-box"><div class="metric-label">60日获利 / 成本</div><div class="metric-val mono" style="font-size:12px;">${t.chip_profit_ratio}% / ${t.avg_cost_60d}</div></div>
    <div class="metric-box"><div class="metric-label">异动 10日 / 30日</div><div class="metric-val mono ${redlineWarn ? "up" : ""}" style="font-size:12px;">${fmtPct(t.pct_10d)} / ${fmtPct(t.pct_30d)}</div></div>
  `;

  renderFactorRadarSvg(a.factors);

  if (a.mines && a.mines.length) {
    $("mineBadge").textContent = `触发 ${a.mines.length} 项排雷 (-${a.mine_penalty}分)`;
    $("mineBadge").className = "pill pill-up";
    $("mineAuditList").innerHTML = a.mines.map((m) => `<div class="alert-chip alert-danger" style="margin-top:0;margin-bottom:6px;padding:6px 9px;font-size:11.5px;"><b>[${m.severity} -${m.penalty}]</b> ${m.msg}</div>`).join("");
  } else {
    $("mineBadge").textContent = "排雷全通过 (0扣分)";
    $("mineBadge").className = "pill pill-down";
    $("mineAuditList").innerHTML = `
      <div class="alert-chip alert-ok" style="margin-top:0;font-size:12px;">未触发板块权限、ST、业绩亏损、流动性、乖离或解禁等排雷项。</div>
      <div class="card-sub mono" style="margin-top:8px;">原分 ${a.raw_weighted_score} × 门控 ${a.regime_gate}x = <b class="gold">${a.alpha_score}</b></div>`;
  }

  $("factorBarsContainer").innerHTML = ["macro", "sentiment", "industry", "flow", "technical"].map((k) => {
    const f = a.factors[k];
    return `
      <div class="factor-bar-row">
        <div class="factor-bar-head">
          <span style="font-weight:500;">${f.label} <span class="mono" style="color:var(--text-muted);font-size:11px;">(${(f.weight * 100).toFixed(0)}%)</span></span>
          <span class="mono" style="font-weight:700;color:${f.score >= 70 ? "var(--up)" : f.score >= 55 ? "var(--gold-soft)" : "var(--text-secondary)"}">${fmtNum(f.score, 1)}</span>
        </div>
        <div class="factor-track"><div class="factor-fill" style="width:${f.score}%"></div></div>
        <div class="factor-notes">${(f.notes || []).join("；")}</div>
      </div>`;
  }).join("");

  $("evBadge").textContent = `EV ${p.ev_pct >= 0 ? "+" : ""}${p.ev_pct}% · 盈亏比 ${p.rr_ratio}:1 · 胜率 ~${p.est_win_rate_pct}%`;
  $("evBadge").className = `pill mono ${p.ev_pct > 0 && p.rr_ratio >= 2 ? "pill-gold" : "pill-subtle"}`;
  $("tradingPlanGrid").innerHTML = `
    <div class="plan-box">
      <div class="metric-label">理想低吸区间 / 禁追线</div>
      <div class="metric-val mono accent">${p.ideal_entry_lo} ~ ${p.ideal_entry_hi}</div>
      <div class="card-sub">超过 <b class="gold">${p.no_chase_price}</b> 放弃追高</div>
    </div>
    <div class="plan-box" style="border-color:var(--down-border);">
      <div class="metric-label">刚性止损位</div>
      <div class="metric-val mono down">${p.stop_loss} (${p.stop_loss_pct}%)</div>
      <div class="card-sub">ATR14 = ${t.atr14} (${t.atr_pct}%)</div>
    </div>
    <div class="plan-box" style="border-color:var(--border-gold);">
      <div class="metric-label">保本线 / 减半锁利</div>
      <div class="metric-val mono gold">${p.breakeven_trigger} / ${p.half_trim_trigger}</div>
      <div class="card-sub">浮盈达标即上移保本止损</div>
    </div>
    <div class="plan-box" style="border-color:var(--up-border);">
      <div class="metric-label">波段目标 1 / 目标 2</div>
      <div class="metric-val mono up">${p.target_1} (+${p.target_1_pct}%) / ${p.target_2}</div>
      <div class="card-sub">沿 5/10 日线跟踪移动止盈</div>
    </div>
    <div class="plan-box" style="border-color:var(--border-gold);background:rgba(229,169,60,0.06);">
      <div class="metric-label">以损定仓建议</div>
      <div class="metric-val mono gold" style="font-size:16px;">${p.suggested_position_pct}% · ${p.buy_lots_100}手 (${fmtYuan(p.buy_amount_yuan)})</div>
      <div class="card-sub">${p.unaffordable_for_capital ? `单手需${fmtYuan(p.one_lot_cost_yuan)}超上限` : (p.suggested_position_pct > 0 ? "匹配万1.5不免五最优仓位" : "暂放观察池，等低吸信号")}</div>
    </div>
    <div class="plan-box">
      <div class="metric-label">止损最大风险敞口</div>
      <div class="metric-val mono" style="color:#a7f3d0;">${p.buy_lots_100 > 0 ? `${fmtYuan(p.max_loss_yuan)} (${p.max_loss_acct_pct}%)` : "¥0 (观望)"}</div>
      <div class="card-sub">严控单笔风险 ≤ 总资金 2%</div>
    </div>
  `;

  const pb = p.t1_playbook || {};
  $("t1PlaybookBox").innerHTML = `
    <div class="playbook-box"><b class="up">次日高开剧本</b><div style="margin-top:4px;color:var(--text-secondary);">${pb.gap_up || ""}</div></div>
    <div class="playbook-box"><b class="gold">次日平开震荡</b><div style="margin-top:4px;color:var(--text-secondary);">${pb.flat_open || ""}</div></div>
    <div class="playbook-box"><b class="down">次日低开防守</b><div style="margin-top:4px;color:var(--text-secondary);">${pb.gap_down || ""}</div></div>
  `;

  $("invalidationBox").innerHTML = `<div class="alert-chip alert-warn"><b>证伪离场条件：</b>${(p.invalidation_triggers || []).join(" ｜ ")}</div>`;

  $("weibiBadge").textContent = `委比 ${q.weibi >= 0 ? "+" : ""}${q.weibi}% · 外盘 ${q.active_buy_ratio}%`;
  $("weibiBadge").className = `pill mono ${q.weibi >= 0 ? "pill-up" : "pill-down"}`;
  const asksHtml = [...(q.asks || [])].reverse().map((x, idx) => `<div class="ob-row" style="background:rgba(16,185,129,0.06);"><span class="flat">卖${5 - idx}</span><span class="mono down">${fmtNum(x.price)}</span><span class="mono">${Math.round(x.vol)}手</span></div>`).join("");
  const bidsHtml = (q.bids || []).map((x, idx) => `<div class="ob-row" style="background:rgba(244,63,94,0.06);"><span class="flat">买${idx + 1}</span><span class="mono up">${fmtNum(x.price)}</span><span class="mono">${Math.round(x.vol)}手</span></div>`).join("");
  $("orderBookBox").innerHTML = `<div><div class="card-sub" style="margin-bottom:5px;">卖盘五档</div>${asksHtml}</div><div><div class="card-sub" style="margin-bottom:5px;">买盘五档</div>${bidsHtml}</div>`;

  let mfHtml = "";
  if (a.live_flow_today) {
    const lf = a.live_flow_today;
    mfHtml += `<div class="metric-box" style="margin-bottom:8px;border-color:var(--up-border);"><div class="metric-label">今日主力净流入</div><div class="mono up" style="font-size:13px;font-weight:700;">+${fmtNum(lf.net_yi, 2)}亿 (超大单 ${lf.r0_net_yi >= 0 ? "+" : ""}${fmtNum(lf.r0_net_yi, 2)}亿)</div></div>`;
  }
  if (a.moneyflow) {
    const mf = a.moneyflow;
    mfHtml += `<div class="metric-box"><div class="metric-label">结算超大单 (截至 ${mf.date})</div><div class="mono" style="font-size:12px;margin-top:3px;">近1日: <span class="${chgClass(mf.r0_net_wan)}">${mf.r0_net_wan >= 0 ? "+" : ""}${fmtNum(mf.r0_net_wan / 10000, 2)}亿</span> · 5日: <span class="${chgClass(mf.r0_net_5d_wan)}">${mf.r0_net_5d_wan >= 0 ? "+" : ""}${fmtNum(mf.r0_net_5d_wan / 10000, 2)}亿</span></div></div>`;
  }
  $("moneyflowDetailBox").innerHTML = mfHtml || `<div class="card-sub">外盘 ${Math.round(q.outer_vol)}手 vs 内盘 ${Math.round(q.inner_vol)}手</div>`;

  APP.klineState = { bars: t.chart_bars || [], plan: p, livePrice: q.price };
  setTimeout(() => drawKlineCanvas(), 25);
}

function renderFactorRadarSvg(factors) {
  const svg = $("radarSvg");
  if (!svg) return;
  const keys = ["macro", "sentiment", "industry", "flow", "technical"];
  const labels = ["大盘", "情绪", "主线", "资金", "技术"];
  const cx = 105, cy = 90, R = 58;
  const pt = (idx, ratio) => {
    const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / 5;
    return [cx + R * ratio * Math.cos(ang), cy + R * ratio * Math.sin(ang)];
  };
  let gridSvg = "";
  for (const r of [0.33, 0.66, 1.0]) {
    gridSvg += `<polygon points="${keys.map((_, i) => pt(i, r).map((v) => v.toFixed(1)).join(",")).join(" ")}" fill="none" stroke="rgba(255,255,255,0.09)" stroke-width="1" />`;
  }
  for (let i = 0; i < 5; i++) {
    const [x, y] = pt(i, 1.0), [lx, ly] = pt(i, 1.26);
    gridSvg += `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="rgba(255,255,255,0.09)" stroke-width="1" />`;
    gridSvg += `<text x="${lx.toFixed(1)}" y="${(ly + 4).toFixed(1)}" text-anchor="middle" fill="#94a3b8" font-size="11">${labels[i]}</text>`;
  }
  const dataPts = keys.map((k, i) => pt(i, Math.max(0.1, (factors[k]?.score || 0) / 100)).map((v) => v.toFixed(1)).join(",")).join(" ");
  svg.innerHTML = `${gridSvg}<polygon points="${dataPts}" fill="rgba(229, 169, 60, 0.22)" stroke="#e5a93c" stroke-width="2" />`;
}

function drawKlineCanvas(hoverIdx = -1) {
  const canvas = $("klineCanvas");
  const st = APP.klineState;
  if (!canvas || !st || !st.bars || !st.bars.length) return;

  const rect = canvas.parentElement.getBoundingClientRect();
  if (rect.width < 40) return;
  const W = Math.max(320, Math.floor(rect.width - 12)), H = Math.max(240, Math.floor(rect.height - 12));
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
  const barW = Math.max(2, Math.min(11, stepX * 0.62));

  ctx.strokeStyle = "rgba(255, 255, 255, 0.055)";
  ctx.lineWidth = 1;
  ctx.font = "10.5px JetBrains Mono, Consolas, monospace";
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
    ctx.lineWidth = 1.1;
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.setLineDash([]);
    const txt = `${label} ${price.toFixed(2)}`;
    const tw = ctx.measureText(txt).width + 10;
    const lx = W - padR - tw - 4 - offsetX;
    const ly = Math.max(padT + 12, Math.min(padT + priceH - 4, y - 4));
    ctx.fillStyle = "rgba(5, 7, 12, 0.9)";
    ctx.fillRect(lx - 4, ly - 10, tw, 13);
    ctx.fillStyle = color;
    ctx.fillText(txt, lx + 1, ly);
    ctx.restore();
  };
  if (st.plan) {
    drawHLine(st.plan.target_1, "#f43f5e", "目标1", 0);
    drawHLine(st.plan.breakeven_trigger, "#e5a93c", "保本", 92);
    drawHLine(st.plan.stop_loss, "#10b981", "止损", 0);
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
    ctx.fillStyle = isUp ? "rgba(244,63,94,0.36)" : "rgba(16,185,129,0.36)";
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
  drawMA("ma5", "#e5a93c"); drawMA("ma10", "#38bdf8"); drawMA("ma20", "#a78bfa");

  ctx.font = "11px JetBrains Mono, Consolas, monospace";
  ctx.fillStyle = "#e5a93c"; ctx.fillText("● MA5", padL + 2, 13);
  ctx.fillStyle = "#38bdf8"; ctx.fillText("● MA10", padL + 54, 13);
  ctx.fillStyle = "#a78bfa"; ctx.fillText("● MA20", padL + 112, 13);

  ctx.fillStyle = "#64748b"; ctx.font = "10px JetBrains Mono, Consolas, monospace";
  [0, Math.floor(bars.length / 2), bars.length - 1].forEach((idx) => {
    if (bars[idx]) ctx.fillText(bars[idx].date.slice(5), Math.min(W - padR - 36, padL + idx * stepX), H - 5);
  });

  if (hoverIdx >= 0 && hoverIdx < bars.length) {
    const b = bars[hoverIdx], cx = padL + hoverIdx * stepX + stepX / 2;
    ctx.save(); ctx.setLineDash([3, 3]); ctx.strokeStyle = "rgba(148,163,184,0.5)";
    ctx.beginPath(); ctx.moveTo(cx, padT); ctx.lineTo(cx, H - padB); ctx.stroke(); ctx.restore();
    $("klineHoverInfo").textContent = `${b.date} | 开 ${b.open} 高 ${b.high} 低 ${b.low} 收 ${b.close} | MA5:${b.ma5} MA20:${b.ma20}`;
  }
}

// =========================================================================
// View 1 (Default): Autonomous Self-Evolving AI Trader
// =========================================================================
async function loadAutoEvolution(silent = true) {
  try {
    const data = await apiGet("/api/evolution");
    APP.evoData = data;
    renderAutoEvoTab(data);
    if (!silent) showToast("已刷新 AI 实盘模拟仓与进化档案");
  } catch (err) {
    console.error(err);
    if (!silent) showToast("加载 AI 实盘数据失败: " + err.message);
  }
}

function drawMultiLineChart(canvasId, labels, seriesList, ySuffix = "%") {
  const canvas = $(canvasId);
  if (!canvas) return;
  const rect = canvas.parentElement.getBoundingClientRect();
  if (rect.width < 40 || rect.height < 40) return;
  const W = Math.max(300, Math.floor(rect.width - 12)), H = Math.max(180, Math.floor(rect.height - 12));
  const dpr = window.devicePixelRatio || 1;
  canvas.width = W * dpr;
  canvas.height = H * dpr;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.clearRect(0, 0, W, H);

  if (!labels.length || !seriesList.length) {
    ctx.fillStyle = "#64748b";
    ctx.font = "12.5px PingFang SC, Microsoft YaHei, sans-serif";
    ctx.fillText("净值曲线将在首个交易日收盘结算后自动绘制", 22, H / 2);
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
  minV -= span * 0.12;
  maxV += span * 0.14;

  const padL = 50, padR = 16, padT = 28, padB = 24;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const yOf = (v) => padT + ((maxV - v) / (maxV - minV)) * plotH;
  const xOf = (i) => padL + (labels.length === 1 ? plotW / 2 : (i / (labels.length - 1)) * plotW);

  ctx.strokeStyle = "rgba(255, 255, 255, 0.055)";
  ctx.lineWidth = 1;
  ctx.font = "10.5px JetBrains Mono, Consolas, monospace";
  ctx.fillStyle = "#64748b";
  for (let i = 0; i <= 4; i++) {
    const v = maxV - ((maxV - minV) * i) / 4;
    const y = yOf(v);
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(W - padR, y); ctx.stroke();
    ctx.fillText(`${v >= 0 && ySuffix === "%" ? "+" : ""}${v.toFixed(1)}${ySuffix}`, 4, y + 3);
  }

  if (minV < 0 && maxV > 0) {
    const y0 = yOf(0);
    ctx.save(); ctx.setLineDash([4, 4]); ctx.strokeStyle = "rgba(255,255,255,0.18)";
    ctx.beginPath(); ctx.moveTo(padL, y0); ctx.lineTo(W - padR, y0); ctx.stroke(); ctx.restore();
  }

  // Translucent area fill under primary series (series[0]) when >= 2 points
  if (seriesList[0] && labels.length >= 2) {
    const s0 = seriesList[0];
    const grad = ctx.createLinearGradient(0, padT, 0, padT + plotH);
    grad.addColorStop(0, s0.areaTop || "rgba(229, 169, 60, 0.22)");
    grad.addColorStop(1, "rgba(229, 169, 60, 0.0)");
    ctx.beginPath();
    s0.data.forEach((v, i) => {
      const x = xOf(i), y = yOf(v);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.lineTo(xOf(labels.length - 1), padT + plotH);
    ctx.lineTo(xOf(0), padT + plotH);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();
  }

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
      ctx.beginPath(); ctx.arc(xOf(0), yOf(s.data[0]), 4.5, 0, Math.PI * 2); ctx.fill();
    } else {
      const lastI = labels.length - 1;
      ctx.fillStyle = s.color;
      ctx.beginPath(); ctx.arc(xOf(lastI), yOf(s.data[lastI]), 3, 0, Math.PI * 2); ctx.fill();
    }

    ctx.fillStyle = s.color;
    ctx.font = "11px PingFang SC, Microsoft YaHei, sans-serif";
    ctx.fillText(`● ${s.label}`, lx, 15);
    lx += ctx.measureText(`● ${s.label}`).width + 18;
  });

  ctx.fillStyle = "#64748b";
  ctx.font = "10px JetBrains Mono, Consolas, monospace";
  const picks = labels.length <= 2 ? labels.map((_, i) => i) : [0, Math.floor(labels.length / 2), labels.length - 1];
  picks.forEach((idx) => {
    const x = xOf(idx);
    ctx.fillText(String(labels[idx]).slice(5), Math.max(padL, Math.min(W - padR - 36, x - 16)), H - 6);
  });
}

function redrawEvolutionCharts() {
  const data = APP.evoData;
  if (!data) return;
  const sp = data.sim_portfolio || {};
  const liveCurve = sp.equity_curve || [];
  const hsLivePct = liveCurve.length ? liveCurve[liveCurve.length - 1].hs300_cum_pct : 0;

  drawMultiLineChart(
    "liveCurveCanvas",
    liveCurve.map((c) => c.date),
    [
      { label: `AI 模拟仓 (${fmtPct(sp.live_cum_return_pct)})`, data: liveCurve.map((c) => c.cum_return_pct), color: "#e5a93c", width: 2.4, areaTop: "rgba(229, 169, 60, 0.22)" },
      { label: `沪深300 (${fmtPct(hsLivePct)})`, data: liveCurve.map((c) => c.hs300_cum_pct), color: "#38bdf8", width: 1.6 },
    ],
    "%"
  );

  const bt = data.backtest_summary;
  const btDrawer = $("backtestDrawer");
  if (bt && btDrawer && btDrawer.open) {
    const curves = bt.curves || [];
    drawMultiLineChart(
      "btCurveCanvas",
      curves.map((c) => c.date),
      [
        { label: `早期冠军 Gen ${bt.champion_gen} (${fmtPct(bt.champion_return_pct)})`, data: curves.map((c) => c.champion_pct), color: "#f43f5e", width: 2.1, areaTop: "rgba(244, 63, 94, 0.16)" },
        { label: `基线 Gen 1 (${fmtPct(bt.baseline_return_pct)})`, data: curves.map((c) => c.gen1_pct), color: "#e5a93c", width: 1.5, dash: [5, 3] },
        { label: `沪深300 (${fmtPct(bt.hs300_return_pct)})`, data: curves.map((c) => c.hs300_pct), color: "#38bdf8", width: 1.4 },
      ],
      "%"
    );
  }
}

function renderBillingAlerts(llmStatus) {
  const globalBox = $("globalBillingAlert");
  const statusBar = $("llmStatusBar");
  if (!llmStatus) {
    if (globalBox) globalBox.style.display = "none";
    return;
  }

  const alerts = llmStatus.billing_alerts || [];
  if (globalBox) {
    if (alerts.length) {
      globalBox.style.display = "block";
      globalBox.innerHTML = alerts.map((a) => {
        const cls = a.severity === "danger" ? "alert-danger" : "alert-warn";
        const link = a.top_up_url
          ? ` <a href="${a.top_up_url}" target="_blank" rel="noopener" style="color:var(--gold-soft);font-weight:600;text-decoration:underline;margin-left:8px;">前往充值 →</a>`
          : "";
        return `<div class="alert-chip ${cls}" style="margin-top:0;margin-bottom:6px;"><b>[${a.provider}] 额度提醒：</b>${a.message}${link}</div>`;
      }).join("");
    } else {
      globalBox.style.display = "none";
    }
  }

  if (statusBar) {
    const dotCls = alerts.some((a) => a.severity === "danger") ? "danger" : alerts.length ? "warn" : "";
    const parts = [];
    parts.push(`<span>大脑 <b style="color:var(--text-primary);">Gemini → DeepSeek</b></span>`);
    if (llmStatus.last_used) {
      const shortUsed = String(llmStatus.last_used).replace(/\[.*?\]/g, "").trim();
      parts.push(`<span>上次 <b class="mono" style="color:var(--text-primary);">${shortUsed}</b></span>`);
    }
    const bal = llmStatus.deepseek_balance;
    if (bal && bal.ok) {
      const sym = bal.symbol || "¥";
      const valCls = bal.low_balance ? "up" : "gold";
      parts.push(`<span>DeepSeek <b class="mono ${valCls}">${sym}${Number(bal.total_balance || 0).toFixed(2)}</b></span>`);
    }
    const ts = llmStatus.tushare_status || APP.cloudSnap?.tushare_status;
    if (ts && ts.configured) {
      const okCnt = (ts.unlocked || []).length;
      parts.push(`<span>Tushare <b class="down">${okCnt > 0 ? `已连(${okCnt})` : "已配置"}</b></span>`);
    }
    statusBar.innerHTML = `<span class="telemetry-dot ${dotCls}"></span>` + parts.join(`<span class="telemetry-sep">|</span>`);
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
    showToast(`已复制 ${pos.name} 券商条件单参数`);
  } catch {
    showToast("复制失败，请手动选中复制");
  }
};

function renderAutoEvoTab(data) {
  const sp = data.sim_portfolio || {};
  const st = sp.stats || {};
  const bt = data.backtest_summary || null;
  const activeGen = data.active_gen || 0;
  const gens = data.generations || [];
  const activeGenMeta = gens.find((g) => Number(g.gen_id) === Number(activeGen)) || gens[0];
  const activeMetrics = activeGenMeta?.metrics || {};

  if ($("versionBadge")) $("versionBadge").textContent = `Gen ${activeGen}`;
  if ($("treeSummaryPill")) $("treeSummaryPill").textContent = `Gen 1 → Gen ${activeGen}`;
  renderBillingAlerts(data.llm_status || APP.cloudSnap?.llm_status || null);

  // KPI 5: Prefer active generation's latest verified metrics (e.g. Gen 12 3-year BaoStock) over old 6-month summary
  const hasActiveM = activeMetrics && activeMetrics.alpha_vs_hs300_pct !== undefined;
  const vAlpha = hasActiveM ? activeMetrics.alpha_vs_hs300_pct : bt?.champion_alpha_pct;
  const vRet = hasActiveM ? activeMetrics.total_return_pct : bt?.champion_return_pct;
  const vWr = hasActiveM ? activeMetrics.win_rate_pct : bt?.champion_win_rate_pct;
  const vDd = hasActiveM ? activeMetrics.max_drawdown_pct : bt?.champion_max_dd_pct;
  const vDays = hasActiveM ? activeMetrics.test_days : bt?.test_days;
  const periodLbl = (vDays || 0) > 250 ? `3年跨牛熊 (${vDays}日) 验证` : `历史预进化 (${vDays || "--"}日)`;

  if ($("btSummaryPill")) {
    $("btSummaryPill").textContent = hasActiveM
      ? `Gen ${activeGen} 实证 ${fmtPct(vRet)} · 胜率 ${vWr}% · 回撤 ${fmtPct(vDd)}`
      : (bt ? `${bt.test_days}日 · Alpha ${fmtPct(bt.champion_alpha_pct)}` : "点击展开");
  }

  const hsLivePct = sp.equity_curve?.length ? sp.equity_curve[sp.equity_curve.length - 1].hs300_cum_pct : 0;
  const rawStyle = data.active_strategy?.style_name || "自主策略运行中";
  const shortStyle = rawStyle.replace(/\(.*?\)/g, "").trim() || rawStyle;
  $("autoEvoKpiStrip").innerHTML = `
    <div class="kpi-card kpi-card-featured">
      <div class="kpi-label">激活策略代数</div>
      <div class="kpi-val mono gold">Gen ${activeGen}</div>
      <div class="kpi-sub" title="${rawStyle}">${shortStyle}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">实盘模拟总资产</div>
      <div class="kpi-val mono ${chgClass(sp.live_cum_return_pct)}">${fmtYuan(sp.total_equity || sp.cash)}</div>
      <div class="kpi-sub">可用现金 ${fmtYuan(sp.cash)} · 起投 ¥100,000</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">实盘收益 / 沪深300</div>
      <div class="kpi-val mono" style="font-size:20px;">
        <span class="${chgClass(sp.live_cum_return_pct)}">${fmtPct(sp.live_cum_return_pct)}</span>
        <span class="flat" style="font-size:15px;"> / </span>
        <span class="${chgClass(hsLivePct)}">${fmtPct(hsLivePct)}</span>
      </div>
      <div class="kpi-sub">最大回撤 ${fmtPct(st.max_drawdown_pct)} · 上限 -15%</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">实盘胜率 / 盈亏比</div>
      <div class="kpi-val mono">${st.closed_trades ? `${st.win_rate_pct}%` : "待首单"}</div>
      <div class="kpi-sub">已平仓 ${st.closed_trades || 0} 笔 · 盈亏比 ${st.profit_factor || "--"}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">${periodLbl}</div>
      <div class="kpi-val mono up">${vAlpha !== undefined ? fmtPct(vAlpha) : "--"}</div>
      <div class="kpi-sub">${vRet !== undefined ? `${vRet >= 0 ? "+" : ""}${Number(vRet).toFixed(1)}% · 胜${vWr}% · 回撤${Number(vDd).toFixed(1)}%` : "等待验证"}</div>
    </div>
  `;

  // Graduation Readiness Strip
  const gradBox = $("graduationBar");
  const grad = data.graduation_readiness;
  if (gradBox && grad && grad.checks) {
    gradBox.style.display = "block";
    const avY = Number(st.avoided_loss_yuan || 0);
    const msY = Number(st.missed_gain_yuan || 0);
    gradBox.innerHTML = `
      <div class="grad-wrap">
        <span style="font-weight:600;font-size:13px;color:var(--text-primary);">实盘毕业评估 · <span class="gold">${String(grad.verdict || "").replace(/[🎓⏳✅🧪]/g, "").trim()}</span></span>
        <span class="mono" style="font-size:12px;color:var(--text-secondary);">空仓规避 <b class="down">${fmtYuan(avY)}</b> ｜ 踏空错失 <b class="up">${fmtYuan(msY)}</b></span>
      </div>
      <div class="grad-checks">
        ${grad.checks.map((c) => `<span class="pill ${c.passed ? "pill-down" : "pill-subtle"}" style="font-size:11px;">${c.passed ? "✓" : "○"} ${c.label}：<b class="mono">${c.current}</b></span>`).join("")}
      </div>
    `;
  } else if (gradBox) {
    gradBox.style.display = "none";
  }

  // Live portfolio header + positions & conditional order cards
  $("liveSimBadge").textContent = `起投 ${sp.start_date || "--"} · 净值 ${fmtYuan(sp.total_equity)}`;
  const lpos = sp.live_positions || [];
  const maxPosN = data.active_strategy?.max_positions || 3;
  if ($("posCountPill")) $("posCountPill").textContent = `${lpos.length} / ${maxPosN} 仓位`;

  $("simOpenPosList").innerHTML = lpos.length
    ? lpos.map((p, idx) => {
      const co = p.conditional_orders;
      const coHtml = co ? `
        <div class="co-box">
          <div class="co-head">
            <span>券商条件单指令（${co.status_note}）</span>
            <button class="btn btn-sm btn-ghost" style="padding:2px 8px;font-size:11px;" onclick="copyConditionalOrder(${idx})">复制指令</button>
          </div>
          <div class="mono" style="color:var(--text-primary);">1. ${co.stop_order?.type}：${co.stop_order?.trigger_cond} → ${co.stop_order?.entrust_price}</div>
          <div class="mono" style="color:var(--text-secondary);">2. ${co.trailing_order?.type}：${co.trailing_order?.trigger_cond}</div>
        </div>` : "";
      return `
        <div class="pos-card">
          <div class="pos-card-head">
            <div>
              <div style="display:flex;align-items:center;gap:7px;">
                <span class="clickable" style="font-size:14px;" onclick="jumpToStock('${p.symbol}')">${p.name}</span>
                <span class="mono" style="font-size:11.5px;color:var(--text-muted)">${p.code}</span>
                <span class="pill ${p.sellable_shares > 0 ? "pill-accent" : "pill-subtle"}" style="font-size:10px;padding:1px 7px;">${p.sellable_shares > 0 ? "T+1 可卖" : "今日锁定"}</span>
              </div>
              <div class="card-sub mono" style="margin-top:3px;">${p.buy_date} · ${p.shares}股 · 成本 ${p.avg_cost} → 现 ${p.current_price}</div>
            </div>
            <div class="mono" style="text-align:right;">
              <div class="${chgClass(p.pnl_pct)}" style="font-weight:700;font-size:14px;">${fmtPct(p.pnl_pct)}</div>
              <div class="card-sub">${p.pnl_yuan >= 0 ? "+" : ""}${fmtYuan(p.pnl_yuan)}</div>
            </div>
          </div>
          ${coHtml}
        </div>`;
    }).join("")
    : `
      <div class="empty-state">
        <div class="empty-state-title">当前 100% 空仓待命 · ${fmtYuan(sp.cash || 100000)}</div>
        <div class="empty-state-desc">
          系统仅扫描纯沪深主板 (<span class="mono">60/00</span>) 低波高胜率标的，严格按 <span class="mono">万1.5不免五 · 3×33% · 同业互斥</span> 自动执行并在建仓后同步生成券商条件单指令。
        </div>
        <div class="schedule-row">
          <span class="pill pill-subtle mono">09:40 早盘风控</span>
          <span class="pill pill-subtle mono">10:30 / 13:30 盘中哨兵</span>
          <span class="pill pill-gold mono">14:10 尾盘建仓</span>
          <span class="pill pill-subtle mono">15:20 收盘进化</span>
        </div>
      </div>`;

  // Backtest Drawer table & badge
  if (bt) {
    $("btBadge").textContent = `${bt.test_start} ~ ${bt.test_end} (${bt.test_days}日 · ${bt.universe_size}股)`;
    $("btGenTableBody").innerHTML = (bt.generations_table || []).map((g) => `
      <tr onclick="openGenFromTable(${g.gen_id})" style="cursor:pointer;">
        <td class="mono" style="font-weight:600;">Gen ${g.gen_id}</td>
        <td>${g.style_name}</td>
        <td class="mono ${chgClass(g.total_return_pct)}">${fmtPct(g.total_return_pct)}</td>
        <td class="mono ${chgClass(g.alpha_vs_hs300_pct)}" style="font-weight:600;">${fmtPct(g.alpha_vs_hs300_pct)}</td>
        <td class="mono">${g.win_rate_pct}% / ${g.profit_factor}</td>
        <td class="mono down">${fmtPct(g.max_drawdown_pct)}</td>
        <td>${g.kept ? `<span class="pill pill-gold" style="padding:1px 7px;font-size:10px;">晋升</span>` : `<span class="pill pill-subtle" style="padding:1px 7px;font-size:10px;">归档</span>`}</td>
      </tr>`).join("");
  }

  // Executed trades
  $("simFeesBadge").textContent = `累计费用 ${fmtYuan(st.total_fees || 0)}`;
  const trades = sp.trades || [];
  $("simTradesBody").innerHTML = trades.length
    ? trades.map((t) => `
      <tr>
        <td class="mono" style="font-size:11.5px;">${t.date}<br/><span class="gold">Gen ${t.gen_id}</span></td>
        <td><span class="pill ${t.side === "BUY" ? "pill-up" : "pill-down"}" style="font-size:10.5px;">${t.side === "BUY" ? "买入" : "卖出"}</span></td>
        <td><span class="clickable" onclick="jumpToStock('${t.symbol || ""}')">${t.name}</span> <span class="mono" style="font-size:11px;color:var(--text-muted)">${t.code}</span></td>
        <td class="mono">${t.price} × ${t.shares}股</td>
        <td class="mono">${fmtYuan(t.fee_total)}</td>
        <td class="mono ${t.side === "SELL" ? chgClass(t.realized_pnl) : "flat"}">${t.side === "SELL" ? `${fmtYuan(t.realized_pnl)} (${fmtPct(t.realized_pct)})` : "--"}</td>
        <td style="font-size:12px;color:var(--text-secondary);max-width:220px;">${t.reason || ""}</td>
      </tr>`).join("")
    : `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:26px;">暂无实盘成交记录，将在交易日尾盘满足 Gen ${activeGen} 门槛时自动触发。</td></tr>`;

  // Shadow watch
  $("shadowStatsBadge").textContent = `避险 ${st.avoided_drop_hits || 0} / 踏空 ${st.missed_rally_hits || 0}`;
  const sw = sp.shadow_watch || [];
  $("shadowList").innerHTML = sw.length
    ? sw.map((x) => `
      <div class="patch-card">
        <div style="display:flex;justify-content:space-between;align-items:center;font-size:11px;color:var(--text-muted);">
          <span class="mono">${x.date}</span>
          <span class="pill ${x.verdict === "AVOIDED_DROP" ? "pill-down" : x.verdict === "MISSED_RALLY" ? "pill-up" : "pill-gold"}" style="padding:1px 7px;font-size:10px;">
            ${x.evaluated ? (x.verdict === "AVOIDED_DROP" ? "避险成功" : x.verdict === "MISSED_RALLY" ? "踏空预警" : "震荡中性") : "待次日复核"}
          </span>
        </div>
        <div style="font-size:12px;color:var(--text-secondary);margin-top:5px;">${x.evaluated ? x.detail : x.reason}</div>
      </div>`).join("")
    : `<div class="card-sub" style="padding:16px;">暂无影子空仓记录。每次空仓时自动记录前排候选，次日收盘核验避险或踏空。</div>`;

  // Evolution Tree Timeline inside Collapsible Drawer
  $("genTimeline").innerHTML = gens.map((g) => {
    const isAct = Number(g.gen_id) === Number(activeGen);
    const isSel = Number(g.gen_id) === Number(APP.selectedGenId || activeGen);
    const m = g.metrics || {};
    return `
      <div class="gen-item ${isSel ? "active" : ""}" onclick="selectGeneration(${g.gen_id})">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
          <b class="mono gold">Gen ${g.gen_id}</b>
          <div style="display:flex;gap:4px;">
            ${isAct ? `<span class="pill pill-gold" style="padding:1px 6px;font-size:10px;">激活</span>` : ""}
            <span class="pill ${g.source === "live" ? "pill-up" : "pill-subtle"}" style="padding:1px 6px;font-size:10px;">${g.source === "live" ? "实盘" : "预进化"}</span>
          </div>
        </div>
        <div style="font-size:12px;font-weight:600;margin-top:4px;color:var(--text-primary);">${g.style_name || ""}</div>
        <div class="mono" style="font-size:11px;color:var(--text-muted);margin-top:3px;">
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
    sel.innerHTML = journals.map((j) => `<option value="${j.date}">${j.date} (${(j.size_bytes / 1024).toFixed(1)} KB)</option>`).join("");
    const pickDate = journals.some((j) => j.date === curVal) ? curVal : journals[0].date;
    sel.value = pickDate;
    loadJournalContent(pickDate);
  } else {
    sel.innerHTML = `<option value="">暂无日记</option>`;
    $("journalViewer").textContent = "尚未生成每日自主复盘日记，交易日 15:20 收盘复盘后自动归档。";
  }

  setTimeout(() => redrawEvolutionCharts(), 35);
}

window.openGenFromTable = function (genId) {
  const drawer = $("promptTreeDrawer");
  if (drawer) drawer.open = true;
  selectGeneration(genId);
};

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
        <span><b class="gold mono">Gen ${meta.gen_id}</b> · <b>${meta.style_name || ""}</b></span>
        <span class="mono" style="font-size:11px;color:var(--text-muted);">${meta.created_at || ""} · ${meta.kept ? "已晋升" : "已归档"}</span>
      </div>
      <div style="font-size:12px;color:var(--text-secondary);margin-top:4px;">${meta.summary || ""}</div>
    `;
    $("genPromptViewer").textContent = res.prompt || "";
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

    const lessons = (meta.lessons || []).map((l, i) => `<div class="patch-card"><b class="gold">要点 ${i + 1}：</b>${l}</div>`).join("");
    const muts = (meta.mutations || []).map((m) => `<div class="card-sub mono" style="margin-bottom:4px;">• ${m}</div>`).join("");
    $("genLessonsViewer").innerHTML = `
      <div style="margin-bottom:10px;"><div class="metric-label" style="margin-bottom:6px;">参数改动</div>${muts || "<div class='card-sub'>无</div>"}</div>
      <div><div class="metric-label" style="margin-bottom:6px;">经验沉淀</div>${lessons || "<div class='card-sub'>无</div>"}</div>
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
// Global Search & Events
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
        dd.innerHTML = items.map((x) => `<div class="search-item" onclick="selectSearchItem('${x.symbol}')"><span><b>${x.name}</b> <span class="mono" style="color:var(--text-muted);font-size:11.5px;">${x.code}</span></span><span class="pill pill-subtle" style="font-size:10px;">${x.symbol.slice(0, 2).toUpperCase()}</span></div>`).join("");
        dd.classList.add("open");
      } catch { dd.classList.remove("open"); }
    }, 180);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { dd.classList.remove("open"); if (input.value.trim()) jumpToStock(input.value.trim()); }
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
  document.querySelectorAll(".nav-tab").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));

  document.querySelectorAll("#marketSubTabs .sub-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#marketSubTabs .sub-tab").forEach((b) => b.classList.remove("active"));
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
      showToast("已刷新云端快照与实时盘口");
    } else {
      await Promise.all([loadAutoEvolution(true), loadOverview(true), loadDailyFunnel(true)]);
      showToast("全市场与模拟仓已刷新");
    }
  });

  $("autoRefreshBtn")?.addEventListener("click", () => {
    APP.autoRefresh = !APP.autoRefresh;
    $("autoRefreshBtn").innerHTML = APP.autoRefresh
      ? `<span id="refreshCountdown" class="mono">${APP.countdown}s</span>`
      : `<span class="mono">暂停</span>`;
  });

  $("rescanRadarBtn")?.addEventListener("click", () => loadDailyFunnel(false));
  $("stockAnalyzeBtn")?.addEventListener("click", () => loadStockAnalysis($("stockDirectInput").value));
  $("stockDirectInput")?.addEventListener("keydown", (e) => { if (e.key === "Enter") loadStockAnalysis($("stockDirectInput").value); });

  const canvas = $("klineCanvas");
  if (canvas) {
    canvas.addEventListener("mousemove", (e) => {
      const st = APP.klineState;
      if (!st || !st.bars || !st.bars.length) return;
      const rect = canvas.getBoundingClientRect();
      const idx = Math.floor(((e.clientX - rect.left - 10) / Math.max(1, rect.width - 70)) * st.bars.length);
      if (idx >= 0 && idx < st.bars.length) drawKlineCanvas(idx);
    });
    canvas.addEventListener("mouseleave", () => drawKlineCanvas(-1));
  }

  window.addEventListener("resize", () => {
    if (APP.currentStock) drawKlineCanvas(-1);
    if (APP.evoData) redrawEvolutionCharts();
  });

  $("backtestDrawer")?.addEventListener("toggle", () => {
    if ($("backtestDrawer").open) setTimeout(() => redrawEvolutionCharts(), 30);
  });

  if (APP.isCloudStatic) {
    if ($("syncCloudEvoBtn")) $("syncCloudEvoBtn").style.display = "none";
    if ($("rollbackGenBtn")) $("rollbackGenBtn").style.display = "none";
  }

  $("syncCloudEvoBtn")?.addEventListener("click", async () => {
    const btn = $("syncCloudEvoBtn");
    btn.disabled = true;
    btn.textContent = "同步中...";
    try {
      const res = await apiPost("/api/sync-cloud", {});
      if (res.ok) {
        await loadAutoEvolution(true);
        showToast(`云端同步完成 · 最新 Gen ${res.active_gen} (${res.synced_count} 文件)`);
      } else {
        showToast("同步异常: " + (res.errors || []).slice(0, 2).join("; "));
      }
    } catch (err) {
      showToast("同步失败: " + err.message);
    } finally {
      btn.disabled = false;
      btn.innerHTML = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg><span>同步云端</span>`;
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
      showToast(`已复制 Gen ${APP.selectedGenId} 提示词全文`);
    } catch {
      showToast("复制失败，请手动选中复制");
    }
  });

  $("rollbackGenBtn")?.addEventListener("click", async () => {
    if (!APP.selectedGenId) return;
    try {
      await apiPost("/api/evolution/rollback", { gen: APP.selectedGenId });
      showToast(`已回滚激活至 Gen ${APP.selectedGenId}`);
      loadAutoEvolution(true);
    } catch (err) {
      showToast("回滚失败: " + err.message);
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
    renderBillingAlerts(APP.cloudSnap?.llm_status || null);
    refreshCloudBrowserLiveTicks();
  }
});

/* Ethena Pay on Avalanche. No framework; uPlot for charts. All dates are UTC days. */
(function () {
  'use strict';
  const D = {}, charts = new Map(), S = { range: 90, grain: 'd', markers: true, cohort: 'any' };
  const Q = new URLSearchParams(location.search);
  const $ = (s, r = document) => r.querySelector(s);
  const DAY = 86400;
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const tsOf = d => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10)) / 1000;
  const dOf = t => new Date(t * 1000).toISOString().slice(0, 10);
  const addDays = (d, n) => dOf(tsOf(d) + n * DAY);
  const nice = d => `${MON[+d.slice(5, 7) - 1]} ${+d.slice(8, 10)}`;
  const mon = m => `${MON[+m.slice(5, 7) - 1]} ${m.slice(0, 4)}`;
  const int = new Intl.NumberFormat('en', { maximumFractionDigits: 0 });
  function usd(v) {
    if (v == null) return 'n/a';
    const a = Math.abs(v);
    return a >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : a >= 1e4 ? `$${(v / 1e3).toFixed(1)}K` : `$${int.format(v)}`;
  }
  const FMT = { usd, pct: v => v == null ? 'n/a' : `${v.toFixed(1)}%`, count: v => v == null ? 'n/a' : int.format(v) };
  const axisFmt = {
    usd: v => v >= 1e6 ? `$${+(v / 1e6).toFixed(2)}M` : v >= 1e3 ? `$${+(v / 1e3).toFixed(1)}K` : `$${v}`,
    pct: v => `${v}%`, count: v => v >= 1e3 ? `${+(v / 1e3).toFixed(2)}K` : v,
  };

  // ---------------------------------------------------------------- chart specs
  // agg is how days become a week: sum for flows, last for levels and 30-day measures, mean for daily distinct counts.
  const GROUPS = [['none', 'No card payment', '--still1'], ['lt5', 'Under 5%', '--still2'], ['b5_25', '5% to 25%', '--use1'],
    ['b25_100', '25% to 100%', '--use2'], ['gt100', 'Over 100%', '--use3']];
  const groupSeries = p => GROUPS.map(([k, label, c]) => ({ k: p + k, label, c, agg: 'last' }));
  const SPECS = {
    balance: { title: 'Balances in accounts', unit: 'usd', type: 'stack', tall: true, total: true,
      series: [{ k: 'usde', label: 'USDe, ready to spend', c: '--usde', agg: 'last' }, { k: 'earn', label: 'Earn vault', c: '--earn', agg: 'last' }],
      note: 'End of each UTC day. USDe at $1, Earn shares at the vault share price of that day.' },
    net: { title: 'Card spending, net of refunds', unit: 'usd', type: 'bar', tall: true,
      series: [{ k: 'net', label: 'Net spending', c: '--spend', agg: 'sum' }], line: { k: 'net7avg', label: '7-day average', c: '--text' },
      note: 'Card payments made that day minus USDe sent back that day. Payment dates, not settlement dates.' },
    ratio: { title: '30-day spending as a share of balance', unit: 'pct', series: [{ k: 'ratio', label: 'Spending / average balance', c: '--spend', agg: 'last' }],
      note: 'Net spending of the last 30 days divided by the average daily balance of the same 30 days. Starts once 30 full days exist.' },
    payers: { title: 'Accounts that paid by card', unit: 'count', type: 'bar', series: [{ k: 'payers', label: 'Accounts per day', c: '--spend', agg: 'mean' }],
      note: 'Distinct accounts with at least one card payment that day. The weekly view shows the average day, because adding days would count the same account several times.' },
    acc_groups: { title: 'Accounts, by share of own balance spent', unit: 'pct', type: 'stack', max: 100, groups: true, series: groupSeries('acc_'),
      note: 'Percent of accounts holding $1 or more. Net card spending in the trailing 30 days divided by the balance at the end of the day. Days with a group under 10 accounts are left empty.' },
    money_groups: { title: 'Money, by share of own balance spent', unit: 'pct', type: 'stack', max: 100, groups: true, series: groupSeries('money_'),
      note: 'The same groups, weighted by the money they hold.' },
    conc_bal: { title: 'Share of balances held by the largest accounts', unit: 'pct', max: 100,
      series: [{ k: 'bal_top100', label: 'Top 100', c: '--usde', agg: 'last' }, { k: 'bal_top1pct', label: 'Top 1%', c: '--earn', agg: 'last' }, { k: 'bal_top10', label: 'Top 10', c: '--purple', agg: 'last' }],
      note: 'Among accounts holding $1 or more. Shown once there are 200 such accounts, 1,000 for the top 1%. The top 100 becomes a smaller part of all accounts as their number grows.' },
    conc_spend: { title: 'Share of 30-day spending by the largest spenders', unit: 'pct', max: 100,
      series: [{ k: 'spend_top100', label: 'Top 100', c: '--usde', agg: 'last' }, { k: 'spend_top1pct', label: 'Top 1%', c: '--earn', agg: 'last' }, { k: 'spend_top10', label: 'Top 10', c: '--purple', agg: 'last' }],
      note: 'Among accounts that paid by card in the trailing 30 days, by net spending. Same scale as the chart beside it.' },
  };
  const CURVE = { title: 'Paid again, week by week after the first payment', unit: 'pct', max: 100, series: [],
    note: 'Each group is followed at the same age. A week is shown only when every account in the group has completed it. Accounts that first paid inside an official promotion window form their own group and are not in the line of that month.' };

  function load(n) {
    return fetch(`data/${n}.json`, { cache: 'no-cache' }).then(r => { if (!r.ok) throw new Error(`${n}: HTTP ${r.status}`); return r.json(); }).then(j => (D[n] = j));
  }
  function col(k) { const c = D.daily[k]; if (!c) throw new Error(`column '${k}' is missing in daily.json`); return c; }

  // ISO weeks (Monday to Sunday), complete weeks only.
  function weekly(dates, v, how) {
    const w = new Map(), x = [], y = [];
    dates.forEach((d, i) => { const m = addDays(d, -((new Date(tsOf(d) * 1000).getUTCDay() + 6) % 7)); if (!w.has(m)) w.set(m, []); w.get(m).push(v[i]); });
    for (const [k, a] of w) {
      if (a.length < 7) continue;
      x.push(k);
      y.push(how === 'last' ? a[6] : a.some(z => z == null) ? null : a.reduce((p, q) => p + q, 0) / (how === 'mean' ? 7 : 1));
    }
    return { x, y };
  }
  function frame(spec) {
    const dates = D.daily.dates, wk = S.grain === 'w', all = spec.series.concat(spec.line && !wk ? [spec.line] : []);
    let x = dates, ys = all.map(s => col(s.k));
    if (wk) { const r = all.map(s => weekly(dates, col(s.k), s.agg)); x = r[0].x; ys = r.map(z => z.y); }
    const from = S.range ? addDays(dates[dates.length - 1], -(S.range - 1) - (wk ? 6 : 0)) : x[0];
    let i0 = x.findIndex(d => d >= from); if (i0 < 0) i0 = x.length;
    while (i0 < x.length && ys.every(y => y[i0] == null)) i0++;
    return { x: x.slice(i0), ys: ys.map(y => y.slice(i0)), all };
  }

  // ---------------------------------------------------------------- drawing
  function evPlugin() {
    return { hooks: { drawClear: u => {
      if (!S.markers || !D.events) return;
      const ctx = u.ctx, b = u.bbox, r = devicePixelRatio || 1; ctx.save();
      D.events.events.forEach((e, i) => {
        const a = u.valToPos(tsOf(e.date) - (e.end ? DAY / 2 : 0), 'x', true), z = e.end ? u.valToPos(tsOf(e.end) + DAY / 2, 'x', true) : a;
        if (z < b.left || a > b.left + b.width) return;
        const x0 = Math.max(a, b.left), x1 = Math.min(z, b.left + b.width);
        if (e.end) { ctx.fillStyle = css('--grid'); ctx.fillRect(x0, b.top, Math.max(x1 - x0, 2 * r), b.height); }
        ctx.strokeStyle = css('--muted'); ctx.globalAlpha = 0.6; ctx.setLineDash([3 * r, 3 * r]); ctx.lineWidth = r;
        ctx.beginPath(); ctx.moveTo(x0, b.top); ctx.lineTo(x0, b.top + b.height); ctx.stroke(); ctx.globalAlpha = 1; ctx.setLineDash([]);
        ctx.fillStyle = css('--muted'); ctx.font = `600 ${11 * r}px ui-monospace,Consolas,monospace`; ctx.textAlign = 'center';
        ctx.fillText(String(i + 1), x0, b.top - 4 * r);
      });
      ctx.restore();
    } } };
  }
  function eventsOn(d) {
    if (!S.markers || !D.events || typeof d !== 'string') return [];
    const to = S.grain === 'w' ? addDays(d, 6) : d;
    return D.events.events.filter(e => to >= e.date && d <= (e.end || e.date));
  }
  function tipPlugin(spec, f, label) {
    let t;
    return { hooks: {
      init: u => {
        t = document.createElement('div'); t.className = 'tip'; t.hidden = true; u.over.appendChild(t);
        u.over.addEventListener('mouseleave', () => { t.hidden = true; });
      },
      setCursor: u => {
        const i = u.cursor.idx;
        if (i == null || u.cursor.left < 0 || f.ys.every(y => y[i] == null)) { t.hidden = true; return; }
        const rows = f.all.map((s, j) => `<div><span style="--c:var(${s.c})">${esc(s.label)}</span><b>${FMT[spec.unit](f.ys[j][i])}</b></div>`);
        if (spec.type === 'stack') rows.reverse();
        if (spec.total) rows.push(`<div><span>Total</span><b>${FMT[spec.unit](f.ys.reduce((a, y) => a + (y[i] || 0), 0))}</b></div>`);
        t.innerHTML = `<em>${label(f.x[i])}</em>${rows.join('')}${eventsOn(f.x[i]).map(e => `<em>${esc(e.name)}</em>`).join('')}`;
        t.hidden = false;
        const left = u.cursor.left, w = t.offsetWidth;
        t.style.left = (left + 16 + w > u.over.clientWidth ? Math.max(0, left - w - 16) : left + 16) + 'px';
      },
    } };
  }
  const xTicks = (u, sp, ai, space, incr) => sp.map(t => {
    const d = new Date(t * 1000);
    return incr < 28 * DAY ? `${MON[d.getUTCMonth()]} ${d.getUTCDate()}` : d.getUTCMonth() ? MON[d.getUTCMonth()] : String(d.getUTCFullYear());
  });

  function plot(el, spec, f, x, xOpt, label, height) {
    const stack = spec.type === 'stack', muted = css('--muted'), panel = css('--panel'), acc = x.map(() => 0);
    const ys = stack ? f.ys.map(y => y.map((v, i) => v == null ? null : (acc[i] += v))) : f.ys;
    const bars = uPlot.paths.bars({ size: [0.78, 28], radius: 0.12 });
    const ser = f.all.map((s, j) => {
      const c = css(s.c);
      if (stack) return { stroke: panel, width: 1.5, fill: c, points: { show: false } };
      if (spec.type === 'bar' && j < spec.series.length) return { stroke: c, fill: c, width: 0, paths: bars, points: { show: false } };
      return { stroke: c, width: 2, points: { show: f.x.length < 12, size: 7, fill: c }, spanGaps: false };
    });
    const order = f.all.map((_, i) => i); if (stack) order.reverse();
    const ax = { stroke: muted, font: '12px ui-monospace,Consolas,monospace', ticks: { show: false } };
    return new uPlot({
      width: el.clientWidth || 600, height, legend: { show: false }, padding: [16, 24, 0, 0],
      tzDate: t => uPlot.tzDate(new Date(t * 1000), 'Etc/UTC'),
      cursor: { drag: { x: false, y: false }, y: false, points: { size: 6 }, sync: xOpt.sync ? { key: 'days' } : undefined },
      scales: { x: xOpt.scale, y: { range: (_, a, b) => [Math.min(0, a || 0), spec.max || (b || 1) * 1.06] } },
      axes: [{ ...ax, grid: { show: false }, size: 32, values: xOpt.values, ...(xOpt.splits ? { splits: xOpt.splits } : {}) },
        { ...ax, grid: { stroke: css('--grid'), width: 1 }, size: 58, values: (_, v) => v.map(axisFmt[spec.unit]) }],
      series: [{}, ...order.map(i => ser[i])],
      plugins: xOpt.sync ? [evPlugin(), tipPlugin(spec, f, label)] : [tipPlugin(spec, f, label)],
    }, [x, ...order.map(i => ys[i])], el);
  }
  const H = spec => (window.innerWidth < 560 ? 210 : spec.tall ? 260 : 240);
  const failed = (el, id, e) => { console.error(id, e); el.innerHTML = '<p class="err chart-error">This chart could not be drawn. The others are not affected.</p>'; };

  function render(id) {
    const r = charts.get(id), { spec, card } = r, el = $('.plot', card);
    try {
      if (r.u) { r.u.destroy(); r.u = null; }
      const f = r.f = frame(spec), wk = S.grain === 'w';
      el.innerHTML = '';
      if (!f.x.length) { el.innerHTML = '<p class="note">No data in this range.</p>'; $('.latest', card).innerHTML = ''; return; }
      const pad = (wk ? 5 : 0.7) * DAY, n = f.x.length - 1, u = FMT[spec.unit];
      r.u = plot(el, spec, f, f.x.map(tsOf), { sync: true, scale: { time: true, range: (_, a, b) => [a - pad, b + pad] }, values: xTicks },
        d => (wk ? 'Week of ' : '') + `${nice(d)}, ${d.slice(0, 4)}`, H(spec));
      if (spec.line) $('.legend', card).hidden = wk;
      const lead = spec.groups ? 100 - f.ys[0][n] - f.ys[1][n] : spec.total ? f.ys.reduce((a, y) => a + (y[n] || 0), 0) : f.ys[0][n];
      $('.latest', card).innerHTML = `<b>${u(lead)}</b><span>${spec.groups ? 'spent 5% or more, ' : spec.series.length > 1 && !spec.total ? esc(spec.series[0].label) + ', ' : ''}${wk ? 'week of ' : ''}${nice(f.x[n])}</span>`;
      el.setAttribute('role', 'img');
      el.setAttribute('aria-label', `${spec.title}, ${f.x[0]} to ${f.x[n]}. Latest: ${f.all.map((s, i) => `${s.label} ${u(f.ys[i][n])}`).join(', ')}`);
    } catch (e) { failed(el, id, e); }
  }
  const legend = a => `<div class="legend"${a.length < 2 ? ' hidden' : ''}>${a.map(s => `<span style="--c:var(${s.c})">${esc(s.label)}</span>`).join('')}</div>`;
  function shell(el, id, spec) {
    el.className = 'card'; el.id = 'c-' + id;
    el.innerHTML = `<div class="head"><div><h3>${spec.title}</h3><div class="unit">${{ usd: 'US dollars', pct: 'Percent', count: 'Accounts' }[spec.unit]}</div></div><div class="latest"></div></div>
      <div class="plot"></div>${legend(spec.series.concat(spec.line || []))}
      <div class="tools"><details><summary>How this is measured</summary><p>${spec.note}</p></details><button class="csv" type="button" aria-label="Download ${spec.title} as CSV">CSV</button></div>`;
    $('.csv', el).addEventListener('click', () => csv(id));
    charts.set(id, { spec, card: el });
  }
  function csv(id) {
    const f = charts.get(id).f, head = [id === 'curves' ? 'week' : 'date_utc', ...f.all.map(s => s.label.replace(/,/g, ''))];
    const rows = [head].concat(f.x.map((d, i) => [d, ...f.ys.map(y => y[i] ?? '')])), a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([rows.map(r => r.join(',')).join('\n')], { type: 'text/csv' }));
    a.download = `ethena-pay-${id}-${S.grain === 'w' ? 'weekly' : 'daily'}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const renderAll = () => { charts.forEach((r, id) => { if (r.spec !== CURVE) render(id); }); events(); };

  // ---------------------------------------------------------------- blocks
  const sgn = (v, u) => v == null ? 'n/a' : `${v > 0 ? '+' : ''}${v.toFixed(1)}${u}`;
  function answer() {
    const s = D.summary, k = s.kpis;
    $('#h-answer').textContent = s.headline;
    $('#findings').innerHTML = s.findings.map(f => `<li>${esc(f.text)}</li>`).join('');
    const seg = (c, v, t) => `<span class="${c}" style="flex:${v} 1 0"><b>${Math.round(v)}%</b>${v > 16 ? t : ''}</span>`;
    const bar = (who, note, still) => `<div class="row"><div class="who"><b>${who}</b><span>${note}</span></div>
      <div class="bar" role="img" aria-label="${who}: ${Math.round(100 - still)}% spends, ${Math.round(still)}% sits still">${seg('a', 100 - still, 'Spends')}${seg('s', still, 'Sits still')}</div></div>`;
    $('#split').innerHTML = bar('Accounts', `${int.format(s.funnel.funded)} with $1 or more`, k.parked_accounts.value) + bar('Money', `${usd(k.balance.value)} in total`, k.parked_money.value);
    const c = [
      ['Balances', usd(k.balance.value), `<i>${sgn(k.balance.chg7, '%')}</i> in 7 days<br><i>${sgn(k.balance.chg30, '%')}</i> in 30 days`],
      ['Net card spending, 30 days', usd(k.net.value), `<i>${sgn(k.net.chg30, '%')}</i> vs previous 30 days<br>7 days: <i>${usd(k.net.value7)}</i>, <i>${sgn(k.net.chg7, '%')}</i>`],
      ['Accounts that paid, 30 days', int.format(k.payers.value), `<i>${sgn(k.payers.chg30, '%')}</i> vs previous 30 days<br>7 days: <i>${int.format(k.payers.value7)}</i>, <i>${sgn(k.payers.chg7, '%')}</i>`],
      ['Share of balances in Earn', FMT.pct(k.earn_share.value), `<i>${sgn(k.earn_share.pp7, ' pts')}</i> in 7 days<br><i>${sgn(k.earn_share.pp30, ' pts')}</i> in 30 days`],
    ];
    $('#kpis').innerHTML = c.map(([t, v, p]) => `<div class="kpi"><h2>${t}</h2><div class="v">${v}</div><p>${p}</p></div>`).join('');
    $('#through').textContent = s.last_complete_day;
  }
  function health(h) {
    const el = $('#health'), day = D.summary.last_complete_day, late = Math.floor(Date.now() / 1000 / DAY) - tsOf(day) / DAY > 2;
    const ok = h && h.status === 'ok' && !late;
    el.className = 'pill ' + (ok ? 'ok' : 'bad');
    el.innerHTML = ok ? '<span class="long">All hard checks passed</span><span class="short">Checked</span>' : 'Stale data';
    if (ok) return;
    $('#stale').hidden = false;
    $('#stale').textContent = `This page shows the last data that passed every check, through ${day}. The newest refresh did not complete or did not pass.`;
  }
  function events() {
    const f = charts.get('balance').f, x = f ? f.x : [], a = x[0], z = x.length ? addDays(x[x.length - 1], S.grain === 'w' ? 6 : 0) : '';
    $('#events').innerHTML = !S.markers ? '' : D.events.events.map((e, i) => (e.end || e.date) < a || e.date > z ? ''
      : `<li><b>${i + 1}</b><a href="${esc(e.source)}" rel="noopener">${esc(e.name)}</a>, ${nice(e.date)}${e.end ? ' to ' + nice(e.end) : ''}</li>`).join('');
  }
  const table = (cap, head, rows, note, cls) => `<table class="${cls || ''}"><caption>${cap}</caption><thead><tr>${head.map(h => `<th scope="col">${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r => `<tr>${r.join('')}</tr>`).join('')}</tbody></table>${note ? `<p class="note">${note}</p>` : ''}`;
  const td = (v, c) => `<td${c ? ` class="${c}"` : ''}>${v}</td>`, sofar = p => p ? '<span class="sofar">so far</span>' : '';
  const meter = (v, c) => `${v == null ? 'n/a' : v.toFixed(1) + '%'}<span class="meter" style="--c:var(${c})"><i style="width:${v || 0}%"></i></span>`;
  function tables() {
    const s = D.summary, m = D.monthly.months, r = D.retention;
    $('#months').innerHTML = table('By month', ['Month', 'Card payments', 'Paid', 'Sent back', 'Net spending', 'Paying accounts', 'Settled on chain', 'DefiLlama'],
      m.slice().reverse().map(x => [td((x.month === x.month_end ? mon(x.month) : `${mon(x.month)} to ${mon(x.month_end)}`) + sofar(x.partial)), td(int.format(x.payments)),
        td(usd(x.gross)), td(usd(x.refunds)), td(usd(x.net)), td(int.format(x.payers)), td(usd(x.settled)), td(usd(x.llama))]),
      'Settled is what the card issuer was paid, about two to three days after the payments. DefiLlama is higher in November 2026 because it repeats the November 26 value on November 27.');
    const b = s.behaviour;
    $('#behaviour').innerHTML = b ? table('Savers, spenders and both', ['Group', 'Accounts', 'Share of money'],
      b.map(x => [td(esc(x.name), 'wrapcell'), td(int.format(x.accounts)), td(meter(x.balance_pct, '--still2'))]), `On ${s.last_complete_day}. "Hold money" means $1 or more.`)
      : '<p class="note">Not shown today: a group is smaller than 10 accounts.</p>';
    const f = s.funnel, st = [['Accounts created', f.created], ['Ever received USDe or Earn shares', f.received], ['Ever paid by card', f.paid_ever], ['Hold $1 or more now', f.funded], ['Paid by card in 30 days', f.paid_30d]];
    $('#funnel').innerHTML = `<h3>From created to used</h3><ol class="steps">${st.map(([t, v]) => `<li><span>${t}</span><b>${int.format(v)}</b><i style="width:${Math.max(1, 100 * v / f.created)}%"></i></li>`).join('')}</ol>
      <p class="note">Created accounts are not users. Most have never held money.</p>`;
    cohorts();
    const F4 = [['one', '1 payment', '--still2'], ['p2_4', '2 to 4', '--use1'], ['p5_19', '5 to 19', '--use2'], ['p20', '20 or more', '--use3']];
    $('#frequency').innerHTML = table('How often paying accounts pay in a month', ['Month', 'Paying accounts', '<span class="l">Split by number of payments</span>', '1 payment', '20 or more', 'On 5 or more days'],
      r.frequency.slice().reverse().map(x => [td(mon(x.month) + sofar(x.partial)), td(int.format(x.payers)),
        td(`<div class="stackbar" role="img" aria-label="${F4.map(([k, t]) => `${t}: ${x[k]}%`).join(', ')}">${F4.map(([k, t, c]) => `<i title="${t}: ${x[k]}%" style="flex:${x[k]} 1 0;background:var(${c})"></i>`).join('')}</div>`, 'sb'),
        td(FMT.pct(x.one)), td(FMT.pct(x.p20)), td(FMT.pct(x.days5))])) + legend(F4.map(([, label, c]) => ({ label, c })));
  }
  function cohorts() {
    const co = D.retention.cohorts, ms = [...new Set(co.flatMap(c => c.cells.map(x => x.month)))].sort();
    const part = new Set(co.flatMap(c => c.cells.filter(x => x.partial).map(x => x.month)));
    const cell = (c, m) => {
      const x = c.cells.find(y => y.month === m); if (!x) return td('', 'c');
      const v = x[S.cohort];
      return td(v == null ? '<span title="Fewer than 10 accounts on one side">small</span>' : `<span style="background:color-mix(in srgb,var(--accent) ${Math.round(v * 0.55)}%,var(--panel2))">${v.toFixed(0)}%</span>`, 'c');
    };
    $('#cohorts').innerHTML = `<div class="seg" role="radiogroup" aria-label="Retention measure" id="cohort-mode"><button type="button" role="radio" data-v="any">Paid at all</button><button type="button" role="radio" data-v="days5">On 5 or more days</button></div>`
      + table(S.cohort === 'any' ? 'Share of each group that paid in the month' : 'Share of each group that paid on 5 or more days in the month',
        ['First paid', 'Accounts', ...ms.map(m => MON[+m.slice(5, 7) - 1] + sofar(part.has(m)))],
        co.map(c => [td((c.cohort === '2026-08' ? 'Before Sep 2026' : mon(c.cohort)) + sofar(c.partial)), td(int.format(c.size), 'c'), ...ms.map(m => cell(c, m))]),
        'The current month is still open, so its shares are incomplete. Do not compare it with full months.', 'heat');
    seg('cohort-mode', 'cohort', String, cohorts);
  }
  function curves() {
    const cs = D.retention.curves, el = $('#c-curves'), months = cs.filter(c => c.kind === 'month').slice(-3), pal = ['--earn', '--usde', '--purple'];
    const name = c => `${c.kind === 'month' ? mon(c.group) : c.group} (${int.format(c.size)})`;
    const show = months.map((c, i) => ({ c, s: { label: name(c), c: pal[i] } })).concat(cs.filter(c => c.kind !== 'month').slice(-1).map(c => ({ c, s: { label: name(c), c: '--spend' } })));
    const old = charts.get('curves'); if (old && old.u) old.u.destroy();
    CURVE.series = show.map(z => z.s); shell(el, 'curves', CURVE);
    const box = $('.plot', el), r = charts.get('curves'), x = Array.from({ length: Math.max(...show.map(z => z.c.weeks.length)) }, (_, i) => i + 1);
    const f = r.f = { x, ys: show.map(z => x.map((_, i) => z.c.weeks[i] ?? null)), all: CURVE.series };
    try {
      r.u = plot(box, CURVE, f, x, { scale: { time: false, range: (_, a, b) => [a - 0.4, b + 0.4] }, splits: () => x, values: (_, v) => v.map(i => 'W' + i) }, i => `Week ${i} after first payment`, H(CURVE));
      box.setAttribute('role', 'img');
      box.setAttribute('aria-label', show.map(z => `${z.s.label}: ${z.c.weeks.map((v, i) => `week ${i + 1} ${v}%`).join(', ')}`).join('. '));
    } catch (e) { failed(box, 'curves', e); }
  }
  function checks(v) {
    $('#checks').innerHTML = table(`Checks for ${v.last_complete_day}: ${v.summary.pass} passed, ${v.summary.note} with a note`, ['Result', 'Check', 'Detail'],
      v.checks.map(c => [td(`<span class="st ${c.status}">${{ pass: 'Pass', note: 'Note', fail: 'Fail' }[c.status]}</span>`), td(esc(c.name)),
        td(esc([c.detail, c.max_diff_pct != null ? `largest gap ${c.max_diff_pct}% on ${c.worst_day}, limit ${c.tolerance_pct}%` : '',
          ...Object.entries(c.exceptions || {}).map(([d, t]) => `${d} skipped: ${t}`)].filter(Boolean).join('. ')))]),
      'A failed hard check stops the update. A note marks a softer check that was missed or skipped.');
  }

  // ---------------------------------------------------------------- controls
  function seg(id, key, parse, after) {
    const g = $('#' + id);
    const sync = () => g.querySelectorAll('button').forEach(b => { const on = parse(b.dataset.v) === S[key]; b.setAttribute('aria-checked', String(on)); b.tabIndex = on ? 0 : -1; });
    g.addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return;
      S[key] = parse(b.dataset.v); sync(); save(); after();
      const n = $(`#${id} [aria-checked=true]`); if (n) n.focus({ preventScroll: true });
    });
    g.addEventListener('keydown', e => {
      if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
      const bs = [...g.querySelectorAll('button')], i = bs.findIndex(b => b.getAttribute('aria-checked') === 'true');
      e.preventDefault(); bs[(i + (e.key === 'ArrowRight' ? 1 : bs.length - 1)) % bs.length].click();
    });
    sync();
  }
  const save = () => { try { localStorage.setItem('epay-view', JSON.stringify(S)); } catch (e) { /* private mode */ } };
  function theme() {
    const b = $('#theme'), cur = () => document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
    const lab = () => b.setAttribute('aria-label', `Switch to ${cur() === 'dark' ? 'light' : 'dark'} theme`);
    b.addEventListener('click', () => {
      const t = cur() === 'dark' ? 'light' : 'dark'; document.documentElement.dataset.theme = t;
      try { localStorage.setItem('theme', t); } catch (e) { /* ignore */ }
      lab(); if (D.daily && D.events) renderAll(); if (D.retention) curves();
    });
    lab();
  }
  function init() {
    try { Object.assign(S, JSON.parse(localStorage.getItem('epay-view') || '{}')); } catch (e) { /* ignore */ }
    if (Q.has('grain')) S.grain = Q.get('grain') === 'w' ? 'w' : 'd';
    if (Q.has('range')) S.range = Number(Q.get('range')) || 0;
    theme();
    document.querySelectorAll('[data-charts]').forEach(g => g.dataset.charts.split(',').forEach(id => { const el = document.createElement('article'); g.appendChild(el); shell(el, id, SPECS[id]); }));
    const go = () => { if (D.daily && D.events) renderAll(); };
    seg('range', 'range', Number, go); seg('grain', 'grain', String, go);
    const mk = $('#markers'); mk.checked = S.markers; mk.addEventListener('change', () => { S.markers = mk.checked; save(); go(); });
    const bad = (sel, e) => { console.error(e); $(sel).innerHTML = '<p class="err">The data could not be loaded. Please reload the page.</p>'; };
    const sum = load('summary');
    sum.then(() => { answer(); return fetch('data/health.json', { cache: 'no-cache' }).then(r => r.ok ? r.json() : null).catch(() => null).then(health); })
      .catch(e => { $('#h-answer').textContent = 'The data could not be loaded'; console.error(e); });
    Promise.all([load('daily'), load('events')]).then(renderAll).catch(e => bad('#months', e));
    Promise.all([sum, load('monthly'), load('retention')]).then(() => { tables(); curves(); }).catch(e => bad('#behaviour', e));
    load('validation').then(checks).catch(e => bad('#checks', e));
    let rt, w = innerWidth;
    addEventListener('resize', () => {
      if (innerWidth === w) return; w = innerWidth; clearTimeout(rt);
      rt = setTimeout(() => charts.forEach(r => r.u && r.u.setSize({ width: $('.plot', r.card).clientWidth, height: H(r.spec) })), 150);
    });
    const links = [...document.querySelectorAll('.nav a')];
    const so = new IntersectionObserver(es => es.forEach(e => {
      if (e.isIntersecting) links.forEach(a => a.getAttribute('href') === '#' + e.target.id ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current'));
    }), { rootMargin: '-30% 0px -65% 0px' });
    document.querySelectorAll('main section[id]').forEach(s => so.observe(s));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();

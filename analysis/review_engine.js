/* Review engine: replays the reviewer decision log and recomputes confidence, risk, dollars and
   case ranking in the browser, with the same rules as the pipeline (silver/confidence.py,
   gold/risk.py). Pure functions of (data, log), so it runs the same in a browser and in Node tests.

   The pipeline stays the source of truth: it applies the same log on its next run and re-runs
   every check. Here, flags whose inputs a reviewer changed are marked "recheck on next run". */
const ReviewEngine = (() => {
  const CHECK_FLAGS = {
    'odometer vs distance': ['ODOMETER_DISTANCE_MISMATCH', 'ODOMETER_NOT_INCREASING'],
    'province split vs total': ['JURISDICTION_SPLIT_MISMATCH'],
    'litres x price vs total': ['ARITHMETIC_MISMATCH'],
    'one total on the receipt': ['CONFLICTING_VALUES'],
  };
  const FIELD_FLAGS = ['VALUE_UNREADABLE', 'DATE_UNPARSEABLE', 'MISSING_DATE', 'MISSING_LITRES', 'MISSING_TOTAL',
    'HANDWRITTEN_ENTRY', 'OVERWRITTEN_VALUE', 'VALUE_FROM_FORMULA'];
  const KM = ['ab', 'bc', 'sk', 'mb', 'on', 'qc', 'yt'];
  const num = x => (x === null || x === undefined || x === '' || isNaN(Number(x))) ? null : Number(x);
  // round like Python's round(x, d): on the exact binary value, ties to even, so the browser shows
  // the same number as the pipeline
  function rnd(x, d) {
    const p = 2 ** (d + 1);
    if (Number.isInteger(x * p) && Math.abs(x * p) % 2 === 1) { const f = Math.floor(x * 10 ** d); return (f % 2 === 0 ? f : f + 1) / 10 ** d; }
    return Number(x.toFixed(d));
  }

  /* ---------- the log: replay into the current decision per flag and per value ---------- */
  function effective(log) {
    const undone = new Set();
    const sorted = [...log].sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0));
    sorted.forEach((e, i) => {
      if (e.action === 'undo') undone.add(e.ref);
      if (e.action === 'reset') sorted.slice(0, i).forEach(p => undone.add(p.id));
    });
    const flags = {}, values = {};
    for (const e of sorted) {
      if (undone.has(e.id) || e.action === 'undo' || e.action === 'reset') continue;
      if (e.action === 'confirm_flag' || e.action === 'dismiss_flag')
        flags[e.flag_id] = {status: e.action === 'confirm_flag' ? 'confirmed' : 'dismissed', e};
      if (e.action === 'correct_value' || e.action === 'confirm_value')
        (values[e.record_id] ||= {})[e.field] = {kind: e.action === 'correct_value' ? 'corrected' : 'confirmed', value: e.new_value, e};
    }
    return {flags, values, undone, log: sorted};
  }

  /* ---------- reading confidence: the same steps as silver/confidence.py ---------- */
  const label = f => /^(km|fuel)_/.test(f) ? `${f.split('_')[1].toUpperCase()} ${f.startsWith('km') ? 'km' : 'fuel'}` : f.replaceAll('_', ' ');
  function evalCheck(name, v, si) {
    if (name === 'odometer vs distance') {
      const s = num(v.start_odometer), e = num(v.end_odometer), d = num(v.distance_km);
      if (s === null || e === null) return null;
      return (e - s) <= 0 || (d !== null && Math.abs(e - s - d) > 1);
    }
    if (name === 'province split vs total') {
      const d = num(v.distance_km), ks = KM.map(j => num(v['km_' + j])).filter(x => x !== null);
      if (d === null || !ks.length) return null;
      return Math.abs(ks.reduce((a, b) => a + b, 0) - d) > 1;
    }
    if (name === 'litres x price vs total') {
      const l = num(v.litres), p = num(v.price_per_litre), t = num(v.total);
      if (!l || !p || !t) return null;
      const exp = l * p + (si.statement ? (si.gst || 0) : 0);
      return Math.abs(exp - t) > 0.05 + 0.002 * t;
    }
    return null;
  }

  function recordState(D, rid, st) {
    const si = D.score_in[rid], M = D.model, rv = {...(st.values[rid] || {})};
    if (!si) return null;
    // a number field corrected to something that isn't a number is ignored, as the pipeline does
    for (const f in rv) if (rv[f].kind === 'corrected' && M.numeric_fields.includes(f) && num(rv[f].value) === null) delete rv[f];
    const reviewed = Object.keys(rv), corrected = reviewed.filter(f => rv[f].kind === 'corrected');
    const v = {...si.v};
    corrected.forEach(f => { if (f in v || /^(km|fuel)_|odometer|distance|litres|price|total/.test(f)) v[f] = num(rv[f].value); });

    const per = {...si.per_field};
    reviewed.forEach(f => { if (f in per || /^(km|fuel)_/.test(f) && num(v[f])) per[f] = 1.0; });
    const pf = Object.keys(per);
    const extraction = pf.length ? Math.min(...pf.map(k => per[k])) : si.factors.extraction;

    const checks = si.checks.map(c => {
      let failed = c.failed, rechecked = false;
      if (c.fields.some(f => reviewed.includes(f))) {
        if (c.name === 'one total on the receipt') { failed = false; rechecked = true; }
        else { const r = evalCheck(c.name, v, si); if (r !== null) { failed = r; rechecked = true; } }
      }
      return {...c, failed, rechecked, changed: failed !== c.failed};
    });
    const nFail = checks.filter(c => c.failed).length;
    const consistency = checks.length ? 1 - nFail / checks.length : si.factors.consistency;

    const filled = f => corrected.includes(f) && rv[f].value !== '' && rv[f].value !== null;
    const missing = si.missing.filter(m => !m.fields.some(filled));
    const nReq = M.required_n[rid.startsWith('fuel_invoices') ? 'txn' : 'trip'];
    const completeness = si.factors.completeness + (si.missing.length - missing.length) / nReq;

    const f = {extraction, consistency, completeness, reliability: si.factors.reliability};
    let score = 100 * Object.keys(M.weights).reduce((a, k) => a + M.weights[k] * f[k], 0);
    const missingKey = si.missing_key.filter(k => !filled(k));
    const unreadable = si.unreadable.filter(k => !reviewed.includes(k));
    if (nFail) score = Math.min(score, M.contradiction_cap);
    if (missingKey.length) score = Math.min(score, M.missing_key_cap);
    if (unreadable.length) score = Math.min(score, M.unreadable_cap);
    score = rnd(score, 1);

    const reasons = [];
    if (extraction < 0.9) {
      const weakest = pf.reduce((a, k) => per[k] < per[a] ? k : a, pf[0]);
      reasons.push(si.cause[weakest] ? `${label(weakest)} ${si.cause[weakest]}` : `${label(weakest)} read at ${rnd(per[weakest] * 100, 0)}%`);
    }
    if (missing.length) reasons.push('missing ' + missing.map(m => m.name).join(', '));
    checks.filter(c => c.failed).forEach(c => reasons.push('fails: ' + c.name));
    if (!checks.length) reasons.push('no arithmetic to check it against');
    reasons.push(...si.rel_reasons);
    if (unreadable.length) reasons.unshift("a key value can't be read");
    const band = M.bands.find(([floor]) => score >= floor)[1];
    return {confidence: score, band, reasons: reasons.join('; ') || null, factors: f, per_field: per, checks, v, reviewed, corrected};
  }

  /* ---------- flags: reviewer decisions, plus flags a correction resolves or puts in doubt ---------- */
  function flagStatus(D, FL, rs, st, money) {
    const out = {};
    for (const id in FL) {
      const f = FL[id], dec = st.flags[id], r = rs[f.rid];
      let status = dec ? dec.status : 'open', note = null;
      if (r && status === 'open') {
        const viaCheck = Object.entries(CHECK_FLAGS).find(([, codes]) => codes.includes(f.code));
        if (viaCheck) {
          const c = r.checks.find(x => x.name === viaCheck[0]);
          if (c && c.rechecked && !c.failed) { status = 'resolved'; note = `passes "${c.name}" after the correction`; }
        } else if (FIELD_FLAGS.includes(f.code) && f.field && r.corrected.includes(f.field)) {
          status = 'resolved'; note = 'the value was corrected by a reviewer';
        } else if (f.code === 'PROVINCE_SPLIT_IMPLAUSIBLE') {
          const m = money.find(x => x.flag === id);
          if (m && m.resolved) { status = 'resolved'; note = 'the corrected split is within tolerance of the route estimate'; }
          else if (m && m.changed) { status = 'recheck'; note = 'km changed; the pipeline re-runs this check on the next run'; }
        } else if (f.cat === 'BUS' && r.corrected.some(x => x === f.field || (f.field === 'km_by_jurisdiction' && /^km_/.test(x)))) {
          status = 'recheck'; note = 'a value it uses was corrected; the pipeline re-runs this check on the next run';
        }
      }
      out[id] = {status, note, dec};
    }
    return out;
  }

  /* ---------- tax at stake per flag ---------- */
  function moneyState(D, rs, st) {
    return D.money.map(m => {
      const r = rs[m.rid], v = r ? r.v : {};
      let amount = m.amount, changed = false, resolved = false;
      if (m.kind === 'credit' && r && (r.corrected.includes('fuel_ab') || r.corrected.includes('fuel_bc'))) {
        const fa = num(v.fuel_ab) || 0, fb = num(v.fuel_bc) || 0;
        amount = rnd(fa * m.rate_ab + fb * m.rate_bc, 2); changed = true;
      }
      if (m.kind === 'split' && r && (r.corrected.includes('km_bc') || r.corrected.includes('distance_km'))) {
        const kb = num(v.km_bc) ?? 0, d = num(v.distance_km) ?? m.distance_km, diff = kb - m.est_km_bc;
        amount = rnd(-diff * m.l_per_km * m.gap, 2); changed = true;
        resolved = Math.abs(diff) <= Math.max(m.tol_km, 0.1 * d);
      }
      return {...m, amount, changed, resolved};
    });
  }

  /* ---------- cases, ranking and the top three: the same steps as gold/risk.py ---------- */
  function codeScore(list, P, bonus) {
    const by = {};
    list.forEach(f => (by[f.code] ||= []).push(P[f.sev]));
    return Object.values(by).reduce((a, p) => a + Math.max(...p) * (1 + bonus * (p.length - 1)), 0);
  }

  function recompute(D, log) {
    const st = effective(log), M = D.model, P = M.sev_points;
    const rs = {};
    for (const rid in D.score_in) rs[rid] = recordState(D, rid, st);
    const FL = {};
    D.records.forEach(r => r.flags.forEach(f => { FL[f.id] = {...f, rid: r.id}; }));
    D.doc_flags.forEach(f => { FL[f.id] = {...f}; });
    const money = moneyState(D, rs, st);
    const fs = flagStatus(D, FL, rs, st, money);
    const live = id => fs[id] && fs[id].status !== 'dismissed' && fs[id].status !== 'resolved';
    money.forEach(m => { m.active = live(m.flag) && !m.resolved; });
    const moneyBy = Object.fromEntries(money.map(m => [m.id, m]));

    const records = {};
    D.records.forEach(r => {
      const s = rs[r.id], bus = r.flags.filter(f => f.cat === 'BUS' && live(f.id));
      const risk = rnd(codeScore(bus, P, M.repeat_bonus), 1);
      const dollars = money.filter(m => m.rid === r.id && m.active && m.amount > 0).reduce((a, m) => a + m.amount, 0);
      records[r.id] = s ? {...s, risk: risk || null, dollars} : {risk: risk || null, dollars};
    });

    const base = Object.fromEntries(D.cases_base.map(c => [c.case_id, c]));
    let cases = D.cases_base.map(c => {
      const flags = (D.case_flags[c.case_id] || []).filter(live).map(id => FL[id]);
      const items = (D.case_money[c.case_id] || []).map(id => moneyBy[id]).filter(m => m.active && m.amount > 0);
      const dollars = rnd(items.reduce((a, m) => a + m.amount, 0), 2);
      if (!flags.length) return {...c, score: 0, dollars: 0, mechanism: c.mechanism, cleared: true, findings: []};
      let score = codeScore(flags, P, M.repeat_bonus) + Math.min(M.max_dollar_points, dollars / M.dollars_per_point);
      const byMech = {};
      for (const [mech, codes] of Object.entries(M.mechanisms)) {
        const hit = flags.filter(f => codes.includes(f.code));
        if (hit.length) byMech[mech] = codeScore(hit, P, M.repeat_bonus);
      }
      const elig = Object.keys(byMech).filter(m => m !== 'Fuel not eligible for credit');
      const pool = elig.length ? elig : Object.keys(byMech);
      const mechanism = pool.reduce((a, m) => byMech[m] > byMech[a] ? m : a, pool[0]) || null;
      const counts = {};
      flags.slice().sort((a, b) => P[b.sev] - P[a.sev]).forEach(f => { counts[f.code] = (counts[f.code] || 0) + 1; });
      return {...c, score: rnd(score, 1), dollars, mechanism, cleared: false,
        findings: Object.entries(counts).map(([k, n]) => `${k} x${n}`)};
    });
    cases.sort((a, b) => (a.cleared - b.cleared) || (b.score - a.score) || (base[a.case_id].rank - base[b.case_id].rank));
    cases.forEach((c, i) => {
      const b = base[c.case_id];
      Object.assign(c, {rank: i + 1, base_rank: b.rank, base_score: b.score, base_dollars: b.dollars, base_mechanism: b.mechanism});
    });

    const groups = [];
    cases.filter(c => !c.cleared && c.mechanism).forEach(c => {
      let g = groups.find(x => x.mech === c.mechanism); if (!g) groups.push(g = {mech: c.mechanism, list: []}); g.list.push(c);
    });
    const picks = groups.map((g, order) => {
      const lead = g.list[0], second = g.list[1] && g.list[1].score >= M.second_share * lead.score ? g.list[1] : null;
      return {case_id: lead.case_id, label: lead.label, dollars: lead.dollars, score: lead.score, mechanism: g.mech, also: second && second.case_id, order};
    }).sort((a, b) => (b.score - a.score) || (a.order - b.order)).slice(0, 3);
    const mention = picks.find(p => p.also);

    const recs = Object.values(records);
    const unsupported = money.filter(m => m.kind === 'credit' && m.active).reduce((a, m) => a + Math.max(m.amount, 0), 0);
    return {
      st, rs: records, flags: fs, FL, money, cases, priorities: picks, mention: mention ? mention.also : null,
      kpis: {unsupported, need_person: D.records.filter(r => (records[r.id].band || r.band) !== 'High').length},
      scorecard: scorecard(FL, fs),
    };
  }

  /* ---------- rule scorecard: how often a person agreed with each rule ---------- */
  function scorecard(FL, fs) {
    const rows = {};
    for (const id in FL) {
      const f = FL[id], s = fs[id].status, r = rows[f.code] ||= {code: f.code, cat: f.cat, flags: 0, confirmed: 0, dismissed: 0, resolved: 0};
      r.flags++;
      if (s === 'confirmed') r.confirmed++;
      if (s === 'dismissed') r.dismissed++;
      if (s === 'resolved') r.resolved++;
    }
    return Object.values(rows).map(r => ({...r, reviewed: r.confirmed + r.dismissed,
      precision: r.confirmed + r.dismissed ? r.confirmed / (r.confirmed + r.dismissed) : null}))
      .sort((a, b) => (b.reviewed + b.resolved - a.reviewed - a.resolved) || (b.flags - a.flags) || a.code.localeCompare(b.code));
  }

  function newDecision(o) {
    const id = (globalThis.crypto && crypto.randomUUID) ? crypto.randomUUID() : 'd' + Date.now() + Math.random().toString(16).slice(2);
    return {id, ts: new Date().toISOString(), ...o};
  }

  return {effective, recompute, newDecision, evalCheck, num, rnd};
})();
if (typeof module !== 'undefined') module.exports = ReviewEngine;

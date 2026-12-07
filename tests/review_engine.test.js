// Checks the browser review engine against the pipeline's own numbers, then replays decisions.
// Run: python analysis/build_dashboard.py --json /tmp/dashboard.json && node tests/review_engine.test.js /tmp/dashboard.json
// The decision tests expect a pipeline run without a review log; the last test checks a run with one.
const assert = require('assert');
const fs = require('fs');
const E = require('../analysis/review_engine.js');

const D = JSON.parse(fs.readFileSync(process.argv[2] || '/tmp/dashboard.json', 'utf8'));
D.cases_base = D.cases.map(c => ({...c}));
let passed = 0;
const logged = (D.review_log || []).length > 0;   // a run that already applied reviewer decisions
const test = (name, fn, anyRun = false) => {
  if (logged && !anyRun) { console.log('skip -', name, '(needs a run without a review log)'); return; }
  fn(); passed++; console.log('ok -', name);
};
const dec = o => E.newDecision({reviewer: 'test', reason: 'test', run_id: D.meta.run_id, ...o});

test('with no decisions, every record keeps the pipeline confidence, band and risk', () => {
  const R = E.recompute(D, []);
  for (const r of D.records) {
    const s = R.rs[r.id];
    assert.strictEqual(s.confidence, r.confidence, `${r.id}: ${s.confidence} vs ${r.confidence}`);   // exact, as shown
    assert.strictEqual(s.band, r.band, r.id);
    assert.strictEqual(s.reasons || null, r.reasons || null, r.id);
    assert.ok(Math.abs((s.risk || 0) - (r.risk || 0)) < 0.11, `${r.id} risk ${s.risk} vs ${r.risk}`);
  }
});

test('with no decisions, cases, ranks, the top three and the KPIs match the pipeline', () => {
  const R = E.recompute(D, []);
  R.cases.forEach((c, i) => {
    const b = D.cases_base[i];
    assert.strictEqual(c.case_id, b.case_id);
    assert.ok(Math.abs(c.score - b.score) < 0.11, `${c.case_id} ${c.score} vs ${b.score}`);
    assert.ok(Math.abs(c.dollars - b.dollars) < 0.05, `${c.case_id} $ ${c.dollars} vs ${b.dollars}`);
    assert.strictEqual(c.mechanism, b.mechanism, c.case_id);
  });
  assert.deepStrictEqual(R.priorities.map(p => p.case_id), D.priorities.map(p => p.case_id));
  assert.strictEqual(R.mention, D.mention ? D.mention.case_id : null);
  assert.ok(Math.abs(R.kpis.unsupported - D.kpis.unsupported) < 1, `${R.kpis.unsupported} vs ${D.kpis.unsupported}`);
  assert.strictEqual(R.kpis.need_person, D.kpis.need_person);
});

test('correcting the unreadable receipt date lifts the record out of Low', () => {
  const rid = 'fuel_invoices#img10:t1';
  const R = E.recompute(D, [dec({action: 'correct_value', record_id: rid, field: 'txn_date', old_value: '2016- 33 16', new_value: '2016-03-16'})]);
  assert.strictEqual(D.records.find(r => r.id === rid).band, 'Low');
  assert.ok(R.rs[rid].confidence > 80, String(R.rs[rid].confidence));
});

test('dismissing every fuel-without-trip flag clears that case and changes the top three', () => {
  const ids = D.case_flags['fuel_without_trips'];
  const log = ids.map(id => dec({action: 'dismiss_flag', flag_id: id}));
  const R = E.recompute(D, log);
  assert.ok(R.cases.find(c => c.case_id === 'fuel_without_trips').cleared);
  assert.ok(!R.priorities.some(p => p.case_id === 'fuel_without_trips'));
  const sc = R.scorecard.find(s => s.code === 'FUEL_WITHOUT_TRIP');
  assert.strictEqual(sc.precision, 0);
});

test('undo restores the pipeline state', () => {
  const d1 = dec({action: 'dismiss_flag', flag_id: D.case_flags['distance_log_1:r19'][0]});
  const R = E.recompute(D, [d1, dec({action: 'undo', ref: d1.id, ts: new Date(Date.now() + 1000).toISOString()})]);
  assert.ok(Math.abs(R.cases.find(c => c.case_id === 'distance_log_1:r19').score - 190) < 0.11);
});

test('dismissing the missing-receipts flag removes the $5,722 credit', () => {
  const credit = D.money.find(m => m.kind === 'credit').flag;
  const R = E.recompute(D, [dec({action: 'dismiss_flag', flag_id: credit})]);
  assert.strictEqual(Math.round(R.kpis.unsupported), 0);
  assert.ok(R.cases.find(c => c.case_id === 'distance_log_2').dollars < 100);
});

test('correcting km in BC to the route estimate resolves the split flag and its dollars', () => {
  const rid = 'distance_log_2#p2:r19';
  const R = E.recompute(D, [dec({action: 'correct_value', record_id: rid, field: 'km_bc', old_value: 200, new_value: 680}),
    dec({action: 'correct_value', record_id: rid, field: 'km_ab', old_value: 800, new_value: 320})]);
  const m = R.money.find(x => x.id === 'split:' + rid);
  assert.ok(m.resolved && !m.active);
  assert.strictEqual(R.flags[m.flag].status, 'resolved');
  assert.ok(!R.rs[rid].checks.find(c => c.name === 'province split vs total').failed);
});

test("replaying the log the pipeline applied gives the pipeline's own numbers", () => {
  const R = E.recompute(D, D.review_log || []);
  for (const r of D.records) {
    assert.ok(Math.abs(R.rs[r.id].confidence - r.confidence) < 0.11, r.id);
    assert.ok(Math.abs((R.rs[r.id].risk || 0) - (r.risk || 0)) < 0.11, r.id);
  }
  R.cases.filter(c => !c.cleared).forEach((c, i) => {
    assert.strictEqual(c.case_id, D.cases_base[i].case_id);
    assert.ok(Math.abs(c.score - D.cases_base[i].score) < 0.11, c.case_id);
  });
}, true);

test('a number field corrected to text is ignored, as the pipeline does', () => {
  const rid = 'distance_log_2#p2:r19';
  const R = E.recompute(D, [dec({action: 'correct_value', record_id: rid, field: 'km_bc', old_value: 200, new_value: 'abc'})]);
  assert.strictEqual(R.rs[rid].confidence, D.records.find(r => r.id === rid).confidence);
  assert.deepStrictEqual(R.rs[rid].corrected, []);
});

test('rounding matches Python: ties go to the even digit', () => {
  assert.strictEqual(E.rnd(93.25, 1), 93.2); assert.strictEqual(E.rnd(93.75, 1), 93.8); assert.strictEqual(E.rnd(0.125, 2), 0.12);
});

console.log(`${passed} passed`);

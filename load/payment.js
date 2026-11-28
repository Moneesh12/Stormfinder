// SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS
// k6 script for the "make a payment" journey: POST /payments on the gateway.
// Constant arrival rate: WARMUP_S seconds (not measured) then DURATION_S seconds (measured).
import http from 'k6/http';
import { check } from 'k6';

const seed = JSON.parse(open(__ENV.SEED_PATH || '/data/seed.json'));
const GATEWAY = __ENV.GATEWAY_URL || 'http://gateway:8080';
const RATE = Number(__ENV.RATE || 20);
const WARMUP_S = Number(__ENV.WARMUP_S || 5);
const DURATION_S = Number(__ENV.DURATION_S || 20);
const SUMMARY_PATH = __ENV.SUMMARY_PATH || '/out/last.json';

const common = {
  executor: 'constant-arrival-rate',
  rate: RATE,
  timeUnit: '1s',
  preAllocatedVUs: 50,
  maxVUs: 400,
  exec: 'pay',
};

const scenarios = {
  measured: {
    ...common,
    startTime: `${WARMUP_S}s`,
    duration: `${DURATION_S}s`,
    tags: { phase: 'measured' },
  },
};
// k6 rejects a zero-length scenario, so the warm-up only exists when WARMUP_S > 0.
if (WARMUP_S > 0) {
  scenarios.warmup = { ...common, duration: `${WARMUP_S}s`, tags: { phase: 'warmup' } };
}

export const options = {
  scenarios,
  thresholds: {
    'http_req_duration{phase:measured}': ['p(95)<300'],
    'http_req_failed{phase:measured}': ['rate<0.01'],
    // Declares the sub-metric so handleSummary can report the measured request count.
    'http_reqs{phase:measured}': ['count>0'],
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

function pick(arr) {
  return arr[Math.floor(Math.random() * arr.length)];
}

export function pay() {
  const user = pick(seed.users);
  const mine = seed.accounts.filter((a) => a.owner === user.user_id);
  const from = pick(mine.length ? mine : seed.accounts);
  let to = pick(seed.accounts);
  while (to.account_id === from.account_id) to = pick(seed.accounts);
  const body = JSON.stringify({
    from_account: from.account_id,
    to_account: to.account_id,
    amount_dc: Math.round((10 + Math.random() * 490) * 100) / 100,
    pair: pick(seed.pairs),
  });
  const res = http.post(`${GATEWAY}/payments`, body, {
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${user.token}` },
  });
  check(res, { 'status 200': (r) => r.status === 200 });
}

function metric(data, name) {
  const m = data.metrics[name];
  if (!m) return undefined;
  return m.values || m;
}

export function handleSummary(data) {
  const dur = metric(data, 'http_req_duration{phase:measured}');
  const failed = metric(data, 'http_req_failed{phase:measured}');
  const reqs = metric(data, 'http_reqs{phase:measured}');
  const out = {
    simulation: 'SIMULATION ONLY - NO REAL FINANCIAL TRANSACTIONS',
    rate: RATE,
    warmup_s: WARMUP_S,
    duration_s: DURATION_S,
    p95_ms: dur ? dur['p(95)'] : null,
    avg_ms: dur ? dur.avg : null,
    max_ms: dur ? dur.max : null,
    error_rate: failed ? (failed.rate !== undefined ? failed.rate : failed.value) : null,
    requests: reqs ? reqs.count : null,
  };
  return { [SUMMARY_PATH]: JSON.stringify(out, null, 2) };
}

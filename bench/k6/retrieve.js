// Load test of the retrieval-only endpoint (no Gemini call, no answer cache).
//
//   docker compose --profile bench run --rm -e VUS=10 k6
//
// WARMUP + QUERIES iterations are shared by VUS virtual users; iteration i sends distinct
// query i. The first WARMUP requests are tagged phase=warmup and left out of the results.
import http from 'k6/http';
import { check } from 'k6';
import exec from 'k6/execution';
import { SharedArray } from 'k6/data';

const BASE = __ENV.BASE_URL || 'http://api:8000';
const VUS = parseInt(__ENV.VUS || '1');
const WARMUP = parseInt(__ENV.WARMUP || '50');
const QUERIES = parseInt(__ENV.QUERIES || '1000');
const DATASET = __ENV.DATASET || 'fiqa';

const queries = new SharedArray('queries', () => JSON.parse(open(`/bench/data/${DATASET}/queries.json`)));

export const options = {
  scenarios: {
    retrieve: { executor: 'shared-iterations', vus: VUS, iterations: WARMUP + QUERIES, maxDuration: '30m' },
  },
  // Thresholds that always pass, declared only so the summary reports the measured phase alone
  thresholds: {
    'http_req_duration{phase:measured}': ['p(99)>=0'],
    'http_req_failed{phase:measured}': ['rate>=0'],
  },
  summaryTrendStats: ['avg', 'p(50)', 'p(95)', 'p(99)', 'max', 'count'],
};

export function setup() {
  if (queries.length < WARMUP + QUERIES) throw new Error('not enough distinct queries');
  const login = http.post(`${BASE}/api/auth/login/`, JSON.stringify({
    username: 'bench', password: __ENV.BENCH_PASSWORD || 'bench-local-only',
  }), { headers: { 'Content-Type': 'application/json' } });
  const token = login.json('token.access');
  const ws = http.get(`${BASE}/api/workspaces/beir-${DATASET}/`, { headers: { Authorization: `Bearer ${token}` } });
  return { token, workspaceId: ws.json('id') };
}

export default function (data) {
  const i = exec.scenario.iterationInTest;
  const res = http.post(`${BASE}/api/query/retrieve/`,
    JSON.stringify({ question: queries[i], workspace_id: data.workspaceId, top_k: 5 }),
    {
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${data.token}` },
      tags: { phase: i < WARMUP ? 'warmup' : 'measured' },
    });
  check(res, { 'status 200': (r) => r.status === 200 });
}

export function handleSummary(data) {
  const d = data.metrics['http_req_duration{phase:measured}'].values;
  const failed = data.metrics['http_req_failed{phase:measured}'].values.rate;
  const seconds = data.state.testRunDurationMs / 1000;
  const line = `VUS=${VUS} measured=${d.count} p50=${d['p(50)'].toFixed(1)}ms p95=${d['p(95)'].toFixed(1)}ms ` +
    `p99=${d['p(99)'].toFixed(1)}ms failed=${(failed * 100).toFixed(2)}% run=${seconds.toFixed(1)}s\n`;
  return {
    stdout: line,
    [`/bench/results/k6_vus${VUS}.json`]: JSON.stringify({ vus: VUS, warmup: WARMUP, queries: QUERIES, metrics: data.metrics, state: data.state }, null, 2),
  };
}

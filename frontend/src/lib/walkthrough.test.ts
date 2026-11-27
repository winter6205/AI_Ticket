import { test } from 'node:test';
import assert from 'node:assert/strict';
import { matchingMessages, effectiveRun, replaceOrder } from './walkthrough.ts';

test('receiver matches only the generated ticket header', () => {
  const messages = [{text:'【紧急工单告警】\n工单编号：TKT-20261126-0001\n问题摘要：TKT-20261126-0002', received_at:'now', id:1}];
  assert.equal(matchingMessages(messages, 'TKT-20261126-0002').length, 0);
  assert.equal(matchingMessages(messages, 'TKT-20261126-0001').length, 1);
});
test('effective run follows last applied success after a failed attempt', () => {
  const detail = {ticket_events:[{event_type:'ANALYSIS_SUCCEEDED',payload:{run_id:1}}], analysis_runs:[{id:1,status:'SUCCEEDED'}, {id:2,status:'FAILED'}]};
  assert.equal(effectiveRun(detail)?.id, 1);
});
test('comparison replaces embedded order tokens without altering other words', () => {
  assert.equal(replaceOrder('核查 A1002 的付款', 'A1002', 'A1001'), '核查 A1001 的付款');
  assert.equal(replaceOrder('XA1002Z', 'A1002', 'A1001'), 'XA1002Z');
});

test('a failed later analysis retains payment evidence from the applied run', () => {
  const payment = {tool_name:'query_payment', result:{records:[{id:2, amount_cents:29900},{id:3, amount_cents:29900}], successful_payment_count:2}};
  const detail = {ticket_events:[{event_type:'ANALYSIS_SUCCEEDED',payload:{run_id:12}}, {event_type:'ANALYSIS_FAILED',payload:{run_id:13}}], analysis_runs:[{id:12,status:'SUCCEEDED',tool_calls:[payment]}, {id:13,status:'FAILED',tool_calls:[]}]};
  assert.deepEqual(effectiveRun(detail)?.tool_calls, [payment]);
});
test('no applied successful run does not invent usable facts', () => {
  assert.equal(effectiveRun({ticket_events:[], analysis_runs:[{id:3,status:'FAILED'}]}), undefined);
});

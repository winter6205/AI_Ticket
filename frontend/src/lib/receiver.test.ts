import {test} from 'node:test';
import assert from 'node:assert/strict';
import { receiverResponse } from './receiver.ts';
const ticket = 'TKT-20261126-0001';
const other = 'TKT-20261126-0002';
const message = (id:number, no:string) => ({id, received_at:'2026-11-26T00:00:00Z', text:`【紧急工单告警】\n工单编号：${no}\n问题摘要：${ticket}`});

test('direct receiver entry rejects enterprise and malformed input before upstream access', async () => {
  let calls=0; const upstream = async () => { calls++; return Response.json({messages:[]}); };
  assert.equal((await receiverResponse(ticket, 'enterprise', upstream)).status, 404);
  for (const bad of ['', 'bad', 'TKT-20261126-0001/extra', 'TKT-20261126-0001'.repeat(30)]) assert.equal((await receiverResponse(bad, 'demo', upstream)).status, 400);
  assert.equal(calls, 0);
});
test('receiver returns only matching receipts including when sender remains UNKNOWN', async () => {
  const response = await receiverResponse(ticket, 'demo', async () => Response.json({messages:[message(1, other), message(2, ticket)]}));
  assert.deepEqual(await response.json(), {status:'available', count:1, messages:[message(2,ticket)]});
});
test('receiver failure is reported unavailable rather than as an empty inbox', async () => {
  const response = await receiverResponse(ticket, 'demo', async () => { throw new TypeError('offline'); });
  assert.equal(response.status,503); assert.deepEqual(await response.json(), {status:'unavailable'});
});

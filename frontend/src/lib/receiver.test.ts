import {test} from 'node:test';
import assert from 'node:assert/strict';
import {
  receiverResponse,
  simulatorModeGetResponse,
  simulatorModePostResponse,
  type SimulatorMode,
} from './receiver.ts';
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

test('simulator mode GET and POST return 404 in enterprise mode before upstream access', async () => {
  let calls = 0;
  const upstream = async () => {
    calls++;
    return Response.json({ status: 'ok', mode: 'ok' });
  };

  const getRes = await simulatorModeGetResponse('enterprise', upstream);
  assert.equal(getRes.status, 404);

  const postValidRes = await simulatorModePostResponse(
    new Request('http://localhost/receiver/mode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: 'fail' }),
    }),
    'enterprise',
    upstream,
  );
  assert.equal(postValidRes.status, 404);

  const postMalformedRes = await simulatorModePostResponse(
    new Request('http://localhost/receiver/mode', {
      method: 'POST',
      body: '{invalid',
    }),
    'enterprise',
    upstream,
  );
  assert.equal(postMalformedRes.status, 404);
  assert.equal(calls, 0);
});

test('simulator mode POST returns 422 on missing, malformed, or invalid mode before upstream access', async () => {
  let calls = 0;
  const upstream = async () => {
    calls++;
    return Response.json({ mode: 'ok' });
  };

  const invalidPayloads: Array<BodyInit | undefined> = [
    undefined,
    '',
    '{malformed',
    'null',
    '[]',
    '"ok"',
    '{}',
    JSON.stringify({ mode: '' }),
    JSON.stringify({ mode: 'OK' }),
    JSON.stringify({ mode: 'invalid' }),
    JSON.stringify({ mode: 123 }),
  ];

  for (const body of invalidPayloads) {
    const req = new Request('http://localhost/receiver/mode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      ...(body !== undefined ? { body } : {}),
    });
    const res = await simulatorModePostResponse(req, 'demo', upstream);
    assert.equal(res.status, 422);
  }
  assert.equal(calls, 0);
});

test('simulator mode GET returns current mode in demo mode', async () => {
  const modes: SimulatorMode[] = ['ok', 'fail', 'timeout'];
  for (const mode of modes) {
    const res = await simulatorModeGetResponse('demo', async () =>
      Response.json({ status: 'ok', mode }),
    );
    assert.equal(res.status, 200);
    assert.deepEqual(await res.json(), { status: 'available', mode });
  }
});

test('simulator mode POST forwards valid mode and returns updated mode in demo mode', async () => {
  const forwarded: SimulatorMode[] = [];
  const modes: SimulatorMode[] = ['ok', 'fail', 'timeout'];

  for (const mode of modes) {
    const req = new Request('http://localhost/receiver/mode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode, upstreamUrl: 'http://evil.example' }),
    });
    const res = await simulatorModePostResponse(
      req,
      'demo',
      async (nextMode) => {
        forwarded.push(nextMode);
        return Response.json({ mode: nextMode });
      },
    );
    assert.equal(res.status, 200);
    assert.deepEqual(await res.json(), { status: 'available', mode });
  }

  assert.deepEqual(forwarded, ['ok', 'fail', 'timeout']);
});

test('simulator mode GET and POST return 503 when upstream fails or returns invalid payload', async () => {
  const badResponses = [
    async () => {
      throw new TypeError('connect ECONNREFUSED');
    },
    async () => new Response('upstream error', { status: 500 }),
    async () => new Response('not json', { status: 200 }),
    async () => Response.json(null),
    async () => Response.json({ status: 'error', mode: 'ok' }),
    async () => Response.json({ status: 'ok', mode: 'unknown' }),
  ];

  for (const upstream of badResponses) {
    const getRes = await simulatorModeGetResponse('demo', upstream);
    assert.equal(getRes.status, 503);
    assert.deepEqual(await getRes.json(), { status: 'unavailable' });

    const postRes = await simulatorModePostResponse(
      new Request('http://localhost/receiver/mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: 'fail' }),
      }),
      'demo',
      upstream,
    );
    assert.equal(postRes.status, 503);
    assert.deepEqual(await postRes.json(), { status: 'unavailable' });
  }
});

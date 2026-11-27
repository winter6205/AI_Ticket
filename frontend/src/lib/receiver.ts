import { matchingMessages, type ReceiverMessage } from './walkthrough.ts';

export type SimulatorMode = 'ok' | 'fail' | 'timeout';

type FetchReceiver = () => Promise<Response>;
type PostSimulatorMode = (mode: SimulatorMode) => Promise<Response>;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function isSimulatorMode(value: unknown): value is SimulatorMode {
  return value === 'ok' || value === 'fail' || value === 'timeout';
}

async function parseSimulatorModeRequest(
  request: Request,
): Promise<SimulatorMode | null> {
  try {
    const body: unknown = await request.json();
    if (!isRecord(body) || !isSimulatorMode(body.mode)) {
      return null;
    }
    return body.mode;
  } catch {
    // EXIT: Malformed or empty JSON request bodies map to HTTP 422 before upstream access.
    return null;
  }
}

async function forwardSimulatorMode(
  callUpstream: FetchReceiver,
  requireHealthStatus: boolean,
): Promise<Response> {
  try {
    const response = await callUpstream();
    if (!response.ok) {
      return Response.json({ status: 'unavailable' }, { status: 503 });
    }
    const data: unknown = await response.json();
    if (
      !isRecord(data) ||
      !isSimulatorMode(data.mode) ||
      (requireHealthStatus
        ? data.status !== 'ok'
        : data.status !== undefined && data.status !== 'ok')
    ) {
      return Response.json({ status: 'unavailable' }, { status: 503 });
    }
    return Response.json({ status: 'available', mode: data.mode });
  } catch {
    // EXIT: Simulator network/parse errors map to 503 so callers see an explicit unavailability status.
    return Response.json({ status: 'unavailable' }, { status: 503 });
  }
}

export async function receiverResponse(ticketNo:string, authMode:string | undefined, fetchReceiver:FetchReceiver):Promise<Response> {
  if (authMode === 'enterprise') return new Response(null, {status:404});
  if (!/^TKT-\d{8}-\d{4,}$/.test(ticketNo)) return new Response(null, {status:400});
  try {
    const response = await fetchReceiver();
    if (!response.ok) return Response.json({status:'unavailable'}, {status:503});
    const data: {messages:ReceiverMessage[]} = await response.json();
    const messages = matchingMessages(data.messages, ticketNo);
    return Response.json({status:'available', count:messages.length, messages});
  } catch {
    // EXIT: The operator can retry when the receiver is reachable again.
    return Response.json({status:'unavailable'}, {status:503});
  }
}

export async function simulatorModeGetResponse(
  authMode: string | undefined,
  fetchHealth: FetchReceiver,
): Promise<Response> {
  if (authMode === 'enterprise') return new Response(null, { status: 404 });
  return forwardSimulatorMode(fetchHealth, true);
}

export async function simulatorModePostResponse(
  request: Request,
  authMode: string | undefined,
  postMode: PostSimulatorMode,
): Promise<Response> {
  if (authMode === 'enterprise') return new Response(null, { status: 404 });
  const mode = await parseSimulatorModeRequest(request);
  if (!mode) {
    return Response.json(
      { detail: 'mode must be one of: ok, fail, timeout' },
      { status: 422 },
    );
  }
  return forwardSimulatorMode(() => postMode(mode), false);
}

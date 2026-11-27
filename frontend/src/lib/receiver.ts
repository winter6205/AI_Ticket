import { matchingMessages, type ReceiverMessage } from './walkthrough.ts';

type FetchReceiver = () => Promise<Response>;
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

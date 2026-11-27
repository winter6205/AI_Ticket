import { receiverResponse } from '@/lib/receiver';

export const dynamic = 'force-dynamic';
export async function GET(_request: Request, context: { params: Promise<{ticket_no:string}> }) {
  const { ticket_no } = await context.params;
  return receiverResponse(ticket_no, process.env.AUTH_MODE, () => fetch('http://feishu-mock:9000/messages', {cache:'no-store', signal: AbortSignal.timeout(3000)}));
}

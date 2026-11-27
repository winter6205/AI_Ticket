export interface ReceiverMessage { id: number; received_at: string; text: string }
export function matchingMessages(messages: ReceiverMessage[], ticketNo: string): ReceiverMessage[] {
  return messages.filter(({ text }) => text.split('\n')[0] === '【紧急工单告警】' && text.split('\n')[1] === `工单编号：${ticketNo}`);
}
export function effectiveRun<T extends {id:number; status:string}>(detail: {ticket_events: {event_type:string; payload:Record<string, unknown>}[]; analysis_runs:T[]}): T | undefined {
  const event = [...detail.ticket_events].reverse().find(e => e.event_type === 'ANALYSIS_SUCCEEDED');
  return detail.analysis_runs.find(run => run.id === event?.payload.run_id && run.status === 'SUCCEEDED');
}
export function replaceOrder(description:string, original:string, replacement:string):string {
  return description.replace(/(^|[^A-Za-z0-9])(A\d{4})(?=$|[^A-Za-z0-9])/gi, (whole, prefix:string, id:string) => id.toUpperCase() === original.toUpperCase() ? prefix + replacement : whole);
}

"use client";
import { useState } from 'react';
import type { AdminTicketDetail } from '@/lib/types';
import { effectiveRun, type ReceiverMessage } from '@/lib/walkthrough';
import { usePublicConfig } from '@/lib/usePublicConfig';

export function WalkthroughEvidence({detail}:{detail:AdminTicketDetail}) {
  const mode = usePublicConfig();
  const [observation, setObservation] = useState<{count:number; messages:ReceiverMessage[]} | 'unavailable' | null>(null);
  const run = effectiveRun(detail);
  async function observe() {
    try {
      const response = await fetch(`/receiver/${encodeURIComponent(detail.ticket_no)}`);
      if (!response.ok) { setObservation('unavailable'); return; }
      setObservation(await response.json());
    } catch {
      // EXIT: The operator can retry the observation once the receiver is reachable.
      setObservation('unavailable');
    }
  }
  return <section className="editorial-card p-6 space-y-3" aria-label="事实与接收记录">
    <h2 className="font-semibold">订单与支付证据</h2>
    <p>生效分析运行：{run ? `#${run.run_no} (ID ${run.id})` : '无可关联的成功分析证据'}</p>
    {run?.tool_calls.length ? run.tool_calls.map(call => <div key={call.id} className="rounded border p-3 text-sm"><strong>{call.tool_name} · 调用 {call.seq_no}</strong>
      {call.tool_name === 'query_payment' && Array.isArray(call.result.records) && <div><p>成功付款数：{String(call.result.successful_payment_count ?? '未知')}</p>{call.result.records.map((record: Record<string, unknown>, index:number) => <p key={index}>付款 {String(record.id)}：{typeof record.amount_cents === 'number' ? (record.amount_cents / 100).toFixed(2) : '未知'} {String(record.currency ?? '')} · {String(record.status ?? '')}</p>)}</div>}
      <details><summary>原始工具记录</summary><pre className="whitespace-pre-wrap break-all">{JSON.stringify(call.result, null, 2)}</pre></details></div>) : <p>没有可用的工具事实。</p>}
    <p>发送端状态：{detail.notification_status}</p>
    {mode === 'demo' && <div><button className="btn-secondary" onClick={observe}>查看模拟接收端记录</button>
      {observation === 'unavailable' ? <p role="status">接收端不可用，可稍后重试。</p> : observation && <div><p>接收端本次运行匹配 {observation.count} 条；重启后收件箱会清空。</p>{observation.messages.map(message => <div key={message.id}><p>{message.received_at}</p><pre className="whitespace-pre-wrap">{message.text}</pre></div>)}</div>}
    </div>}
  </section>;
}

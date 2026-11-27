"use client";
import Link from 'next/link';
import { useState } from 'react';
import { AmbiguousTransportError, createPublicTicket, fetchAdminTicketDetail, generateSubmissionId } from '@/lib/api';
import type { AdminTicketDetail, CreateTicketPayload, PublicTicketView } from '@/lib/types';
import { replaceOrder } from '@/lib/walkthrough';
import { extractOrderCandidates } from '@/lib/orderParser';
import { WalkthroughEvidence } from './WalkthroughEvidence';

type Side = { payload:CreateTicketPayload; receipt?:PublicTicketView; detail?:AdminTicketDetail; error?:string };
export function CompareTickets() {
  const [description, setDescription] = useState('订单 A1002 疑似重复扣款，请协助核查。');
  const [name, setName] = useState('示例客户');
  const [email, setEmail] = useState('demo@example.test');
  const [firstOrder, setFirstOrder] = useState('A1002');
  const [secondOrder, setSecondOrder] = useState('A1001');
  const [sides, setSides] = useState<Side[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const secondDescription = replaceOrder(description, firstOrder, secondOrder);
  async function updateSide(index:number, side:Side):Promise<void> {
    let next = {...side, error:undefined} as Side;
    try {
      if (!next.receipt) {
        const result = await createPublicTicket(next.payload);
        next = {...next, receipt:result.ticket};
        const issued = next;
        setSides(previous => previous.map((item, i) => i === index ? issued : item));
      }
      const detail = await fetchAdminTicketDetail(next.receipt!.ticket_no);
      next = {...next, detail};
    } catch (failure) {
      // EXIT: Retrying keeps the original submission key or fetches the issued receipt.
      next = {...next, error: failure instanceof AmbiguousTransportError ? failure.message : '操作未完成，请重试此侧。'};
    }
    setSides(previous => previous.map((item, i) => i === index ? next : item));
  }
  async function start() {
    if (busy) return;
    if (extractOrderCandidates(firstOrder, description).length > 1 || extractOrderCandidates(secondOrder, secondDescription).length > 1) {
      setError('描述中包含多个不同订单号，请先编辑为每次仅核查一个订单。'); return;
    }
    setError(''); setBusy(true);
    const common = {customer_name:name, customer_email:email};
    const created:Side[] = [
      {payload:{...common, submission_id:generateSubmissionId(), order_id:firstOrder, description}},
      {payload:{...common, submission_id:generateSubmissionId(), order_id:secondOrder, description:secondDescription}},
    ];
    setSides(created);
    await updateSide(0, created[0]);
    await updateSide(1, created[1]);
    setBusy(false);
  }
  async function retry(index:number) { setBusy(true); await updateSide(index, sides[index]); setBusy(false); }
  return <div className="space-y-5"><h1 className="text-2xl font-semibold">对比两张订单</h1>
    <p>此操作会创建真实工单，并可能发送通知。请先核对两次提交的内容。</p>
    <div className="editorial-card p-5 space-y-3">
      <label className="block">客户姓名<input className="editorial-input" value={name} onChange={e => setName(e.target.value)} disabled={busy || sides.length > 0}/></label>
      <label className="block">联系邮箱<input className="editorial-input" value={email} onChange={e => setEmail(e.target.value)} disabled={busy || sides.length > 0}/></label>
      <label className="block">第一张订单<input className="editorial-input" value={firstOrder} onChange={e => setFirstOrder(e.target.value)} disabled={busy || sides.length > 0}/></label>
      <label className="block">第二张订单<input className="editorial-input" value={secondOrder} onChange={e => setSecondOrder(e.target.value)} disabled={busy || sides.length > 0}/></label>
      <label className="block">投诉内容<textarea className="editorial-input" value={description} onChange={e => setDescription(e.target.value)} disabled={busy || sides.length > 0}/></label>
      <p>第二次提交内容：{secondDescription}</p>
      {error && <p role="alert">{error}</p>}
      <button className="btn-primary" disabled={busy || sides.length > 0} onClick={start}>创建并对比</button>
    </div>
    <div className="grid gap-4 md:grid-cols-2">{sides.map((side,index) => <div className="space-y-3" key={index}>
      <div className="editorial-card p-5"><h2>订单 {side.payload.order_id}</h2>
        {side.receipt && <Link className="text-celadon underline" href={`/admin/tickets/${side.receipt.ticket_no}`}>{side.receipt.ticket_no}</Link>}
        {side.detail && <><p>分析状态：{side.detail.analysis_status}{side.detail.analysis_error && ` · ${side.detail.analysis_error}`}</p><p>优先级：{side.detail.ai_priority ?? '未确定'} · 建议：{side.detail.ai_suggestion ?? '无'}</p></>}
        {side.error && <p role="alert">{side.error}</p>}
        {side.error && <button className="btn-secondary" disabled={busy} onClick={() => retry(index)}>重试此侧</button>}
      </div>{side.detail && <WalkthroughEvidence detail={side.detail}/>}</div>)}</div>
  </div>;
}

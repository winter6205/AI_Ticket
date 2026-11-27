import { notFound } from 'next/navigation';
import { CompareTickets } from '@/components/CompareTickets';
export const dynamic = 'force-dynamic';
export default function ComparePage() {
  if (process.env.AUTH_MODE === 'enterprise') notFound();
  return <CompareTickets />;
}

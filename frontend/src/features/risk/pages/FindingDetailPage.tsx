import { useState } from 'react';
import { Link, useLocation, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, Check, ExternalLink, Lightbulb, X } from 'lucide-react';
import type { FindingWithDoc } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';
import { formatDateTime, formatNumber, humanize } from '@/shared/lib/format';
import { viewerLink } from '@/shared/lib/links';
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, Label, PageSpinner, RiskBadge, StatusBadge, Textarea, toast } from '@/shared/ui';
import { findingDocumentId, useDocumentRisk, useExplain, useUpdateFindings } from '../api';

export function FindingDetailPage() {
  const { id = '' } = useParams();
  const [sp] = useSearchParams();
  const location = useLocation();
  const fromState = (location.state as { finding?: FindingWithDoc } | null)?.finding;
  const documentId = sp.get('document') ?? (fromState ? findingDocumentId(fromState) : undefined) ?? null;
  const risk = useDocumentRisk(documentId);
  const { can } = useAuth();
  const update = useUpdateFindings();
  const explain = useExplain();
  const [note, setNote] = useState('');
  const [explanation, setExplanation] = useState<string | null>(null);

  const finding = risk.data?.findings.find((f) => f.id === id) ?? fromState;

  if (!documentId && !fromState) {
    return <EmptyState title="Finding not found" description="Open findings from the findings list or a document." action={<Button asChild variant="outline"><Link to="/risk">Back to findings</Link></Button>} />;
  }
  if (risk.isPending && !finding) return <PageSpinner />;
  if (risk.error && !finding) return <ErrorState error={risk.error} onRetry={() => void risk.refetch()} />;
  if (!finding) return <EmptyState title="Finding not found" />;

  const setStatus = (status: 'confirmed' | 'dismissed') =>
    update.mutate(
      { ids: [finding.id], body: { status, note: note.trim() || undefined } },
      {
        onSuccess: (res) => {
          if (res[0]?.status === 'rejected') toast.error(res[0].reason, 'Update failed');
          else toast.success(`Finding ${status}`);
          void risk.refetch();
        },
      },
    );
  const shownExplanation = explanation ?? finding.explanation;

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <Link to="/risk" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Findings
      </Link>
      <div>
        <h1 className="text-xl font-semibold">{finding.title}</h1>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
          <RiskBadge level={finding.severity} />
          <StatusBadge status={finding.status} />
          <Badge>{humanize(finding.category)}</Badge>
          <span className="text-muted-foreground">
            {finding.code} · {humanize(finding.source)} · +{formatNumber(finding.score_contribution, 1)} risk
          </span>
        </div>
      </div>

      <Card>
        <CardHeader title="Evidence" />
        {finding.evidence.length === 0 ? (
          <EmptyState title="No evidence recorded" />
        ) : (
          <ul className="divide-y">
            {finding.evidence.map((ev, i) => (
              <li key={i} className="flex flex-col gap-2 p-4 text-sm sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0">
                  <blockquote className="border-l-2 border-primary pl-3 italic">{ev.text}</blockquote>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {ev.page_number ? `Page ${ev.page_number}` : 'No page'}
                    {ev.field_key ? ` · field ${ev.field_key}` : ''}
                  </p>
                  {ev.related_document_id && (
                    <Link className="text-xs text-primary underline" to={viewerLink(ev.related_document_id)}>
                      Related document
                    </Link>
                  )}
                </div>
                {documentId && (
                  <Button size="sm" variant="outline" asChild>
                    <Link to={viewerLink(documentId, { page: ev.page_number, bbox: ev.bbox, hl: `finding-${finding.id}-${i}` })}>
                      <ExternalLink className="h-4 w-4" aria-hidden="true" /> Open in viewer
                    </Link>
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card>
        <CardHeader
          title="Explanation"
          actions={
            !shownExplanation && (
              <Button size="sm" variant="outline" loading={explain.isPending} onClick={() => explain.mutate(finding.id, { onSuccess: (r) => setExplanation(r.explanation), onError: (e) => toast.error(e, 'Explain failed') })}>
                <Lightbulb className="h-4 w-4" aria-hidden="true" /> Explain
              </Button>
            )
          }
        />
        <p className="p-4 text-sm leading-relaxed">{shownExplanation ?? <span className="text-muted-foreground">No explanation yet. Ask the assistant to explain this finding in plain language.</span>}</p>
      </Card>

      <Card>
        <CardHeader title="Decision" />
        <div className="space-y-3 p-4 text-sm">
          {finding.status !== 'open' && (
            <p>
              {humanize(finding.status)} {finding.status_at && `on ${formatDateTime(finding.status_at)}`}
              {finding.status_by && typeof finding.status_by === 'object' && ` by ${finding.status_by.full_name}`}
              {finding.status_note && <> — “{finding.status_note}”</>}
            </p>
          )}
          {can('reviewer') && (
            <>
              <div className="space-y-1">
                <Label htmlFor="note">Note (optional)</Label>
                <Textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} rows={2} />
              </div>
              <div className="flex gap-2">
                <Button onClick={() => setStatus('confirmed')} loading={update.isPending} disabled={finding.status === 'confirmed'}>
                  <Check className="h-4 w-4" aria-hidden="true" /> Confirm
                </Button>
                <Button variant="outline" onClick={() => setStatus('dismissed')} loading={update.isPending} disabled={finding.status === 'dismissed'}>
                  <X className="h-4 w-4" aria-hidden="true" /> Dismiss
                </Button>
              </div>
            </>
          )}
        </div>
      </Card>
    </div>
  );
}

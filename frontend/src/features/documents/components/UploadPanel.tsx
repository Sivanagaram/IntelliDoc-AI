import { useState } from 'react';
import { useDropzone, type FileRejection } from 'react-dropzone';
import { Link } from 'react-router-dom';
import { CheckCircle2, Copy, UploadCloud, X, XCircle } from 'lucide-react';
import { formatBytes } from '@/shared/lib/format';
import { Badge, Button, Card, CardHeader, Input, Label, toast } from '@/shared/ui';
import { useUpload } from '../api';
import { useUploadStore, type UploadEntry } from '../store';
import { JobStepper } from './JobStepper';

export const MAX_FILE_BYTES = 50 * 1024 * 1024;
export const MAX_BATCH = 20;
const ACCEPT = {
  'application/pdf': ['.pdf'],
  'image/png': ['.png'],
  'image/jpeg': ['.jpg', '.jpeg'],
  'image/tiff': ['.tif', '.tiff'],
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
};

function chunk<T>(arr: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < arr.length; i += size) out.push(arr.slice(i, i + size));
  return out;
}

export function UploadPanel() {
  const upload = useUpload();
  const { entries, add, dismiss, clear } = useUploadStore();
  const [tags, setTags] = useState('');
  const [localRejects, setLocalRejects] = useState<{ name: string; reason: string }[]>([]);

  const onDrop = async (accepted: File[], rejections: FileRejection[]) => {
    setLocalRejects(
      rejections.map((r) => ({
        name: r.file.name,
        reason: r.errors[0]?.code === 'file-too-large' ? `Larger than ${formatBytes(MAX_FILE_BYTES)}` : r.errors[0]?.message ?? 'Not accepted',
      })),
    );
    if (!accepted.length) return;
    for (const batch of chunk(accepted, MAX_BATCH)) {
      try {
        const res = await upload.mutateAsync({ files: batch, tags });
        add(res.items);
        const queued = res.items.filter((i) => i.status === 'queued').length;
        toast.success(`${queued} of ${res.items.length} file(s) queued for processing`);
      } catch (e) {
        toast.error(e, 'Upload failed');
      }
    }
  };

  const { getRootProps, getInputProps, isDragActive, open } = useDropzone({
    onDrop: (a, r) => void onDrop(a, r),
    accept: ACCEPT,
    maxSize: MAX_FILE_BYTES,
    noClick: true,
    noKeyboard: true,
  });

  return (
    <Card>
      <CardHeader title="Upload documents" description="PDF, PNG, JPG, TIFF or DOCX · up to 50 MB each · batches of up to 20" />
      <div className="space-y-4 p-4">
        <div
          {...getRootProps()}
          className={`flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors ${isDragActive ? 'border-primary bg-primary/5' : 'border-input'}`}
        >
          <input {...getInputProps()} aria-label="Choose files to upload" data-testid="upload-input" />
          <UploadCloud className="h-8 w-8 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm">{isDragActive ? 'Drop the files here' : 'Drag and drop files here, or'}</p>
          <Button onClick={open} loading={upload.isPending}>
            Browse files
          </Button>
        </div>
        <div className="max-w-sm space-y-1.5">
          <Label htmlFor="upload-tags">Tags (optional, comma separated)</Label>
          <Input id="upload-tags" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="e.g. q4, vendor-a" />
        </div>

        {localRejects.length > 0 && (
          <ul className="space-y-1 text-sm" aria-label="Files not accepted">
            {localRejects.map((r) => (
              <li key={r.name} className="flex items-center gap-2 text-destructive">
                <XCircle className="h-4 w-4" aria-hidden="true" /> {r.name}: {r.reason}
              </li>
            ))}
          </ul>
        )}

        {entries.length > 0 && (
          <section aria-label="Upload results" className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold">Recent uploads</h3>
              <Button variant="ghost" size="sm" onClick={clear}>
                Clear
              </Button>
            </div>
            <ul className="divide-y rounded-md border">
              {entries.map((e) => (
                <UploadRow key={e.key} entry={e} onDismiss={() => dismiss(e.key)} />
              ))}
            </ul>
          </section>
        )}
      </div>
    </Card>
  );
}

function UploadRow({ entry, onDismiss }: { entry: UploadEntry; onDismiss: () => void }) {
  return (
    <li className="space-y-2 p-3" data-testid="upload-row">
      <div className="flex flex-wrap items-center gap-2">
        {entry.status === 'queued' && <CheckCircle2 className="h-4 w-4 text-green-600" aria-hidden="true" />}
        {entry.status === 'duplicate' && <Copy className="h-4 w-4 text-amber-600" aria-hidden="true" />}
        {entry.status === 'rejected' && <XCircle className="h-4 w-4 text-destructive" aria-hidden="true" />}
        <span className="min-w-0 flex-1 truncate text-sm font-medium" title={entry.filename}>
          {entry.status !== 'rejected' && entry.document_id ? (
            <Link to={`/documents/${entry.document_id}`} className="hover:underline">
              {entry.filename}
            </Link>
          ) : (
            entry.filename
          )}
        </span>
        <Badge tone={entry.status === 'queued' ? 'success' : entry.status === 'duplicate' ? 'warning' : 'critical'}>
          {entry.status === 'queued' ? 'Queued' : entry.status === 'duplicate' ? 'Duplicate' : 'Rejected'}
        </Badge>
        <Button variant="ghost" size="icon" className="h-7 w-7" aria-label={`Dismiss ${entry.filename}`} onClick={onDismiss}>
          <X className="h-4 w-4" aria-hidden="true" />
        </Button>
      </div>
      {entry.status === 'duplicate' && (
        <p className="text-xs text-muted-foreground">
          Already uploaded
          {entry.duplicate_of && (
            <>
              {' '}
              as{' '}
              <Link className="underline" to={`/documents/${entry.duplicate_of}`}>
                the existing document
              </Link>
            </>
          )}
          .
        </p>
      )}
      {entry.status === 'rejected' && <p className="text-xs text-destructive">{entry.error ?? 'File was rejected'}</p>}
      {entry.status === 'queued' && entry.job_id && <JobStepper jobId={entry.job_id} />}
    </li>
  );
}

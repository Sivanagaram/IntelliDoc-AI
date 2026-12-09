import { useEffect, useRef, useState } from 'react';
import { Pencil } from 'lucide-react';
import type { Field, FieldSchema, FieldValue } from '@/shared/api/types';
import { cn } from '@/shared/lib/cn';
import { fieldValueText, humanize } from '@/shared/lib/format';
import { Badge, Button, ConfidenceBar, Input, Textarea } from '@/shared/ui';

/** Serialise a value for the edit box. */
export function toEditText(v: FieldValue | undefined, type: FieldSchema['type']): string {
  if (v === null || v === undefined) return '';
  if (type === 'line_items' || typeof v === 'object') return JSON.stringify(v, null, 2);
  return String(v);
}

/** Parse the edit box into the typed value to PATCH. Throws with a message on bad input. */
export function parseEditText(text: string, type: FieldSchema['type']): FieldValue {
  const t = text.trim();
  if (t === '') return null;
  switch (type) {
    case 'number':
    case 'money': {
      const n = Number(t.replace(/[,\s]/g, ''));
      if (!Number.isFinite(n)) throw new Error('Enter a number');
      return n;
    }
    case 'date': {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(t)) throw new Error('Use YYYY-MM-DD');
      return t;
    }
    case 'line_items': {
      try {
        const parsed: unknown = JSON.parse(t);
        if (!Array.isArray(parsed)) throw new Error();
        return parsed;
      } catch {
        throw new Error('Line items must be a JSON array');
      }
    }
    default:
      return t;
  }
}

export function FieldEditor({
  schema,
  field,
  active,
  editing,
  saving,
  onActivate,
  onEdit,
  onCancel,
  onSave,
}: {
  schema: FieldSchema;
  field: Field | undefined;
  active: boolean;
  editing: boolean;
  saving: boolean;
  onActivate: () => void;
  onEdit: () => void;
  onCancel: () => void;
  onSave: (v: FieldValue) => void;
}) {
  const [text, setText] = useState(toEditText(field?.value, schema.type));
  const [err, setErr] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  const rowRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (editing) {
      setText(toEditText(field?.value, schema.type));
      setErr(null);
      setTimeout(() => inputRef.current?.focus(), 0);
    }
  }, [editing, field?.value, schema.type]);

  useEffect(() => {
    if (active) rowRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [active]);

  const save = () => {
    try {
      onSave(parseEditText(text, schema.type));
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Invalid value');
    }
  };
  const inputId = `field-${schema.key}`;
  const low = field?.confidence !== null && field?.confidence !== undefined && field.confidence < 0.6;

  return (
    <div ref={rowRef} className={cn('rounded-md border p-2', active ? 'border-primary ring-1 ring-primary' : 'border-transparent', low && !active && 'bg-amber-50/60 dark:bg-amber-950/30')} onClick={onActivate}>
      <div className="flex items-center gap-2 text-xs text-muted-foreground">
        <label htmlFor={inputId} className="font-medium">
          {schema.label || humanize(schema.key)}
        </label>
        {schema.required && <span className="text-destructive">*</span>}
        {field?.is_manual && <Badge tone="info">Edited</Badge>}
        {low && <Badge tone="warning">Low confidence</Badge>}
        <span className="ml-auto">
          <ConfidenceBar value={field?.confidence} />
        </span>
      </div>
      {editing ? (
        <div className="mt-1.5 space-y-1.5">
          {schema.type === 'line_items' ? (
            <Textarea
              id={inputId}
              ref={inputRef}
              rows={5}
              className="font-mono text-xs"
              value={text}
              onChange={(e) => setText(e.target.value)}
              aria-invalid={Boolean(err)}
              onKeyDown={(e) => {
                if (e.key === 'Escape') onCancel();
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) save();
              }}
            />
          ) : (
            <Input
              id={inputId}
              ref={inputRef}
              type={schema.type === 'date' ? 'date' : 'text'}
              inputMode={schema.type === 'number' || schema.type === 'money' ? 'decimal' : undefined}
              value={text}
              onChange={(e) => setText(e.target.value)}
              aria-invalid={Boolean(err)}
              onKeyDown={(e) => {
                if (e.key === 'Escape') onCancel();
                if (e.key === 'Enter') save();
              }}
            />
          )}
          {err && (
            <p role="alert" className="text-xs text-destructive">
              {err}
            </p>
          )}
          <div className="flex gap-2">
            <Button size="sm" onClick={save} loading={saving}>
              Save
            </Button>
            <Button size="sm" variant="ghost" onClick={onCancel}>
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-1 flex items-start justify-between gap-2">
          <span id={inputId} className="min-w-0 whitespace-pre-wrap break-words text-sm">
            {fieldValueText(field?.value)}
          </span>
          <Button size="icon" variant="ghost" className="h-7 w-7 shrink-0" aria-label={`Edit ${schema.label || schema.key}`} onClick={(e) => { e.stopPropagation(); onEdit(); }}>
            <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>
        </div>
      )}
    </div>
  );
}

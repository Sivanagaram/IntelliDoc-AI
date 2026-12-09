import * as D from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

export interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  footer?: ReactNode;
  className?: string;
}

export function Dialog({ open, onOpenChange, title, description, children, footer, className }: DialogProps) {
  const noDesc = description ? {} : { 'aria-describedby': undefined };
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-50 bg-black/50" />
        <D.Content
          className={cn(
            'fixed left-1/2 top-1/2 z-50 max-h-[90vh] w-[calc(100vw-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-lg border bg-card p-5 text-card-foreground shadow-lg',
            className,
          )}
          {...noDesc}
        >
          <div className="mb-4 flex items-start justify-between gap-4">
            <div>
              <D.Title className="text-lg font-semibold">{title}</D.Title>
              {description && <D.Description className="mt-1 text-sm text-muted-foreground">{description}</D.Description>}
            </div>
            <D.Close className="rounded-md p-1 hover:bg-accent" aria-label="Close">
              <X className="h-4 w-4" aria-hidden="true" />
            </D.Close>
          </div>
          {children}
          {footer && <div className="mt-5 flex flex-wrap justify-end gap-2">{footer}</div>}
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}

export interface SheetProps extends Omit<DialogProps, 'footer'> {
  side?: 'left' | 'right';
}

/** Side drawer built on Radix Dialog (focus trap, Esc to close). */
export function Sheet({ open, onOpenChange, title, description, children, side = 'right', className }: SheetProps) {
  const noDesc = description ? {} : { 'aria-describedby': undefined };
  return (
    <D.Root open={open} onOpenChange={onOpenChange}>
      <D.Portal>
        <D.Overlay className="fixed inset-0 z-50 bg-black/50" />
        <D.Content
          className={cn(
            'fixed top-0 z-50 flex h-full w-[min(18rem,85vw)] flex-col overflow-y-auto border bg-card p-4 text-card-foreground shadow-lg',
            side === 'left' ? 'left-0' : 'right-0',
            className,
          )}
          {...noDesc}
        >
          <div className="mb-3 flex items-center justify-between">
            <D.Title className="text-base font-semibold">{title}</D.Title>
            <D.Close className="rounded-md p-1 hover:bg-accent" aria-label="Close">
              <X className="h-4 w-4" aria-hidden="true" />
            </D.Close>
          </div>
          {description && <D.Description className="mb-3 text-sm text-muted-foreground">{description}</D.Description>}
          {children}
        </D.Content>
      </D.Portal>
    </D.Root>
  );
}

/** Confirm dialog for destructive actions. */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel = 'Confirm',
  destructive,
  loading,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  confirmLabel?: string;
  destructive?: boolean;
  loading?: boolean;
  onConfirm: () => void;
}) {
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      description={description}
      footer={
        <>
          <button type="button" className="h-9 rounded-md border border-input px-4 text-sm hover:bg-accent" onClick={() => onOpenChange(false)}>
            Cancel
          </button>
          <button
            type="button"
            disabled={loading}
            className={cn(
              'h-9 rounded-md px-4 text-sm font-medium disabled:opacity-50',
              destructive ? 'bg-destructive text-destructive-foreground' : 'bg-primary text-primary-foreground',
            )}
            onClick={onConfirm}
          >
            {confirmLabel}
          </button>
        </>
      }
    />
  );
}

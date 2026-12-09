import * as T from '@radix-ui/react-tabs';
import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

export interface TabItem {
  value: string;
  label: ReactNode;
  content: ReactNode;
}

export function Tabs({
  items,
  value,
  onValueChange,
  defaultValue,
  className,
  label,
}: {
  items: TabItem[];
  value?: string;
  onValueChange?: (v: string) => void;
  defaultValue?: string;
  className?: string;
  label: string;
}) {
  return (
    <T.Root
      value={value}
      onValueChange={onValueChange}
      defaultValue={defaultValue ?? items[0]?.value}
      className={cn('flex min-h-0 flex-col', className)}
    >
      <T.List aria-label={label} className="flex shrink-0 gap-1 overflow-x-auto border-b">
        {items.map((it) => (
          <T.Trigger
            key={it.value}
            value={it.value}
            className="whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-sm text-muted-foreground hover:text-foreground data-[state=active]:border-primary data-[state=active]:font-medium data-[state=active]:text-foreground"
          >
            {it.label}
          </T.Trigger>
        ))}
      </T.List>
      {items.map((it) => (
        <T.Content key={it.value} value={it.value} className="min-h-0 flex-1 overflow-y-auto pt-3">
          {it.content}
        </T.Content>
      ))}
    </T.Root>
  );
}

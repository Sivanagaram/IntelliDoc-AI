import { useId } from 'react';
import type { DateRange } from '@/shared/hooks/useDateRange';
import { defaultRange } from '@/shared/hooks/useDateRange';
import { cn } from '@/shared/lib/cn';
import { Input, Label } from './input';

const PRESETS = [7, 30, 90] as const;

export function DateRangePicker({ value, onChange, className }: { value: DateRange; onChange: (r: DateRange) => void; className?: string }) {
  const id = useId();
  return (
    <fieldset className={cn('flex min-w-0 max-w-full flex-wrap items-end gap-2', className)}>
      <legend className="sr-only">Date range</legend>
      <div className="flex w-full gap-1 sm:w-auto" role="group" aria-label="Quick ranges">
        {PRESETS.map((d) => {
          const r = defaultRange(d);
          const active = r.from === value.from && r.to === value.to;
          return (
            <button
              key={d}
              type="button"
              aria-pressed={active}
              onClick={() => onChange(r)}
              className={cn('h-9 rounded-md border px-2.5 text-xs', active ? 'border-primary bg-primary text-primary-foreground' : 'border-input hover:bg-accent')}
            >
              {d}d
            </button>
          );
        })}
      </div>
      <div className="min-w-0 flex-1 space-y-1 sm:flex-none">
        <Label htmlFor={`${id}-from`} className="text-xs">
          From
        </Label>
        <Input
          id={`${id}-from`}
          type="date"
          value={value.from}
          max={value.to || undefined}
          onChange={(e) => onChange({ ...value, from: e.target.value })}
          className="w-full min-w-0 sm:w-[9.5rem]"
        />
      </div>
      <div className="min-w-0 flex-1 space-y-1 sm:flex-none">
        <Label htmlFor={`${id}-to`} className="text-xs">
          To
        </Label>
        <Input
          id={`${id}-to`}
          type="date"
          value={value.to}
          min={value.from || undefined}
          onChange={(e) => onChange({ ...value, to: e.target.value })}
          className="w-full min-w-0 sm:w-[9.5rem]"
        />
      </div>
    </fieldset>
  );
}

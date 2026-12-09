import { forwardRef, type SelectHTMLAttributes } from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from '@/shared/lib/cn';

export interface SelectOption {
  value: string;
  label: string;
}

export interface SelectProps extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'children'> {
  options: readonly SelectOption[];
  /** Adds a first option with an empty value (e.g. "All"). */
  placeholder?: string;
  wrapperClassName?: string;
}

/** Native select: fully accessible and mobile-friendly, styled to match the system. */
export const Select = forwardRef<HTMLSelectElement, SelectProps>(({ className, wrapperClassName, options, placeholder, ...props }, ref) => (
  <div className={cn('relative', wrapperClassName)}>
    <select
      ref={ref}
      className={cn(
        'h-9 w-full appearance-none rounded-md border border-input bg-background py-1.5 pl-3 pr-8 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50',
        className,
      )}
      {...props}
    >
      {placeholder !== undefined && <option value="">{placeholder}</option>}
      {options.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
    </select>
    <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
  </div>
));
Select.displayName = 'Select';

export function enumOptions<T extends string>(values: readonly T[], label: (v: T) => string): SelectOption[] {
  return values.map((v) => ({ value: v, label: label(v) }));
}

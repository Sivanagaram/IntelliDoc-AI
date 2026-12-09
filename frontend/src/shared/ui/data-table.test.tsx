import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DataTable } from './data-table';

describe('DataTable', () => {
  it('scrolls horizontally inside its own positioned container (no page-level overflow)', () => {
    render(
      <DataTable
        caption="Jobs"
        rows={[{ id: 'a' }]}
        getRowId={(r) => r.id}
        columns={[{ key: 'x', header: 'X', cell: () => <span className="sr-only">hidden label</span> }]}
      />,
    );
    const scroller = screen.getByTestId('table-scroll');
    // `relative` keeps absolutely-positioned sr-only descendants inside the scroll box;
    // without it they escape and widen the document (seen on /admin/jobs at 768 px).
    expect(scroller).toHaveClass('overflow-x-auto', 'relative');
    expect(scroller.parentElement).toHaveClass('min-w-0');
    expect(scroller).toContainElement(screen.getByText('hidden label'));
  });
});

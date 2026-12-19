import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import DateRangeSelector from '../src/components/ui/DateRangeSelector';

describe('DateRangeSelector', () => {
  it('steps single-day selection backward and forward with arrow buttons', () => {
    const onChange = vi.fn();
    render(
      <DateRangeSelector
        preset="custom"
        value={{ startDate: '2026-12-19', endDate: '2026-12-19' }}
        onChange={onChange}
      />
    );

    fireEvent.click(screen.getByLabelText('Previous day'));
    expect(onChange).toHaveBeenLastCalledWith({
      preset: 'custom',
      range: { startDate: '2026-12-18', endDate: '2026-12-18' },
    });

    fireEvent.click(screen.getByLabelText('Next day'));
    expect(onChange).toHaveBeenLastCalledWith({
      preset: 'custom',
      range: { startDate: '2026-12-20', endDate: '2026-12-20' },
    });
  });

  it('hides day-step arrows when a multi-day range is selected and exposes quick ranges in popover', () => {
    const onChange = vi.fn();
    render(
      <DateRangeSelector
        preset="last_7_days"
        value={{ startDate: '2026-12-13', endDate: '2026-12-19' }}
        onChange={onChange}
      />
    );

    expect(screen.queryByLabelText('Previous day')).toBeNull();
    expect(screen.queryByLabelText('Next day')).toBeNull();

    // Open popover
    fireEvent.click(screen.getByRole('button'));
    expect(screen.getByText('Yesterday')).toBeTruthy();
    expect(screen.getByText('This Month')).toBeTruthy();
    expect(screen.getByText('11th → 10th')).toBeTruthy();

    fireEvent.click(screen.getByText('11th → 10th'));
    expect(onChange).toHaveBeenCalledTimes(1);
    const callArg = onChange.mock.calls[0][0];
    expect(callArg.preset).toBe('custom');
    expect(callArg.range.startDate).toMatch(/-11$/);
    expect(callArg.range.endDate).toMatch(/-10$/);
  });
});

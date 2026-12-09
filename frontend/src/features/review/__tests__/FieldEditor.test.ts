import { describe, expect, it } from 'vitest';
import { parseEditText, toEditText } from '../components/FieldEditor';

describe('field value parsing', () => {
  it('parses typed values for PATCH', () => {
    expect(parseEditText('1,234.50', 'money')).toBe(1234.5);
    expect(parseEditText('2026-12-31', 'date')).toBe('2026-12-31');
    expect(parseEditText('  ACME Ltd ', 'string')).toBe('ACME Ltd');
    expect(parseEditText('', 'number')).toBeNull();
    expect(parseEditText('[{"qty":2}]', 'line_items')).toEqual([{ qty: 2 }]);
  });
  it('rejects invalid input', () => {
    expect(() => parseEditText('abc', 'number')).toThrow('Enter a number');
    expect(() => parseEditText('31/12/2026', 'date')).toThrow('YYYY-MM-DD');
    expect(() => parseEditText('{"a":1}', 'line_items')).toThrow('JSON array');
  });
  it('serialises values for editing', () => {
    expect(toEditText(12.5, 'money')).toBe('12.5');
    expect(toEditText(null, 'string')).toBe('');
    expect(toEditText([{ a: 1 }], 'line_items')).toContain('"a": 1');
  });
});

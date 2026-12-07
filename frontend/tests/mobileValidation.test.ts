import { describe, it, expect } from 'vitest';
import {
  normalizeMobileNumber,
  isValidMobileNumber,
  getMobileNumberError,
} from '../src/lib/validation';

describe('mobile number validation', () => {
  it('normalizes spaces, hyphens, and parentheses', () => {
    expect(normalizeMobileNumber(' 98765-43210 ')).toBe('9876543210');
    expect(normalizeMobileNumber('+91 (98765) 43210')).toBe('+919876543210');
  });

  it('accepts valid 10-digit Indian mobile numbers with or without +91', () => {
    expect(isValidMobileNumber('9876543210')).toBe(true);
    expect(isValidMobileNumber('6123456789')).toBe(true);
    expect(isValidMobileNumber('+919876543210')).toBe(true);
    expect(isValidMobileNumber('+91 98765 43210')).toBe(true);
  });

  it('rejects invalid mobile numbers', () => {
    expect(isValidMobileNumber('')).toBe(false);
    expect(isValidMobileNumber('1234567890')).toBe(false);
    expect(isValidMobileNumber('5876543210')).toBe(false);
    expect(isValidMobileNumber('98765')).toBe(false);
    expect(isValidMobileNumber('98765432101')).toBe(false);
    expect(isValidMobileNumber('98765abcde')).toBe(false);
  });

  it('returns appropriate error messages for optional and required fields', () => {
    expect(getMobileNumberError('')).toBeNull();
    expect(getMobileNumberError('   ')).toBeNull();
    expect(getMobileNumberError('', { required: true })).toBe('Mobile number is required');
    expect(getMobileNumberError('12345')).toBe('Enter a valid 10-digit mobile number');
    expect(getMobileNumberError('9876543210')).toBeNull();
    expect(getMobileNumberError('+91 98765-43210', { required: true })).toBeNull();
  });
});

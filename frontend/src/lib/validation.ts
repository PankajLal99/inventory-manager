/**
 * Shared mobile number validation utilities.
 * Matches backend Indian 10-digit mobile format: optional +91 prefix followed by [6-9]\d{9}.
 */

const INDIAN_MOBILE_REGEX = /^(\+91)?[6-9]\d{9}$/;

/** Strip whitespace, parentheses, and hyphens from a mobile number string. */
export function normalizeMobileNumber(value: string): string {
  return String(value || '').trim().replace(/[\s()-]/g, '');
}

/** Return true if the value is a valid 10-digit Indian mobile number (with optional +91). */
export function isValidMobileNumber(value: string): boolean {
  const cleaned = normalizeMobileNumber(value);
  return INDIAN_MOBILE_REGEX.test(cleaned);
}

/**
 * Return a validation error message for a mobile number field, or null when valid.
 * Empty values are allowed unless `options.required` is true.
 */
export function getMobileNumberError(
  value: string,
  options?: { required?: boolean }
): string | null {
  const trimmed = String(value || '').trim();
  if (!trimmed) {
    return options?.required ? 'Mobile number is required' : null;
  }
  if (!isValidMobileNumber(trimmed)) {
    return 'Enter a valid 10-digit mobile number';
  }
  return null;
}

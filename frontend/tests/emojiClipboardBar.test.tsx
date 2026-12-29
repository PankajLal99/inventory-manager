import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import EmojiClipboardBar from '../src/components/ui/EmojiClipboardBar';
import { EMOJI_FILTER_OPTIONS } from '../src/components/ui/EmojiFilterBar';

const toastMock = vi.fn();

vi.mock('../src/lib/toast', () => ({
  toast: (...args: unknown[]) => toastMock(...args),
}));

afterEach(() => {
  cleanup();
  toastMock.mockReset();
  vi.restoreAllMocks();
});

describe('EmojiClipboardBar', () => {
  it('renders all shop marker emojis in a toolbar', () => {
    render(<EmojiClipboardBar />);
    expect(screen.getByRole('toolbar', { name: /copy emoji to clipboard/i })).toBeInTheDocument();
    for (const opt of EMOJI_FILTER_OPTIONS) {
      expect(
        screen.getByRole('button', { name: new RegExp(`Copy ${opt.label} emoji`, 'i') })
      ).toBeInTheDocument();
    }
  });

  it('copies the clicked emoji to clipboard and shows a toast', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });

    render(<EmojiClipboardBar />);
    const heartBtn = screen.getByRole('button', { name: /Copy Heart emoji/i });
    fireEvent.click(heartBtn);

    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith('❤️');
      expect(toastMock).toHaveBeenCalledWith('Copied ❤️ (Heart)', 'success', 1500);
    });
  });

  it('falls back to document.execCommand when navigator.clipboard is unavailable', async () => {
    Object.defineProperty(navigator, 'clipboard', {
      value: undefined,
      configurable: true,
    });
    const execCommand = vi.fn().mockReturnValue(true);
    Object.defineProperty(document, 'execCommand', {
      value: execCommand,
      configurable: true,
    });

    render(<EmojiClipboardBar />);
    const tickBtn = screen.getByRole('button', { name: /Copy Tick emoji/i });
    fireEvent.click(tickBtn);

    await waitFor(() => {
      expect(execCommand).toHaveBeenCalledWith('copy');
      expect(toastMock).toHaveBeenCalledWith('Copied ✅ (Tick)', 'success', 1500);
    });
  });
});

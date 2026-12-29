import { useEffect, useRef, useState } from 'react';
import { EMOJI_FILTER_OPTIONS } from './EmojiFilterBar';
import { toast } from '../../lib/toast';

interface EmojiClipboardBarProps {
  className?: string;
}

async function copyTextToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator?.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to execCommand fallback (e.g. non-HTTPS LAN origins)
  }

  try {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.left = '-9999px';
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export default function EmojiClipboardBar({ className = '' }: EmojiClipboardBarProps) {
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const handleCopy = async (id: string, emoji: string, label: string) => {
    const ok = await copyTextToClipboard(emoji);
    if (!ok) {
      toast(`Could not copy ${emoji} to clipboard`, 'error', 2000);
      return;
    }

    setCopiedId(id);
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
    }
    timerRef.current = window.setTimeout(() => {
      setCopiedId(null);
      timerRef.current = null;
    }, 1200);

    toast(`Copied ${emoji} (${label})`, 'success', 1500);
  };

  return (
    <div
      role="toolbar"
      aria-label="Copy emoji to clipboard"
      className={`inline-flex items-center gap-0.5 sm:gap-1 px-1.5 py-1 rounded-full bg-gray-100/90 border border-gray-200/80 shadow-inner ${className}`}
    >
      {EMOJI_FILTER_OPTIONS.map((opt) => {
        const isCopied = copiedId === opt.id;
        return (
          <button
            key={opt.id}
            type="button"
            onClick={() => void handleCopy(opt.id, opt.emoji, opt.label)}
            title={`Copy ${opt.label} (${opt.emoji})`}
            aria-label={`Copy ${opt.label} emoji ${opt.emoji}`}
            className={`inline-flex items-center justify-center w-7 h-7 sm:w-8 sm:h-8 rounded-full text-sm sm:text-base transition-all duration-150 select-none ${
              isCopied
                ? 'bg-emerald-100 ring-2 ring-emerald-400 scale-105'
                : 'hover:bg-white hover:shadow-sm active:scale-95'
            }`}
          >
            <span aria-hidden>{opt.emoji}</span>
          </button>
        );
      })}
    </div>
  );
}

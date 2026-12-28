import { EMOJI_FILTER_OPTIONS } from './EmojiFilterBar';

interface EmojiQuickInsertProps {
  value: string;
  onChange: (nextValue: string) => void;
  className?: string;
  label?: string;
}

/**
 * Laptop-friendly one-click emoji tap bar: appends/inserts shop marker emojis
 * into Product Name, Customer Name, and Purchase Product Name inputs (and copies
 * to clipboard as a bonus convenience).
 */
export default function EmojiQuickInsert({
  value,
  onChange,
  className = '',
  label = 'Add:',
}: EmojiQuickInsertProps) {
  const handleInsert = (emoji: string) => {
    const next = value ? `${value.trimEnd()} ${emoji}` : emoji;
    onChange(next);
    if (navigator?.clipboard?.writeText) {
      navigator.clipboard.writeText(emoji).catch(() => {});
    }
  };

  return (
    <div className={`flex flex-wrap items-center gap-1 mt-1 ${className}`}>
      {label && <span className="text-[11px] font-medium text-gray-500 mr-0.5">{label}</span>}
      {EMOJI_FILTER_OPTIONS.map((opt) => (
        <button
          key={opt.id}
          type="button"
          onClick={() => handleInsert(opt.emoji)}
          title={`Tap to insert ${opt.label} (${opt.emoji})`}
          className="inline-flex items-center justify-center px-1.5 py-0.5 text-xs rounded border border-gray-200 bg-white hover:bg-blue-50 hover:border-blue-300 transition-colors leading-none"
        >
          <span aria-hidden>{opt.emoji}</span>
        </button>
      ))}
    </div>
  );
}

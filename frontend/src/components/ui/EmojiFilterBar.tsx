export const EMOJI_FILTER_OPTIONS = [
  { id: 'heart', emoji: '❤️', label: 'Heart' },
  { id: 'cross', emoji: '❌', label: 'Cross' },
  { id: 'tick', emoji: '✅', label: 'Tick' },
  { id: 'star', emoji: '⭐', label: 'Star' },
  { id: 'warning', emoji: '⚠️', label: 'Alert' },
] as const;

interface EmojiFilterBarProps {
  value: string;
  onChange: (value: string) => void;
  className?: string;
}

export default function EmojiFilterBar({
  value,
  onChange,
  className = '',
}: EmojiFilterBarProps) {
  return (
    <div className={`flex flex-wrap items-center gap-1.5 ${className}`}>
      <span className="text-xs font-medium text-gray-500 mr-1">Emoji:</span>
      <button
        type="button"
        onClick={() => onChange('')}
        className={`px-2.5 py-1 rounded-full text-xs font-medium border transition-colors ${
          !value
            ? 'bg-blue-600 text-white border-blue-600'
            : 'bg-white text-gray-600 border-gray-200 hover:bg-gray-50'
        }`}
      >
        All
      </button>
      {EMOJI_FILTER_OPTIONS.map((opt) => {
        const active = value === opt.id;
        return (
          <button
            key={opt.id}
            type="button"
            onClick={() => {
              onChange(active ? '' : opt.id);
              if (navigator?.clipboard?.writeText) {
                navigator.clipboard.writeText(opt.emoji).catch(() => {});
              }
            }}
            title={`Click to filter & copy ${opt.label} (${opt.emoji})`}
            aria-pressed={active}
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium border transition-colors ${
              active
                ? 'bg-blue-50 text-blue-700 border-blue-400 ring-1 ring-blue-300'
                : 'bg-white text-gray-700 border-gray-200 hover:bg-gray-50'
            }`}
          >
            <span aria-hidden>{opt.emoji}</span>
            <span>{opt.label}</span>
          </button>
        );
      })}
    </div>
  );
}

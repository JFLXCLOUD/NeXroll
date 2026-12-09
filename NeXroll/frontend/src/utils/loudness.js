// Library > Loudness: labels and choices for GET /loudness items (see
// backend/loudness.py for what each field means).

export const DEFAULT_TARGET = -24;

export const TARGET_CHOICES = [
  { value: -16, label: '-16 LUFS (loud)' },
  { value: -18, label: '-18 LUFS' },
  { value: -20, label: '-20 LUFS' },
  { value: -23, label: '-23 LUFS (European TV)' },
  { value: -24, label: '-24 LUFS (recommended)' },
  { value: -27, label: '-27 LUFS (quiet)' },
];

// The meter's scale, in LUFS. Values outside it sit at the ends.
export const METER_MIN = -40;
export const METER_MAX = -8;

export function formatLufs(value) {
  return typeof value === 'number' && Number.isFinite(value) ? `${value.toFixed(1)} LUFS` : '';
}

export function targetChoices(target) {
  if (TARGET_CHOICES.some(choice => choice.value === target) || typeof target !== 'number') return TARGET_CHOICES;
  return [...TARGET_CHOICES, { value: target, label: `${target} LUFS` }].sort((a, b) => b.value - a.value);
}

export const STATUS_LABELS = {
  loud: 'Too loud',
  quiet: 'Too quiet',
  ok: 'On target',
  silent: 'No sound',
  unmeasured: 'Not measured yet',
  error: "Can't measure",
  missing: 'File missing',
};

export function statusLabel(item) {
  return STATUS_LABELS[item?.status] || 'Unknown';
}

export function differenceText(item) {
  const diff = item?.difference;
  if (typeof diff !== 'number') return '';
  if (item.status === 'ok') return 'On target';
  const amount = Math.abs(diff).toFixed(1);
  return diff > 0 ? `${amount} dB too loud` : `${amount} dB too quiet`;
}

// Leveling this item would change something: it can be leveled, it is off
// target, and it isn't already leveled to this target (a quiet one whose
// peaks stopped it short stays quiet).
export function needsLeveling(item, target) {
  if (!item || !item.can_level) return false;
  if (item.leveled && item.leveled_target === target) return false;
  if (item.leveled) return true; // leveled to another target
  return item.status === 'loud' || item.status === 'quiet';
}

export function canLevel(item, target) {
  if (!item || !item.can_level) return false;
  return !(item.leveled && item.leveled_target === target);
}

export function meterPercent(lufs) {
  if (typeof lufs !== 'number' || !Number.isFinite(lufs)) return null;
  const clamped = Math.min(METER_MAX, Math.max(METER_MIN, lufs));
  return ((clamped - METER_MIN) / (METER_MAX - METER_MIN)) * 100;
}

export const FILTERS = [
  { value: 'all', label: 'All prerolls' },
  { value: 'off', label: 'Off target' },
  { value: 'loud', label: 'Too loud' },
  { value: 'quiet', label: 'Too quiet' },
  { value: 'ok', label: 'On target' },
  { value: 'leveled', label: 'Leveled' },
  { value: 'other', label: 'Not measured or no sound' },
];

export function matchesFilter(item, filter) {
  switch (filter) {
    case 'off': return item.status === 'loud' || item.status === 'quiet';
    case 'loud': case 'quiet': case 'ok': return item.status === filter;
    case 'leveled': return Boolean(item.leveled);
    case 'other': return !['loud', 'quiet', 'ok'].includes(item.status);
    default: return true;
  }
}

export function jobSummary(job) {
  if (!job) return '';
  const counts = job.counts || {};
  const parts = [];
  if (counts.leveled) parts.push(`${counts.leveled} leveled`);
  if (counts.restored) parts.push(`${counts.restored} restored`);
  if (counts.skipped) parts.push(`${counts.skipped} skipped`);
  if (counts.failed) parts.push(`${counts.failed} failed`);
  return parts.join(', ');
}

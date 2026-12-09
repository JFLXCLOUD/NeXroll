import {
  canLevel, differenceText, formatLufs, jobSummary, matchesFilter, meterPercent, needsLeveling,
  statusLabel, targetChoices, TARGET_CHOICES,
} from './loudness';

test('loudness values read as LUFS with one decimal', () => {
  expect(formatLufs(-23.456)).toBe('-23.5 LUFS');
  expect(formatLufs(null)).toBe('');
  expect(formatLufs(Number.NaN)).toBe('');
});

test('a saved target that is not a preset still shows in the list', () => {
  expect(targetChoices(-24)).toBe(TARGET_CHOICES);
  const choices = targetChoices(-21);
  expect(choices.map(c => c.value)).toEqual([-16, -18, -20, -21, -23, -24, -27]);
});

test('the difference says louder or quieter in dB', () => {
  expect(differenceText({ status: 'loud', difference: 6.24 })).toBe('6.2 dB too loud');
  expect(differenceText({ status: 'quiet', difference: -3 })).toBe('3.0 dB too quiet');
  expect(differenceText({ status: 'ok', difference: 0.4 })).toBe('On target');
  expect(differenceText({ status: 'unmeasured', difference: null })).toBe('');
  expect(statusLabel({ status: 'silent' })).toBe('No sound');
  expect(statusLabel({})).toBe('Unknown');
});

test('only off-target prerolls that can be leveled need leveling', () => {
  expect(needsLeveling({ can_level: true, status: 'loud' }, -24)).toBe(true);
  expect(needsLeveling({ can_level: true, status: 'quiet' }, -24)).toBe(true);
  expect(needsLeveling({ can_level: true, status: 'ok' }, -24)).toBe(false);
  expect(needsLeveling({ can_level: false, status: 'loud' }, -24)).toBe(false);
  // Leveled to this target already, even if its peaks left it quiet.
  expect(needsLeveling({ can_level: true, status: 'quiet', leveled: true, leveled_target: -24 }, -24)).toBe(false);
  // Leveled to another target: Level moves it to the new one.
  expect(needsLeveling({ can_level: true, status: 'ok', leveled: true, leveled_target: -20 }, -24)).toBe(true);
  expect(canLevel({ can_level: true, status: 'ok' }, -24)).toBe(true);
  expect(canLevel({ can_level: true, leveled: true, leveled_target: -24 }, -24)).toBe(false);
});

test('the meter clamps to its scale', () => {
  expect(meterPercent(-40)).toBe(0);
  expect(meterPercent(-8)).toBe(100);
  expect(meterPercent(-60)).toBe(0);
  expect(meterPercent(0)).toBe(100);
  expect(meterPercent(-24)).toBe(50);
  expect(meterPercent(null)).toBeNull();
});

test('filters and the job summary', () => {
  const loud = { status: 'loud' };
  const silent = { status: 'silent' };
  const leveled = { status: 'ok', leveled: true };
  expect(matchesFilter(loud, 'off')).toBe(true);
  expect(matchesFilter(leveled, 'off')).toBe(false);
  expect(matchesFilter(leveled, 'leveled')).toBe(true);
  expect(matchesFilter(silent, 'other')).toBe(true);
  expect(matchesFilter(loud, 'other')).toBe(false);
  expect(matchesFilter(silent, 'all')).toBe(true);
  expect(jobSummary({ counts: { leveled: 3, failed: 1 } })).toBe('3 leveled, 1 failed');
  expect(jobSummary(null)).toBe('');
});

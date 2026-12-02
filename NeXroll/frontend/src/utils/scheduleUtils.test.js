import {
  buildBlendBothChanges,
  buildRecurrencePattern,
  describeNthWeekdays,
  formatRunWindow,
  matchesNthWeekday,
  getScheduleEditorRecurrence,
  getScheduleStorageDates,
  getScheduleTimingProblem,
  mergeScheduleRecurrence,
  scheduleIntervalsOnDay,
  evaluateScheduleTimeSegments,
  getAnchoredTimeRangeOverlap,
  hasSamePriorityTimeOverlap,
  isEffectiveBlendPair,
  isYearlyOrHolidayScheduleActiveOnDay,
  normalizeScheduleDateForStorage,
  priorityToBeatExclusive,
  timeRangesOverlap,
  yearlyOrHolidayDateRangesOverlap,
  isUpcomingSchedule
} from './scheduleUtils';

describe('schedule upgrade and editor compatibility', () => {
  test('timing step rejects incomplete choices before advancing', () => {
    expect(getScheduleTimingProblem({ type: 'monthly' })).toMatch(/month/);
    expect(getScheduleTimingProblem({ type: 'monthly' }, { selectedMonths: [10] })).toMatch(/day/);
    expect(getScheduleTimingProblem({ type: 'daily', start_date: '2026-10-01' })).toBeNull();
    expect(getScheduleTimingProblem({ type: 'holiday', start_date: '2026-12-25', holiday_country: 'US' })).toMatch(/both/);
    expect(getScheduleTimingProblem({ type: 'monthly', start_date: '2026-12-01', end_date: '2026-10-01' })).toMatch(/after/);
  });
  test('legacy monthly keeps actual date bounds and fills omitted month filters', () => {
    const legacy = { type: 'monthly', start_date: '2024-06-10T18:00', end_date: '2028-10-20T22:00', recurrence_pattern: '{"monthDays":["15"]}' };
    expect(getScheduleStorageDates(legacy)).toEqual({ start_date: legacy.start_date, end_date: legacy.end_date });
    expect(getScheduleEditorRecurrence(legacy).selectedMonths).toHaveLength(12);
    expect(getScheduleEditorRecurrence(legacy).monthDays).toEqual([15]);
  });
  test('missing weekly and monthly filters preserve all-days semantics', () => {
    expect(getScheduleEditorRecurrence({ type: 'weekly' }).weekDays).toHaveLength(7);
    expect(getScheduleEditorRecurrence({ type: 'monthly' }).monthDays).toHaveLength(31);
  });
  test('holiday daily hours survive save and unexposed restrictions survive edits', () => {
    const pattern = buildRecurrencePattern({ type: 'holiday', timeRange: { start: '22:00', end: '03:00' } });
    expect(pattern.timeRange.end).toBe('03:00');
    expect(mergeScheduleRecurrence('weekly', { weekDays: ['friday'] }, { type: 'weekly', recurrence_pattern: '{"months":[10],"weekDays":["monday"],"timeRange":{"start":"18:00"}}' }))
      .toEqual({ months: [10], weekDays: ['friday'] });
  });
});

describe('calendar matches playback windows', () => {
  const weekly = { type: 'weekly', start_date: '2026-01-01T00:00', recurrence_pattern: '{"weekDays":["friday"],"timeRange":{"start":"22:00","end":"03:00"}}' };
  test('Friday night appears on Saturday morning, never Friday morning', () => {
    expect(scheduleIntervalsOnDay(weekly, new Date(2026, 8, 25))).toEqual([[1320, 1440]]);
    expect(scheduleIntervalsOnDay(weekly, new Date(2026, 8, 26))).toEqual([[0, 181]]);
    expect(scheduleIntervalsOnDay(weekly, new Date(2026, 8, 27))).toEqual([]);
  });
  test('calendar respects finite first and last day times', () => {
    const daily = { type: 'daily', start_date: '2026-09-24T18:00', end_date: '2026-09-25T03:00' };
    expect(scheduleIntervalsOnDay(daily, new Date(2026, 8, 24))).toEqual([[1080, 1440]]);
    expect(scheduleIntervalsOnDay(daily, new Date(2026, 8, 25))).toEqual([[0, 181]]);
    expect(scheduleIntervalsOnDay(daily, new Date(2026, 8, 26))).toEqual([]);
  });
  test('month-end overnight follows its starting month and day', () => {
    const monthly = { ...weekly, type: 'monthly', recurrence_pattern: '{"months":[1],"monthDays":[31],"timeRange":{"start":"22:00","end":"03:00"}}' };
    expect(scheduleIntervalsOnDay(monthly, new Date(2027, 1, 1))).toEqual([[0, 181]]);
    expect(scheduleIntervalsOnDay(monthly, new Date(2027, 0, 31))).toEqual([[1320, 1440]]);
  });
  test('moving holidays use server-resolved next date and preserve first year', () => {
    const holiday = { type: 'holiday', start_date: '2026-11-26T00:00', end_date: '2026-11-26T23:59', holiday_name: 'Thanksgiving', holiday_country: 'US', next_run: '2027-11-25T00:00' };
    expect(scheduleIntervalsOnDay(holiday, new Date(2027, 10, 25))).toEqual([[0, 1440]]);
    expect(scheduleIntervalsOnDay(holiday, new Date(2027, 10, 26))).toEqual([]);
    expect(scheduleIntervalsOnDay(holiday, new Date(2025, 10, 26))).toEqual([]);
  });
  test('paused or malformed schedules occupy no calendar or filler time', () => {
    expect(scheduleIntervalsOnDay({ ...weekly, is_active: false }, new Date(2026, 8, 25))).toEqual([]);
    expect(scheduleIntervalsOnDay({ ...weekly, recurrence_error: 'Invalid time' }, new Date(2026, 8, 25))).toEqual([]);
  });
});

describe('evaluateScheduleTimeSegments', () => {
  const schedule = (
    id,
    start,
    end,
    { blend = false, exclusive = false, priority = 5 } = {}
  ) => ({
    id,
    blend_enabled: blend,
    exclusive,
    priority,
    recurrence_pattern: JSON.stringify({ timeRange: { start, end } })
  });

  test('does not report a normal conflict while two active blend schedules cover it', () => {
    const state = evaluateScheduleTimeSegments([
      schedule(1, '09:00', '12:00', { blend: true }),
      schedule(2, '09:00', '12:00', { blend: true }),
      schedule(3, '09:00', '12:00')
    ]);

    expect(state.hasBlend).toBe(true);
    expect(state.hasConflict).toBe(false);
    expect(state.conflictPairs).toEqual([]);
  });

  test('does not combine disjoint blend windows and preserves their real ties', () => {
    const state = evaluateScheduleTimeSegments([
      schedule(1, '00:00', '08:00', { blend: true }),
      schedule(2, '12:00', '18:00', { blend: true }),
      schedule(3, '00:00', '18:00')
    ]);

    expect(state.hasBlend).toBe(false);
    expect(state.hasConflict).toBe(true);
    expect(state.conflictPairs.map(pair => pair.key).sort()).toEqual(['1-3', '2-3']);
  });

  test('only reports ties at the highest active normal priority', () => {
    const lowerTie = evaluateScheduleTimeSegments([
      schedule(1, '09:00', '12:00', { priority: 5 }),
      schedule(2, '09:00', '12:00', { priority: 5 }),
      schedule(3, '09:00', '12:00', { priority: 8 })
    ]);
    expect(lowerTie.hasConflict).toBe(false);

    const topTie = evaluateScheduleTimeSegments([
      schedule(1, '09:00', '12:00', { priority: 8 }),
      schedule(2, '09:00', '12:00', { priority: 8 }),
      schedule(3, '09:00', '12:00', { priority: 5 })
    ]);
    expect(topTie.conflictPairs.map(pair => pair.key)).toEqual(['1-2']);
  });

  test('applies exclusive selection before blend mode and only flags top exclusive ties', () => {
    const state = evaluateScheduleTimeSegments([
      schedule(1, '09:00', '12:00', { blend: true }),
      schedule(2, '09:00', '12:00', { blend: true }),
      schedule(3, '09:00', '12:00', { exclusive: true, priority: 8 }),
      schedule(4, '09:00', '12:00', { exclusive: true, priority: 6 })
    ]);

    expect(state.hasBlend).toBe(false);
    expect(state.hasConflict).toBe(false);
    expect(state.winnerScheduleIds).toContain(3);
  });
});

describe('exclusive conflict resolutions', () => {
  test('play-both clears exclusivity and enables blending on both schedules', () => {
    expect(buildBlendBothChanges({ id: 1 }, { id: 2 })).toEqual([
      { scheduleId: 1, field: 'exclusive', value: false },
      { scheduleId: 2, field: 'exclusive', value: false },
      { scheduleId: 1, field: 'blend_enabled', value: true },
      { scheduleId: 2, field: 'blend_enabled', value: true }
    ]);
  });

  test('winning priority never exceeds the scheduler cap', () => {
    expect(priorityToBeatExclusive(5, 9)).toBe(9);
    expect(priorityToBeatExclusive(9, 10)).toBe(10);
    expect(priorityToBeatExclusive(10, 1)).toBeNull();
  });

  test('a lone blend flag still uses normal winner selection', () => {
    expect(isEffectiveBlendPair({ blend_enabled: true }, { blend_enabled: false })).toBe(false);
    expect(isEffectiveBlendPair({ blend_enabled: true }, { blend_enabled: true })).toBe(true);
  });
});

describe('buildRecurrencePattern', () => {
  test('keeps a weekly start-only time window', () => {
    expect(buildRecurrencePattern({
      type: 'weekly',
      weekDays: ['monday'],
      timeRange: { start: '18:30', end: '' }
    })).toEqual({
      weekDays: ['monday'],
      timeRange: { start: '18:30', end: '' }
    });
  });

  test('does not add an empty optional weekly time window', () => {
    expect(buildRecurrencePattern({
      type: 'weekly',
      weekDays: ['friday'],
      timeRange: { start: '', end: '' }
    })).toEqual({ weekDays: ['friday'] });
  });
});

describe('normalizeScheduleDateForStorage', () => {
  test('normalizes ordinary yearly schedules but preserves Holiday Browser years', () => {
    expect(normalizeScheduleDateForStorage('yearly', '2027-11-25T00:00'))
      .toBe('2000-11-25T00:00');
    expect(normalizeScheduleDateForStorage('holiday', '2027-11-25T00:00'))
      .toBe('2027-11-25T00:00');
  });
});

describe('timeRangesOverlap', () => {
  test('treats a shared boundary minute as overlap like the scheduler', () => {
    expect(timeRangesOverlap('09:00', '12:00', '12:00', '15:00')).toBe(true);
  });

  test('handles overnight windows without flagging the daytime gap', () => {
    expect(timeRangesOverlap('22:00', '03:00', '04:00', '21:00')).toBe(false);
    expect(timeRangesOverlap('22:00', '03:00', '02:00', '04:00')).toBe(true);
  });

  test('allows adjacent conflict-wizard windows without a shared minute', () => {
    expect(timeRangesOverlap('00:00', '11:59', '12:00', '23:59')).toBe(false);
  });
});

describe('hasSamePriorityTimeOverlap', () => {
  const schedule = (priority, start, end) => ({
    priority,
    recurrence_pattern: JSON.stringify({ timeRange: { start, end } })
  });

  test('does not flag equal-priority schedules whose daily windows do not overlap', () => {
    expect(hasSamePriorityTimeOverlap([
      schedule(5, '09:00', '10:00'),
      schedule(5, '18:00', '19:00')
    ])).toBe(false);
  });

  test('flags an equal-priority pair only when their time windows overlap', () => {
    expect(hasSamePriorityTimeOverlap([
      schedule(5, '09:00', '12:00'),
      schedule(7, '10:00', '11:00'),
      schedule(5, '11:00', '13:00')
    ])).toBe(true);
  });
});

describe('getAnchoredTimeRangeOverlap', () => {
  test('matches an overnight occurrence to an early window anchored the next day', () => {
    expect(getAnchoredTimeRangeOverlap('22:00', '03:00', 0, '02:00', '04:00', 1))
      .toEqual({ start: 26 * 60, end: 27 * 60 });
  });

  test('does not match that early window when both occurrences anchor to Friday', () => {
    expect(getAnchoredTimeRangeOverlap('22:00', '03:00', 0, '02:00', '04:00', 0))
      .toBeNull();
  });
});

describe('isYearlyOrHolidayScheduleActiveOnDay', () => {
  test('treats a yearly schedule without an end date as year-round', () => {
    const schedule = { type: 'yearly', start_date: '2000-06-01T00:00', end_date: null };
    expect(isYearlyOrHolidayScheduleActiveOnDay(schedule, new Date(2026, 0, 15))).toBe(true);
  });

  test('keeps a holiday without an end date to its single calendar day', () => {
    const schedule = { type: 'holiday', start_date: '2000-07-04T00:00', end_date: null };
    expect(isYearlyOrHolidayScheduleActiveOnDay(schedule, new Date(2026, 6, 4))).toBe(true);
    expect(isYearlyOrHolidayScheduleActiveOnDay(schedule, new Date(2026, 6, 5))).toBe(false);
  });

  test('does not activate a future-pinned linked holiday a year early', () => {
    const schedule = {
      type: 'holiday',
      start_date: '2027-11-25T00:00',
      end_date: '2027-11-25T23:59',
      holiday_name: 'Thanksgiving',
      holiday_country: 'US'
    };
    expect(isYearlyOrHolidayScheduleActiveOnDay(schedule, new Date(2026, 10, 25))).toBe(false);
    expect(isYearlyOrHolidayScheduleActiveOnDay(schedule, new Date(2027, 10, 25))).toBe(true);
  });

  test('supports yearly ranges that cross New Year', () => {
    const schedule = {
      type: 'yearly',
      start_date: '2000-12-15T00:00',
      end_date: '2000-01-15T23:59'
    };
    expect(isYearlyOrHolidayScheduleActiveOnDay(schedule, new Date(2026, 11, 20))).toBe(true);
    expect(isYearlyOrHolidayScheduleActiveOnDay(schedule, new Date(2027, 0, 10))).toBe(true);
    expect(isYearlyOrHolidayScheduleActiveOnDay(schedule, new Date(2027, 1, 1))).toBe(false);
  });
});

describe('yearlyOrHolidayDateRangesOverlap', () => {
  test('detects overlap across a New-Year-wrapping window', () => {
    const winter = {
      type: 'yearly',
      start_date: '2000-12-15T00:00',
      end_date: '2000-01-15T23:59'
    };
    const newYear = {
      type: 'holiday',
      start_date: '2000-01-01T00:00',
      end_date: '2000-01-01T23:59'
    };
    expect(yearlyOrHolidayDateRangesOverlap(winter, newYear)).toBe(true);
  });

  test('treats a no-end yearly schedule as overlapping any recurring date', () => {
    const yearRound = { type: 'yearly', start_date: '2000-06-01T00:00', end_date: null };
    const halloween = { type: 'holiday', start_date: '2000-10-31T00:00', end_date: null };
    expect(yearlyOrHolidayDateRangesOverlap(yearRound, halloween)).toBe(true);
  });
});

describe('isUpcomingSchedule (dashboard Upcoming list)', () => {
  const now = new Date(2026, 9, 1, 12, 0);

  test('a Holiday saved with dates from an earlier year is listed by its next run', () => {
    // Reported: New Year, December 27 to January 4, created in 2025.
    const newYear = {
      is_active: true,
      type: 'holiday',
      start_date: '2025-12-27T00:00:00',
      end_date: '2026-01-04T23:59:59',
      next_run: '2026-12-27T00:00:00',
    };
    expect(isUpcomingSchedule(newYear, false, now)).toBe(true);
  });

  test('a Yearly range stored in the year-2000 placeholder is listed', () => {
    const yearly = { is_active: true, type: 'yearly', start_date: '2000-01-05T00:00:00',
      end_date: '2000-03-19T23:59:00', next_run: '2027-01-05T00:00:00' };
    expect(isUpcomingSchedule(yearly, false, now)).toBe(true);
  });

  test('a finished schedule, with no next run, is not listed', () => {
    const daily = { is_active: true, type: 'daily', start_date: '2026-09-01T00:00:00',
      end_date: '2026-09-20T23:59:00', next_run: null };
    expect(isUpcomingSchedule(daily, false, now)).toBe(false);
  });

  test('a running schedule is listed whatever its metadata says', () => {
    expect(isUpcomingSchedule({ is_active: true, type: 'weekly', next_run: null }, true, now)).toBe(true);
  });

  test('a paused schedule is never listed', () => {
    expect(isUpcomingSchedule({ is_active: false, type: 'holiday', next_run: '2026-12-27T00:00:00' }, true, now)).toBe(false);
  });

  test('a next run earlier today still counts, yesterday does not', () => {
    const base = { is_active: true, type: 'monthly' };
    expect(isUpcomingSchedule({ ...base, next_run: '2026-10-01T08:00:00' }, false, now)).toBe(true);
    expect(isUpcomingSchedule({ ...base, next_run: '2026-09-30T23:00:00' }, false, now)).toBe(false);
  });
});

describe('weekday of the month (the 2nd Sunday of May)', () => {
  test('matches the nth and the last weekday, as the backend does', () => {
    expect(matchesNthWeekday(new Date(2026, 4, 10), [2])).toBe(true);   // Mother's Day 2026
    expect(matchesNthWeekday(new Date(2026, 4, 3), [2])).toBe(false);
    expect(matchesNthWeekday(new Date(2026, 4, 17), [2])).toBe(false);
    expect(matchesNthWeekday(new Date(2028, 1, 29), [-1])).toBe(true);  // leap February
    expect(matchesNthWeekday(new Date(2028, 1, 22), [-1])).toBe(false);
    expect(matchesNthWeekday(new Date(2027, 1, 22), [-1])).toBe(true);  // 28-day February
    expect(matchesNthWeekday(new Date(2026, 11, 29), ['5'])).toBe(true);
  });

  test('describes the rule in plain words', () => {
    expect(describeNthWeekdays({ nthWeekdays: [2], weekDays: ['sunday'], months: [5] })).toBe('the 2nd Sunday of May');
    expect(describeNthWeekdays({ nthWeekdays: [3, 1], weekDays: ['friday'], months: [] })).toBe('the 1st and 3rd Friday of every month');
    expect(describeNthWeekdays({ nthWeekdays: [-1], weekDays: ['saturday', 'monday'], months: Array.from({ length: 12 }, (_, i) => i + 1) }))
      .toBe('the last Monday and Saturday of every month');
    expect(describeNthWeekdays({ nthWeekdays: [2], weekDays: ['sunday'], months: [5, 3] }, { short: true })).toBe('2nd Sun of Mar and May');
    expect(describeNthWeekdays({ nthWeekdays: [2], weekDays: ['saturday'] }, { short: true })).toBe('2nd Sat');
    expect(describeNthWeekdays({ nthWeekdays: [2], weekDays: [] })).toBe('');
  });

  test('Yearly and Monthly store the rule; other types and modes ignore it', () => {
    const rule = { weekDays: ['sunday'], selectedMonths: [5], monthDays: [1, 2], nthWeekdays: [2], weekdayOfMonth: true };
    expect(buildRecurrencePattern({ type: 'yearly', ...rule, timeRange: { start: '17:00', end: '' } }))
      .toEqual({ timeRange: { start: '17:00', end: '' }, months: [5], weekDays: ['sunday'], nthWeekdays: [2] });
    expect(buildRecurrencePattern({ type: 'monthly', ...rule }))
      .toEqual({ months: [5], weekDays: ['sunday'], nthWeekdays: [2] });
    expect(buildRecurrencePattern({ type: 'monthly', ...rule, weekdayOfMonth: false }))
      .toEqual({ months: [5], monthDays: [1, 2] });
    expect(buildRecurrencePattern({ type: 'yearly', ...rule, weekdayOfMonth: false })).toEqual({});
    expect(buildRecurrencePattern({ type: 'weekly', ...rule })).toEqual({ weekDays: ['sunday'] });
  });

  test('reopening a schedule restores the rule without inventing days', () => {
    const monthly = getScheduleEditorRecurrence({ type: 'monthly', recurrence_pattern: '{"months":[1,2],"weekDays":["saturday"],"nthWeekdays":[2]}' });
    expect(monthly).toMatchObject({ weekdayOfMonth: true, nthWeekdays: [2], weekDays: ['saturday'], selectedMonths: [1, 2], monthDays: [] });
    const yearly = getScheduleEditorRecurrence({ type: 'yearly', recurrence_pattern: '{"months":[5],"weekDays":["sunday"],"nthWeekdays":[2]}' });
    expect(yearly).toMatchObject({ weekdayOfMonth: true, nthWeekdays: [2], selectedMonths: [5] });
    expect(getScheduleEditorRecurrence({ type: 'monthly' })).toMatchObject({ weekdayOfMonth: false, nthWeekdays: [] });
  });

  test('switching the rule off drops its weekdays; rules the editor never showed stay', () => {
    const ruled = { type: 'monthly', recurrence_pattern: '{"months":[5],"weekDays":["sunday"],"nthWeekdays":[2]}' };
    expect(mergeScheduleRecurrence('monthly', { months: [5], monthDays: [10] }, ruled)).toEqual({ months: [5], monthDays: [10] });
    const yearlyRuled = { type: 'yearly', recurrence_pattern: '{"months":[5],"weekDays":["sunday"],"nthWeekdays":[2]}' };
    expect(mergeScheduleRecurrence('yearly', {}, yearlyRuled)).toEqual({});
    const hidden = { type: 'monthly', recurrence_pattern: '{"months":[10],"monthDays":[5],"weekDays":["monday"]}' };
    expect(mergeScheduleRecurrence('monthly', { months: [10], monthDays: [5] }, hidden)).toEqual({ months: [10], monthDays: [5], weekDays: ['monday'] });
    expect(mergeScheduleRecurrence('monthly', { months: [10], weekDays: ['friday'], nthWeekdays: [1] }, hidden))
      .toEqual({ months: [10], weekDays: ['friday'], nthWeekdays: [1] });
  });

  test('the timing step asks for each missing part', () => {
    const yearly = { type: 'yearly' };
    expect(getScheduleTimingProblem(yearly, { weekdayOfMonth: true, nthWeekdays: [2], weekDays: ['sunday'] })).toMatch(/month/);
    expect(getScheduleTimingProblem(yearly, { weekdayOfMonth: true, selectedMonths: [5], weekDays: ['sunday'] })).toMatch(/1st, 2nd/);
    expect(getScheduleTimingProblem(yearly, { weekdayOfMonth: true, selectedMonths: [5], nthWeekdays: [2] })).toMatch(/day of the week/);
    expect(getScheduleTimingProblem(yearly, { weekdayOfMonth: true, selectedMonths: [5], nthWeekdays: [2], weekDays: ['sunday'] })).toBeNull();
    expect(getScheduleTimingProblem(yearly)).toBeNull();
    // Monthly in weekday mode no longer needs days of the month.
    expect(getScheduleTimingProblem({ type: 'monthly' }, { weekdayOfMonth: true, selectedMonths: [1], nthWeekdays: [2], weekDays: ['saturday'] })).toBeNull();
  });

  test('calendar intervals follow the rule, including the overnight tail', () => {
    const schedule = { type: 'monthly', start_date: '2000-01-01T00:00', recurrence_pattern: JSON.stringify({
      months: [12], weekDays: ['saturday'], nthWeekdays: [2], timeRange: { start: '22:00', end: '02:00' } }) };
    expect(scheduleIntervalsOnDay(schedule, new Date(2026, 11, 12))).toEqual([[1320, 1440]]);  // 2nd Saturday
    expect(scheduleIntervalsOnDay(schedule, new Date(2026, 11, 13))).toEqual([[0, 121]]);      // its tail
    expect(scheduleIntervalsOnDay(schedule, new Date(2026, 11, 5))).toEqual([]);               // 1st Saturday
    const mothersDay = { type: 'yearly', start_date: '2000-01-01T00:00', end_date: null,
      recurrence_pattern: '{"months":[5],"weekDays":["sunday"],"nthWeekdays":[2]}' };
    expect(scheduleIntervalsOnDay(mothersDay, new Date(2027, 4, 9))).toEqual([[0, 1440]]);
    expect(scheduleIntervalsOnDay(mothersDay, new Date(2027, 4, 2))).toEqual([]);
  });
});

describe('run preview wording', () => {
  test('single days, evenings and spans', () => {
    expect(formatRunWindow({ start: '2027-05-09T00:00', end: '2027-05-09T23:59' })).toBe('Sun, May 9, 2027, all day');
    expect(formatRunWindow({ start: '2026-12-12T18:00', end: '2026-12-12T23:00' })).toBe('Sat, Dec 12, 2026, 6:00 PM to 11:00 PM');
    expect(formatRunWindow({ start: '2026-12-04T00:00', end: '2026-12-05T23:59' })).toBe('Fri, Dec 4 through Sat, Dec 5, 2026');
    expect(formatRunWindow({ start: '2026-12-04T22:00', end: '2026-12-05T03:00' })).toBe('Fri, Dec 4, 10:00 PM to Sat, Dec 5, 2026, 3:00 AM');
    expect(formatRunWindow({ start: '2026-12-20T00:00', end: '2027-01-05T23:59' })).toBe('Sun, Dec 20, 2026 through Tue, Jan 5, 2027');
  });

  test('running now and open-ended windows', () => {
    expect(formatRunWindow({ start: '2026-12-10T09:00', end: '2026-12-25T23:59', running: true })).toBe('Now through Fri, Dec 25, 2026');
    expect(formatRunWindow({ start: '2026-12-05T01:30', end: '2026-12-05T03:00', running: true })).toBe('Now until 3:00 AM');
    expect(formatRunWindow({ start: '2026-12-05T01:30', end: '2026-12-06T03:00', running: true })).toBe('Now until Sun, Dec 6, 2026, 3:00 AM');
    expect(formatRunWindow({ start: '2026-12-01T12:00', end: null, running: true })).toBe('Now, with no end date');
    expect(formatRunWindow({ start: '2027-03-01T00:00', end: null })).toBe('From Mon, Mar 1, 2027, with no end date');
    expect(formatRunWindow({})).toBe('');
  });
});

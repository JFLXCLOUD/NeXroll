const parseTimeToMinutes = (value) => {
  if (!value) return null;
  const match = String(value).match(/^(\d{1,2}):(\d{2})$/);
  if (!match) return null;

  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (hours < 0 || hours > 23 || minutes < 0 || minutes > 59) return null;
  return hours * 60 + minutes;
};

/**
 * Return whether two scheduler time windows share at least one minute.
 * Missing start times represent an all-day schedule, while a missing end time
 * runs through 23:59. Scheduler boundaries are inclusive.
 */
export const timeRangesOverlap = (start1, end1, start2, end2) => {
  const toRanges = (start, end) => {
    if (!start) return [[0, 23 * 60 + 59]];

    const startMinutes = parseTimeToMinutes(start);
    const endMinutes = end ? parseTimeToMinutes(end) : 23 * 60 + 59;
    if (startMinutes === null || endMinutes === null) return [];

    return endMinutes < startMinutes
      ? [[startMinutes, 23 * 60 + 59], [0, endMinutes]]
      : [[startMinutes, endMinutes]];
  };

  const ranges1 = toRanges(start1, end1);
  const ranges2 = toRanges(start2, end2);
  return ranges1.some(([startA, endA]) =>
    ranges2.some(([startB, endB]) => startA <= endB && startB <= endA)
  );
};

const toAnchoredTimeRange = (start, end, dayOffset = 0) => {
  const dayStart = dayOffset * 24 * 60;
  if (!start) return [dayStart, dayStart + 23 * 60 + 59];

  const startMinutes = parseTimeToMinutes(start);
  const endMinutes = end ? parseTimeToMinutes(end) : 23 * 60 + 59;
  if (startMinutes === null || endMinutes === null) return null;

  return [
    dayStart + startMinutes,
    dayStart + endMinutes + (endMinutes < startMinutes ? 24 * 60 : 0)
  ];
};

/**
 * Compare concrete occurrences whose recurrence dates may be adjacent. The
 * returned minute range is relative to the first occurrence's anchor day.
 */
export const getAnchoredTimeRangeOverlap = (
  start1,
  end1,
  dayOffset1,
  start2,
  end2,
  dayOffset2
) => {
  const first = toAnchoredTimeRange(start1, end1, dayOffset1);
  const second = toAnchoredTimeRange(start2, end2, dayOffset2);
  if (!first || !second) return null;

  const overlapStart = Math.max(first[0], second[0]);
  const overlapEnd = Math.min(first[1], second[1]);
  return overlapStart <= overlapEnd ? { start: overlapStart, end: overlapEnd } : null;
};

export const getScheduleTimeRange = (schedule) => {
  try {
    const pattern = typeof schedule?.recurrence_pattern === 'string'
      ? JSON.parse(schedule.recurrence_pattern)
      : schedule?.recurrence_pattern;
    return pattern?.timeRange || {};
  } catch {
    return {};
  }
};

/** Return whether any equal-priority pair is active during the same time window. */
export const hasSamePriorityTimeOverlap = (schedules = []) => {
  for (let firstIndex = 0; firstIndex < schedules.length; firstIndex += 1) {
    const first = schedules[firstIndex];
    const firstPriorityValue = first?.priority ?? 5;
    const firstPriority = Number.isFinite(Number(firstPriorityValue)) ? Number(firstPriorityValue) : 5;
    const firstTimeRange = getScheduleTimeRange(first);

    for (let secondIndex = firstIndex + 1; secondIndex < schedules.length; secondIndex += 1) {
      const second = schedules[secondIndex];
      const secondPriorityValue = second?.priority ?? 5;
      const secondPriority = Number.isFinite(Number(secondPriorityValue)) ? Number(secondPriorityValue) : 5;
      if (firstPriority !== secondPriority) continue;

      const secondTimeRange = getScheduleTimeRange(second);
      if (getAnchoredTimeRangeOverlap(
        firstTimeRange.start,
        firstTimeRange.end,
        0,
        secondTimeRange.start,
        secondTimeRange.end,
        0
      )) {
        return true;
      }
    }
  }

  return false;
};

/** Build the only valid "play both" resolution when exclusivity is involved. */
export const buildBlendBothChanges = (first, second) => [
  { scheduleId: first.id, field: 'exclusive', value: false },
  { scheduleId: second.id, field: 'exclusive', value: false },
  { scheduleId: first.id, field: 'blend_enabled', value: true },
  { scheduleId: second.id, field: 'blend_enabled', value: true }
];

/** Return a valid priority that beats an exclusive schedule, or null at the cap. */
export const priorityToBeatExclusive = (exclusivePriority, candidatePriority) => {
  const exclusive = Number.isFinite(Number(exclusivePriority)) ? Number(exclusivePriority) : 5;
  const candidate = Number.isFinite(Number(candidatePriority)) ? Number(candidatePriority) : 5;
  if (exclusive >= 10) return null;
  return Math.min(10, Math.max(candidate, exclusive + 1));
};

/** A pair enters backend blend mode only when both schedules opt in. */
export const isEffectiveBlendPair = (first, second) => (
  Boolean(first?.blend_enabled) && Boolean(second?.blend_enabled)
);

const normalizedPriority = (schedule) => {
  const value = Number(schedule?.priority ?? 5);
  return Number.isFinite(value) ? value : 5;
};

/** Use the same stable pair identifier as the conflict wizard. */
export const getSchedulePairKey = (first, second) => (
  [first?.id, second?.id].sort().join('-')
);

/**
 * Build one concrete scheduler occurrence on a minute timeline. End minutes
 * are inclusive in the scheduler, so the internal range is half-open and ends
 * one minute later. Overnight occurrences extend into the following day.
 */
export const buildScheduleTimeOccurrence = (schedule, dayOffset = 0) => {
  const timeRange = getScheduleTimeRange(schedule);
  const dayStart = dayOffset * 24 * 60;
  if (!timeRange.start) {
    return { schedule, start: dayStart, end: dayStart + 24 * 60 };
  }

  const startMinutes = parseTimeToMinutes(timeRange.start);
  const parsedEnd = timeRange.end ? parseTimeToMinutes(timeRange.end) : 23 * 60 + 59;
  if (startMinutes === null || parsedEnd === null) {
    return { schedule, start: dayStart, end: dayStart + 24 * 60 };
  }

  const overnightOffset = parsedEnd < startMinutes ? 24 * 60 : 0;
  return {
    schedule,
    start: dayStart + startMinutes,
    end: dayStart + parsedEnd + overnightOffset + 1
  };
};

const pairCombinations = (schedules) => {
  const pairs = [];
  for (let firstIndex = 0; firstIndex < schedules.length; firstIndex += 1) {
    for (let secondIndex = firstIndex + 1; secondIndex < schedules.length; secondIndex += 1) {
      pairs.push([schedules[firstIndex], schedules[secondIndex]]);
    }
  }
  return pairs;
};

/**
 * Evaluate concrete occurrences exactly as the scheduler does at each time
 * segment: exclusives win first; otherwise two or more active blend schedules
 * blend; otherwise only a tie at the highest active priority is ambiguous.
 */
export const evaluateScheduleOccurrenceSegments = (
  occurrences = [],
  windowStart = 0,
  windowEnd = 24 * 60
) => {
  const clippedOccurrences = occurrences
    .filter(occurrence => occurrence?.schedule && occurrence.start < occurrence.end)
    .map(occurrence => ({
      ...occurrence,
      start: Math.max(windowStart, occurrence.start),
      end: Math.min(windowEnd, occurrence.end)
    }))
    .filter(occurrence => occurrence.start < occurrence.end);

  const boundaries = [...new Set([
    windowStart,
    windowEnd,
    ...clippedOccurrences.flatMap(occurrence => [occurrence.start, occurrence.end])
  ])].sort((first, second) => first - second);

  const segments = [];
  const conflictPairsByKey = new Map();
  const blendScheduleIds = new Set();
  const winnerScheduleIds = new Set();

  for (let index = 0; index < boundaries.length - 1; index += 1) {
    const start = boundaries[index];
    const end = boundaries[index + 1];
    if (start >= end) continue;

    // Adjacent recurrence anchors can refer to the same schedule. De-duplicate
    // it before applying group semantics for this segment.
    const activeById = new Map();
    clippedOccurrences.forEach((occurrence, occurrenceIndex) => {
      if (occurrence.start >= end || occurrence.end <= start) return;
      const identity = occurrence.schedule.id ?? `occurrence-${occurrenceIndex}`;
      activeById.set(identity, occurrence.schedule);
    });
    const activeSchedules = [...activeById.values()];
    if (activeSchedules.length === 0) continue;

    const exclusiveSchedules = activeSchedules.filter(schedule => schedule.exclusive);
    const activeBlendSchedules = activeSchedules.filter(schedule => schedule.blend_enabled);
    let mode = 'normal';
    let selectedSchedules = [];
    let segmentConflictPairs = [];

    if (exclusiveSchedules.length > 0) {
      mode = 'exclusive';
      const topPriority = Math.max(...exclusiveSchedules.map(normalizedPriority));
      selectedSchedules = exclusiveSchedules.filter(
        schedule => normalizedPriority(schedule) === topPriority
      );
      if (selectedSchedules.length > 1) {
        segmentConflictPairs = pairCombinations(selectedSchedules);
      }
    } else if (activeBlendSchedules.length >= 2) {
      mode = 'blend';
      selectedSchedules = activeBlendSchedules;
      activeBlendSchedules.forEach(schedule => blendScheduleIds.add(schedule.id));
    } else {
      const topPriority = Math.max(...activeSchedules.map(normalizedPriority));
      selectedSchedules = activeSchedules.filter(
        schedule => normalizedPriority(schedule) === topPriority
      );
      if (selectedSchedules.length > 1) {
        segmentConflictPairs = pairCombinations(selectedSchedules);
      }
    }

    selectedSchedules.forEach(schedule => winnerScheduleIds.add(schedule.id));
    const conflictPairKeys = segmentConflictPairs.map(([first, second]) => {
      const key = getSchedulePairKey(first, second);
      if (!conflictPairsByKey.has(key)) {
        conflictPairsByKey.set(key, {
          key,
          scheduleIds: [first.id, second.id],
          mode,
          segments: []
        });
      }
      conflictPairsByKey.get(key).segments.push({ start, end });
      return key;
    });

    segments.push({
      start,
      end,
      mode,
      activeScheduleIds: activeSchedules.map(schedule => schedule.id),
      selectedScheduleIds: selectedSchedules.map(schedule => schedule.id),
      conflictPairKeys
    });
  }

  const conflictPairs = [...conflictPairsByKey.values()];
  return {
    hasBlend: blendScheduleIds.size >= 2,
    hasConflict: conflictPairs.length > 0,
    blendScheduleIds: [...blendScheduleIds],
    winnerScheduleIds: [...winnerScheduleIds],
    conflictPairs,
    segments
  };
};

/**
 * Evaluate a representative calendar day. Including the previous anchor makes
 * overnight windows participate in their after-midnight segment.
 */
export const evaluateScheduleTimeSegments = (schedules = []) => {
  const occurrences = schedules.flatMap(schedule => [
    buildScheduleTimeOccurrence(schedule, -1),
    buildScheduleTimeOccurrence(schedule, 0)
  ]);
  return evaluateScheduleOccurrenceSegments(occurrences);
};

/**
 * nthWeekdays: which occurrence of the chosen weekdays within the month.
 * 1-5 count from the start of the month and -1 is the last one, as in the
 * backend's nth_weekday_matches. The 2nd Sunday always falls on day 8-14.
 */
export const NTH_WEEKDAY_OPTIONS = [[1, '1st'], [2, '2nd'], [3, '3rd'], [4, '4th'], [5, '5th'], [-1, 'Last']];

export const matchesNthWeekday = (date, positions = []) => {
  const list = positions.map(Number);
  if (list.includes(Math.floor((date.getDate() - 1) / 7) + 1)) return true;
  const monthLength = new Date(date.getFullYear(), date.getMonth() + 1, 0).getDate();
  return list.includes(-1) && date.getDate() + 7 > monthLength;
};

const WEEKDAY_ORDER = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'];
const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December'];

const joinWords = (words) => (words.length < 2 ? words.join('')
  : `${words.slice(0, -1).join(', ')} and ${words[words.length - 1]}`);

/**
 * "the 2nd Sunday of May", "the 1st and 3rd Friday of every month".
 * `short` gives list-row text: "2nd Sun of May".
 */
export const describeNthWeekdays = ({ nthWeekdays = [], weekDays = [], months = [] } = {}, { short = false } = {}) => {
  const positions = NTH_WEEKDAY_OPTIONS.filter(([value]) => nthWeekdays.map(Number).includes(value))
    .map(([, label]) => (short ? label : label.toLowerCase()));
  const days = WEEKDAY_ORDER.filter(day => weekDays.map(value => String(value).toLowerCase()).includes(day))
    .map(day => (short ? day.charAt(0).toUpperCase() + day.slice(1, 3) : day.charAt(0).toUpperCase() + day.slice(1)));
  if (!positions.length || !days.length) return '';
  const monthList = [...new Set(months.map(Number))].filter(m => m >= 1 && m <= 12).sort((a, b) => a - b);
  const monthText = !monthList.length || monthList.length === 12
    ? (short ? '' : ' of every month')
    : ` of ${joinWords(monthList.map(m => (short ? MONTH_NAMES[m - 1].slice(0, 3) : MONTH_NAMES[m - 1])))}`;
  const text = `${joinWords(positions)} ${joinWords(days)}${monthText}`;
  return short ? text : `the ${text}`;
};

// The preview's times are NeXroll's wall clock ("2027-05-09T17:00"), shown
// as they are whatever the browser's own zone.
const parseWallClock = (text) => {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(text || '');
  return match ? new Date(+match[1], +match[2] - 1, +match[3], +match[4], +match[5]) : null;
};
const runDay = (date, withYear = true) => date.toLocaleDateString([], {
  weekday: 'short', month: 'short', day: 'numeric', ...(withYear ? { year: 'numeric' } : {})
});
const runTime = date => date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });

/**
 * One window from POST /schedules/preview in plain words: "Sun, May 9, 2027,
 * all day", "Sat, Dec 12, 2026, 6:00 PM to 11:00 PM", "Now through Fri, Dec
 * 25, 2026". End times are the last minute that plays (23:59 = the whole day).
 */
export const formatRunWindow = ({ start, end, running = false } = {}) => {
  const from = parseWallClock(start);
  if (!from) return '';
  const to = parseWallClock(end);
  const fromMidnight = from.getHours() === 0 && from.getMinutes() === 0;
  const startText = withYear => `${runDay(from, withYear)}${fromMidnight ? '' : `, ${runTime(from)}`}`;
  if (!to) return running ? 'Now, with no end date' : `From ${startText(true)}, with no end date`;
  const wholeLastDay = to.getHours() === 23 && to.getMinutes() === 59;
  const sameDay = from.toDateString() === to.toDateString();
  if (running) {
    if (sameDay) return `Now until ${runTime(to)}`;
    return wholeLastDay ? `Now through ${runDay(to)}` : `Now until ${runDay(to)}, ${runTime(to)}`;
  }
  if (sameDay) return fromMidnight && wholeLastDay ? `${runDay(from)}, all day` : `${runDay(from)}, ${runTime(from)} to ${runTime(to)}`;
  const sameYear = from.getFullYear() === to.getFullYear();
  return wholeLastDay
    ? `${startText(!sameYear)} through ${runDay(to)}`
    : `${startText(!sameYear)} to ${runDay(to)}, ${runTime(to)}`;
};

/** Store ordinary yearly schedules year-agnostically while preserving holiday pins. */
export const normalizeScheduleDateForStorage = (scheduleType, value) => {
  if (scheduleType !== 'yearly' || !value) return value;
  const match = /^(\d{4})-(\d{2})-(\d{2})(T.*)?$/.exec(String(value));
  if (!match) return value;
  return `2000-${match[2]}-${match[3]}${match[4] || ''}`;
};

/** Build the recurrence JSON object shared by schedule create and update. */
export const buildRecurrencePattern = ({
  type,
  timeRange = {},
  weekDays = [],
  selectedMonths = [],
  monthDays = [],
  weekdayOfMonth = false,
  nthWeekdays = []
}) => {
  const pattern = {};
  const normalizedTimeRange = {
    start: timeRange.start || '',
    end: timeRange.end || ''
  };
  // Monthly and Yearly can run on "the 2nd Sunday" instead of set days.
  const byWeekday = weekdayOfMonth && ['monthly', 'yearly'].includes(type);

  if (['daily', 'yearly', 'holiday', 'custom'].includes(type) && normalizedTimeRange.start) {
    pattern.timeRange = normalizedTimeRange;
  }
  if (type === 'weekly' && weekDays.length > 0) {
    pattern.weekDays = [...weekDays];
    if (normalizedTimeRange.start) pattern.timeRange = normalizedTimeRange;
  }
  if (type === 'monthly') {
    if (selectedMonths.length > 0) pattern.months = [...selectedMonths];
    if (!byWeekday && monthDays.length > 0) pattern.monthDays = [...monthDays];
    if (normalizedTimeRange.start) pattern.timeRange = normalizedTimeRange;
  }
  if (type === 'yearly' && byWeekday && selectedMonths.length > 0) pattern.months = [...selectedMonths];
  if (byWeekday) {
    pattern.weekDays = [...weekDays];
    pattern.nthWeekdays = [...nthWeekdays];
  }

  return pattern;
};

/** Older schedules omitted filters to mean every month/day, not no days. */
export const getScheduleEditorRecurrence = (schedule) => {
  let pattern = {};
  try {
    const parsed = JSON.parse(schedule.recurrence_pattern || '{}');
    if (parsed && !Array.isArray(parsed) && typeof parsed === 'object') pattern = parsed;
  } catch (_) { /* The API exposes malformed rows for repair. */ }
  const days = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'];
  const nthWeekdays = Array.isArray(pattern.nthWeekdays) ? pattern.nthWeekdays.map(Number) : [];
  const weekdayOfMonth = nthWeekdays.length > 0 && ['monthly', 'yearly'].includes(schedule.type);
  return {
    timeRange: pattern.timeRange && typeof pattern.timeRange === 'object' && !Array.isArray(pattern.timeRange) ? pattern.timeRange : { start: '', end: '' },
    weekDays: Array.isArray(pattern.weekDays) && pattern.weekDays.length ? pattern.weekDays.map(d => String(d).toLowerCase()) : schedule.type === 'weekly' ? days : [],
    selectedMonths: Array.isArray(pattern.months) && pattern.months.length ? pattern.months.map(Number) : schedule.type === 'monthly' ? Array.from({ length: 12 }, (_, i) => i + 1) : [],
    // A weekday-of-the-month Monthly has no day filter; offering every day
    // back would turn it into "every day" if the user switched modes.
    monthDays: Array.isArray(pattern.monthDays) && pattern.monthDays.length ? pattern.monthDays.map(Number) : schedule.type === 'monthly' && !weekdayOfMonth ? Array.from({ length: 31 }, (_, i) => i + 1) : [],
    weekdayOfMonth,
    nthWeekdays
  };
};

export const mergeScheduleRecurrence = (type, pattern, existing) => {
  if (!existing || existing.type !== type) return pattern;
  let previous = {};
  try { previous = JSON.parse(existing.recurrence_pattern || '{}'); } catch (_) { return pattern; }
  if (!previous || Array.isArray(previous) || typeof previous !== 'object') return pattern;
  const controlled = { weekly: ['weekDays'], monthly: ['months', 'monthDays', 'nthWeekdays'], yearly: ['nthWeekdays'] }[type] || [];
  // While the weekday-of-the-month rule is on, or when it is switched off,
  // the editor owns its weekdays and months. Otherwise rules the editor does
  // not show (from the API, an import) are kept, as before.
  if (['monthly', 'yearly'].includes(type) && (pattern.nthWeekdays?.length || previous.nthWeekdays?.length)) {
    controlled.push('weekDays', 'months', 'monthDays');
  }
  const preserved = Object.fromEntries(Object.entries(previous).filter(([key]) => key !== 'timeRange' && !controlled.includes(key)));
  return { ...preserved, ...pattern };
};

/** Editing a pre-2.0 Monthly row must not erase its finite activation window. */
export const getScheduleStorageDates = (form) => {
  if (form.type === 'monthly') return { start_date: form.start_date || '2000-01-01T00:00', end_date: form.end_date || '' };
  const type = form.holiday_name && form.holiday_country ? 'holiday' : form.type;
  return {
    start_date: normalizeScheduleDateForStorage(type, form.start_date || (type === 'yearly' ? '2000-01-01T00:00' : '')),
    end_date: normalizeScheduleDateForStorage(type, form.end_date || '')
  };
};

export const getScheduleTimingProblem = (form, { timeRange = {}, weekDays = [], selectedMonths = [], monthDays = [], weekdayOfMonth = false, nthWeekdays = [] } = {}) => {
  const byWeekday = weekdayOfMonth && ['monthly', 'yearly'].includes(form.type) && !(form.holiday_name && form.holiday_country);
  if (!['monthly', 'yearly'].includes(form.type) && !form.start_date) return 'Set a first active date before continuing.';
  if (!['yearly', 'holiday'].includes(form.type) && form.start_date && form.end_date && new Date(form.end_date) < new Date(form.start_date)) return 'Last active date must be after the first active date.';
  if (timeRange.end && !timeRange.start) return 'Set a daily start time or clear the daily end time.';
  if (form.type === 'weekly' && !weekDays.length) return 'Pick at least one day of the week.';
  if ((form.type === 'monthly' || byWeekday) && !selectedMonths.length) return 'Pick at least one month.';
  if (byWeekday && !nthWeekdays.length) return 'Pick which one: 1st, 2nd, 3rd, 4th, 5th or last.';
  if (byWeekday && !weekDays.length) return 'Pick at least one day of the week.';
  if (form.type === 'monthly' && !byWeekday && !monthDays.length) return 'Pick at least one day of the month.';
  if (form.type === 'holiday' && Boolean(form.holiday_name) !== Boolean(form.holiday_country)) return 'Select both holiday and country, or clear both for a fixed-date holiday.';
  return null;
};

/** Wall-clock calendar intervals, including yesterday's overnight occurrence. */
export const scheduleIntervalsOnDay = (schedule, day) => {
  if (!schedule.start_date || schedule.is_active === false || schedule.recurrence_error) return [];
  let pattern;
  try { pattern = JSON.parse(schedule.recurrence_pattern || '{}'); } catch (_) { return []; }
  if (!pattern || Array.isArray(pattern) || typeof pattern !== 'object') return [];
  const start = new Date(schedule.start_date);
  const end = schedule.end_date ? new Date(schedule.end_date) : null;
  const midnight = new Date(day.getFullYear(), day.getMonth(), day.getDate());
  const minuteOf = value => value.getHours() * 60 + value.getMinutes();
  const parseTime = value => {
    const match = /^(\d{1,2})(?::(\d{2}))?$/.exec(value || '');
    return match && Number(match[1]) < 24 && Number(match[2] || 0) < 60 ? Number(match[1]) * 60 + Number(match[2] || 0) : null;
  };
  const from = parseTime(pattern.timeRange?.start);
  const to = parseTime(pattern.timeRange?.end || '23:59');
  if ((pattern.timeRange?.start && from === null) || to === null || (pattern.timeRange?.end && from === null)) return [];
  const annual = ['yearly', 'holiday'].includes(schedule.type);
  const linked = Boolean(schedule.holiday_name && schedule.holiday_country);
  const key = date => ((date.getMonth() + 1) * 100 + date.getDate()) * 1440 + minuteOf(date);
  const active = at => {
    const anchor = new Date(at);
    const minute = minuteOf(at);
    if (from !== null && from > to && minute <= to) {
      anchor.setDate(anchor.getDate() - 1);
      anchor.setHours(Math.floor(from / 60), from % 60, 0, 0);
    }
    if ((linked || schedule.type === 'holiday') && anchor.getFullYear() < start.getFullYear()) return false;
    if (annual) {
      if (linked) {
        // The server resolves the next moving holiday, even across New Year.
        const upcoming = schedule.next_run ? new Date(schedule.next_run) : null;
        const resolved = upcoming?.getFullYear() === anchor.getFullYear() ? upcoming : start;
        if (anchor.getMonth() !== resolved.getMonth() || anchor.getDate() !== resolved.getDate()) return false;
      } else if (end) {
        const first = key(start), last = key(end), current = key(anchor);
        if (!(first <= last ? current >= first && current <= last : current >= first || current <= last)) return false;
      } else if (schedule.type === 'holiday' && (anchor.getMonth() !== start.getMonth() || anchor.getDate() !== start.getDate())) return false;
    } else if (anchor < start || (end && anchor > end)) return false;
    if (pattern.months?.length && !pattern.months.map(Number).includes(anchor.getMonth() + 1)) return false;
    if (pattern.monthDays?.length && !pattern.monthDays.map(Number).includes(anchor.getDate())) return false;
    const names = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];
    if (pattern.weekDays?.length && !pattern.weekDays.map(value => String(value).toLowerCase()).includes(names[anchor.getDay()])) return false;
    if (pattern.nthWeekdays?.length && !matchesNthWeekday(anchor, pattern.nthWeekdays)) return false;
    return from === null || (from <= to ? minute >= from && minute <= to : minute >= from || minute <= to);
  };
  // Activity can only change at a date boundary or one of these clock times.
  const cuts = [...new Set([0, 1440, from, to + 1, minuteOf(start), end ? minuteOf(end) + 1 : null].filter(value => value !== null))].sort((a, b) => a - b);
  const result = [];
  for (let i = 0; i < cuts.length - 1; i += 1) {
    const at = new Date(midnight);
    at.setHours(Math.floor(cuts[i] / 60), cuts[i] % 60, 0, 0);
    if (active(at)) {
      const last = result[result.length - 1];
      if (last && last[1] === cuts[i]) last[1] = cuts[i + 1];
      else result.push([cuts[i], cuts[i + 1]]);
    }
  }
  return result;
};

const parseMonthDay = (value) => {
  if (!value) return null;
  const match = String(value).match(/^\d{4}-(\d{2})-(\d{2})/);
  if (!match) return null;

  const month = Number(match[1]);
  const day = Number(match[2]);
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  return month * 100 + day;
};

/**
 * Day-level activity check for yearly and holiday schedules. A standard yearly
 * schedule without an end date is intentionally year-round, matching the
 * backend scheduler; a holiday without an end date remains a single-day event.
 */
export const isYearlyOrHolidayScheduleActiveOnDay = (schedule, dayTime) => {
  if (!schedule?.start_date) return false;

  const dayDate = dayTime instanceof Date ? dayTime : new Date(dayTime);
  if (Number.isNaN(dayDate.getTime())) return false;

  // Holiday Browser entries can be deliberately created for a future year.
  // They become annual only after that configured first year; otherwise a
  // future Thanksgiving, for example, would also appear and run this year.
  const startDate = new Date(schedule.start_date);
  const isLinkedHoliday = schedule.type === 'holiday' || (
    Boolean(schedule.holiday_name) && Boolean(schedule.holiday_country)
  );
  if (
    isLinkedHoliday
    && !Number.isNaN(startDate.getTime())
    && dayDate.getFullYear() < startDate.getFullYear()
  ) {
    return false;
  }

  if (schedule.type === 'yearly' && !schedule.end_date) return true;

  const startMonthDay = parseMonthDay(schedule.start_date);
  const endMonthDay = parseMonthDay(schedule.end_date || schedule.start_date);
  if (startMonthDay === null || endMonthDay === null) return false;

  const currentMonthDay = (dayDate.getMonth() + 1) * 100 + dayDate.getDate();
  if (startMonthDay <= endMonthDay) {
    return currentMonthDay >= startMonthDay && currentMonthDay <= endMonthDay;
  }

  // Range crosses New Year, such as December 15 through January 15.
  return currentMonthDay >= startMonthDay || currentMonthDay <= endMonthDay;
};

/** Compare two recurring month/day windows, including New-Year wrapping. */
export const yearlyOrHolidayDateRangesOverlap = (scheduleA, scheduleB) => {
  const toRanges = (schedule) => {
    const startMonthDay = parseMonthDay(schedule?.start_date);
    if (startMonthDay === null) return [];
    if (schedule.type === 'yearly' && !schedule.end_date) return [[101, 1231]];

    const endMonthDay = parseMonthDay(schedule.end_date || schedule.start_date);
    if (endMonthDay === null) return [];
    return startMonthDay <= endMonthDay
      ? [[startMonthDay, endMonthDay]]
      : [[startMonthDay, 1231], [101, endMonthDay]];
  };

  const rangesA = toRanges(scheduleA);
  const rangesB = toRanges(scheduleB);
  return rangesA.some(([startA, endA]) =>
    rangesB.some(([startB, endB]) => startA <= endB && startB <= endA)
  );
};

/**
 * Yearly and Holiday schedules come round every year. Their stored dates mark
 * a month/day window, often in a past year or the year-2000 placeholder, not a
 * span of time that ends.
 */
export const isAnnualSchedule = (schedule) => schedule?.type === 'yearly' || schedule?.type === 'holiday';

/**
 * Whether an enabled schedule belongs in the dashboard's Upcoming list: it is
 * running now, or it will run again. The server's next_run is the scheduler's
 * own answer for every schedule type (null when it never runs again), so it
 * decides. Today still counts, since next_run can lag a few minutes behind.
 *
 * The list used to drop anything whose stored end date had passed, which hid
 * every Yearly or Holiday schedule saved with an earlier year's dates, such as
 * a New Year holiday from December 27 to January 4 created last year.
 */
export const isUpcomingSchedule = (schedule, activeNow = false, now = new Date()) => {
  if (!schedule?.is_active) return false;
  if (activeNow) return true;
  const next = schedule.next_run ? new Date(schedule.next_run) : null;
  if (!next || Number.isNaN(next.getTime())) return false;
  const startOfToday = new Date(now);
  startOfToday.setHours(0, 0, 0, 0);
  return next >= startOfToday;
};

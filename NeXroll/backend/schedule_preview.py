"""Upcoming run windows for a schedule, from the scheduler's own evaluator.

The schedule form's Timing step shows these so a rule can be checked before
it is saved ("Runs next: Sun May 9 2027, ..."). Nothing here decides
playback: every instant is asked of Scheduler._is_schedule_active, the same
function the scheduler, next_run and Now Showing use.

Within a day, whether a schedule is active can only change at midnight, at
the daily start time, the minute after the daily end time, and the first and
last dates' clock times. Checking those instants on each day therefore finds
every window exactly, without a minute-by-minute scan.
"""
import datetime as dt

from backend.schedule_recurrence import parse_recurrence, recurrence_error

ANNUAL = ('yearly', 'holiday')
# Eight years covers the leap-day gap across non-leap centuries (as next_run).
HORIZON_DAYS = 366 * 8 + 1
# A window active for this long has no daily or seasonal gaps, so it only
# ends at the schedule's last date (or never, for an annual schedule).
CONTINUOUS_DAYS = 400


def _clock(text):
    hour, minute = text.split(':')
    return int(hour) * 60 + int(minute)


def _cuts(schedule, pattern):
    cuts = {0}
    window = pattern.get('timeRange') or {}
    if window.get('start'):
        cuts.add(_clock(window['start']))
        cuts.add((_clock(window.get('end') or '23:59') + 1) % 1440)
    for value in (schedule.start_date, getattr(schedule, 'end_date', None)):
        if value:
            minute = value.hour * 60 + value.minute
            cuts.update({minute, (minute + 1) % 1440})
    return sorted(cuts)


def upcoming_windows(scheduler, schedule, now, count=5):
    """Up to `count` windows from `now`: {'start', 'end', 'running'}.

    `end` is the last active minute (the scheduler's end times are
    inclusive); None means the schedule runs on with no end. `running` marks
    a window already under way, whose `start` is then `now`.
    """
    if not getattr(schedule, 'start_date', None) or recurrence_error(schedule):
        return []
    cuts = _cuts(schedule, parse_recurrence(schedule.recurrence_pattern))
    now = now.replace(second=0, microsecond=0)
    now_minute = now.hour * 60 + now.minute
    end_date = getattr(schedule, 'end_date', None)
    annual = schedule.type in ANNUAL
    # Past the last date (and its overnight tail) nothing runs again.
    last_day = end_date.date() + dt.timedelta(days=1) if end_date and not annual else None
    holiday_dates = {}  # one holiday lookup per year for this whole search
    windows, open_start, open_end, running = [], None, None, False

    def close(end):
        windows.append({'start': open_start, 'end': end, 'running': running})

    for offset in range(HORIZON_DAYS):
        day = now.date() + dt.timedelta(days=offset)
        if last_day and day > last_day:
            break
        for index, cut in enumerate(cuts):
            last_minute = (cuts[index + 1] if index + 1 < len(cuts) else 1440) - 1
            if offset == 0 and last_minute < now_minute:
                continue
            first_minute = max(cut, now_minute) if offset == 0 else cut
            at = dt.datetime.combine(day, dt.time(first_minute // 60, first_minute % 60))
            if scheduler._is_schedule_active(schedule, at, holiday_dates):
                if open_start is None:
                    open_start, running = at, at == now
                open_end = dt.datetime.combine(day, dt.time(last_minute // 60, last_minute % 60))
            elif open_start is not None:
                close(open_end)
                open_start = None
                if len(windows) >= count:
                    return windows
        if open_start is not None and (day - open_start.date()).days >= CONTINUOUS_DAYS:
            close(end_date if last_day else None)
            return windows
    if open_start is not None:
        close(open_end if last_day else None)
    return windows[:count]

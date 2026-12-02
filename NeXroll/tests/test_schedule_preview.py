"""Run windows for the schedule form's Timing step (backend/schedule_preview.py)."""
import datetime as dt
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from backend import scheduler as module
from backend.schedule_preview import upcoming_windows
from tests.test_scheduler import make_schedule
from tests.test_schedule_recurrence import load_schedule_routes

D = dt.datetime


class UpcomingWindowTests(unittest.TestCase):
    def setUp(self):
        self.scheduler = module.Scheduler()

    def windows(self, schedule, now, count=5):
        return [(w['start'], w['end'], w['running']) for w in upcoming_windows(self.scheduler, schedule, now, count)]

    def test_mothers_day_each_year(self):
        s = make_schedule(type='yearly', start_date=D(2000, 1, 1), recurrence_pattern=json.dumps(
            {'months': [5], 'weekDays': ['sunday'], 'nthWeekdays': [2]}))
        self.assertEqual(self.windows(s, D(2026, 12, 1, 12), 3), [
            (D(2027, 5, 9), D(2027, 5, 9, 23, 59), False),
            (D(2028, 5, 14), D(2028, 5, 14, 23, 59), False),
            (D(2029, 5, 13), D(2029, 5, 13, 23, 59), False)])

    def test_daily_hours_are_one_window_per_evening(self):
        s = make_schedule(type='monthly', start_date=D(2000, 1, 1), recurrence_pattern=json.dumps({
            'weekDays': ['saturday'], 'nthWeekdays': [2], 'timeRange': {'start': '18:00', 'end': '23:00'}}))
        self.assertEqual(self.windows(s, D(2026, 12, 1, 12), 2), [
            (D(2026, 12, 12, 18), D(2026, 12, 12, 23), False),
            (D(2027, 1, 9, 18), D(2027, 1, 9, 23), False)])

    def test_adjacent_days_merge_and_overnight_hours_cross_midnight(self):
        weekend = make_schedule(type='weekly', recurrence_pattern='{"weekDays":["friday","saturday"]}')
        self.assertEqual(self.windows(weekend, D(2026, 12, 1, 12), 1), [(D(2026, 12, 4), D(2026, 12, 5, 23, 59), False)])
        late = make_schedule(type='weekly', recurrence_pattern='{"weekDays":["friday"],"timeRange":{"start":"22:00","end":"03:00"}}')
        self.assertEqual(self.windows(late, D(2026, 12, 1, 12), 1), [(D(2026, 12, 4, 22), D(2026, 12, 5, 3), False)])
        # In the after-midnight tail the window is running from now.
        self.assertEqual(self.windows(late, D(2026, 12, 5, 1, 30, 45), 2)[0], (D(2026, 12, 5, 1, 30), D(2026, 12, 5, 3), True))

    def test_running_season_then_next_year(self):
        s = make_schedule(type='yearly', start_date=D(2000, 12, 1), end_date=D(2000, 12, 25, 23, 59))
        self.assertEqual(self.windows(s, D(2026, 12, 10, 9), 2), [
            (D(2026, 12, 10, 9), D(2026, 12, 25, 23, 59), True),
            (D(2027, 12, 1), D(2027, 12, 25, 23, 59), False)])

    def test_continuous_schedules(self):
        all_year = make_schedule(type='yearly', start_date=D(2000, 1, 1))
        self.assertEqual(self.windows(all_year, D(2026, 12, 1, 12)), [(D(2026, 12, 1, 12), None, True)])
        ends_soon = make_schedule(type='daily', start_date=D(2026, 11, 1), end_date=D(2026, 12, 10, 23, 59))
        self.assertEqual(self.windows(ends_soon, D(2026, 12, 1, 12)), [(D(2026, 12, 1, 12), D(2026, 12, 10, 23, 59), True)])
        ends_later = make_schedule(type='daily', start_date=D(2026, 11, 1), end_date=D(2029, 6, 30, 23, 59))
        self.assertEqual(self.windows(ends_later, D(2026, 12, 1, 12)), [(D(2026, 12, 1, 12), D(2029, 6, 30, 23, 59), True)])

    def test_finished_future_and_broken_schedules(self):
        self.assertEqual(self.windows(make_schedule(type='daily', end_date=D(2026, 1, 2)), D(2026, 12, 1)), [])
        future = make_schedule(type='daily', start_date=D(2027, 3, 1, 18), end_date=D(2027, 3, 2, 23, 59),
                               recurrence_pattern='{"timeRange":{"start":"12:00","end":"22:00"}}')
        self.assertEqual(self.windows(future, D(2026, 12, 1)), [
            (D(2027, 3, 1, 18), D(2027, 3, 1, 22), False), (D(2027, 3, 2, 12), D(2027, 3, 2, 22), False)])
        self.assertEqual(self.windows(make_schedule(type='daily', recurrence_pattern='[]'), D(2026, 12, 1)), [])

    def test_count_limits_the_list(self):
        s = make_schedule(type='weekly', recurrence_pattern='{"weekDays":["monday"]}')
        self.assertEqual(len(self.windows(s, D(2026, 12, 1), 3)), 3)

    def test_linked_holiday_follows_its_date_each_year(self):
        dates = {2026: dt.date(2026, 11, 26), 2027: dt.date(2027, 11, 25), 2028: dt.date(2028, 11, 23)}
        s = make_schedule(type='holiday', start_date=D(2026, 11, 26), end_date=D(2026, 11, 26, 23, 59, 59),
                          holiday_name='Thanksgiving', holiday_country='US')
        with patch.object(self.scheduler, '_get_holiday_date', side_effect=lambda n, c, y: dates.get(y)) as lookup:
            self.assertEqual(self.windows(s, D(2026, 12, 1), 2), [
                (D(2027, 11, 25), D(2027, 11, 25, 23, 59), False), (D(2028, 11, 23), D(2028, 11, 23, 23, 59), False)])
        self.assertLessEqual(lookup.call_count, 4)  # once per year searched, not per instant

    def test_quiet_verbose_silences_only_its_own_thread(self):
        module._verbose_cache.update(enabled=True, checked=__import__('time').monotonic())
        with patch.object(module.app_log, 'write_line') as write, patch.object(module.app_log, 'forward'):
            with module.quiet_verbose():
                module._scheduler_verbose('inside')
            module._scheduler_verbose('outside')
        self.assertEqual([c.args[1] for c in write.call_args_list], ['SCHEDULER: outside'])
        module._verbose_cache.update(enabled=False, checked=None)


class PreviewRouteTests(unittest.TestCase):
    def setUp(self):
        self.scheduler = module.Scheduler()
        self.clock = patch.object(module, '_localized_now', return_value=D(2026, 12, 1, 12))
        self.clock.start()
        self.addCleanup(self.clock.stop)
        env = load_schedule_routes(None, self.scheduler, extra={'SchedulePreviewRequest', '_naive_schedule_datetime',
                                                                'preview_schedule_runs'})
        self.request, self.preview = env['SchedulePreviewRequest'], env['preview_schedule_runs']

    def test_unsaved_yearly_rule(self):
        result = self.preview(self.request(type='yearly', start_date='2026-03-04T10:00', count=2,
            recurrence_pattern='{"months":[5],"weekDays":["sunday"],"nthWeekdays":[2]}'))
        self.assertEqual(result, {'windows': [
            {'start': '2027-05-09T00:00', 'end': '2027-05-09T23:59', 'running': False},
            {'start': '2028-05-14T00:00', 'end': '2028-05-14T23:59', 'running': False}]})

    def test_browser_offsets_are_dropped_like_create(self):
        result = self.preview(self.request(type='daily', start_date='2026-12-03T18:00-05:00',
                                           end_date='2026-12-03T20:00Z', count=1))
        self.assertEqual(result['windows'], [{'start': '2026-12-03T18:00', 'end': '2026-12-03T20:00', 'running': False}])

    def test_bad_input_is_explained(self):
        for kwargs, words in [({'type': 'monthly', 'start_date': '2026-01-01', 'recurrence_pattern': '{"nthWeekdays":[2]}'}, 'weekday'),
                              ({'type': 'daily'}, 'first active date'),
                              ({'type': 'daily', 'start_date': 'soon'}, 'Invalid date'),
                              ({'type': 'fortnightly', 'start_date': '2026-01-01'}, 'Unsupported')]:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(HTTPException) as error:
                    self.preview(self.request(**kwargs))
                self.assertEqual(error.exception.status_code, 422)
                self.assertIn(words, error.exception.detail)

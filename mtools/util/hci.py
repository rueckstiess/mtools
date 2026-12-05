#!/usr/bin/env python3
"""Utility for working with datetimes."""

import re
from datetime import datetime, timedelta

from dateutil import parser
from dateutil.tz import tzutc
from dateutil.utils import default_tzinfo

from mtools.util import OrderedDict


class DateTimeBoundaries(object):
    """Object for working with datetime boundaries."""

    timeunits = ['secs', 'sec', 's', 'mins', 'min', 'm', 'months', 'month',
                 'mo', 'hours', 'hour', 'h', 'days', 'day', 'd', 'weeks',
                 'week', 'w', 'years', 'year', 'y']
    weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

    dtRegexes = OrderedDict([
        # special constants
        ('constant', re.compile(r'(now|start|end|today|yesterday)' +
                                r'($|\s+)')),
        # weekday: Mon, Wed, Sat
        ('weekday', re.compile(r'(' + r'|'.join(weekdays) + r')' + r'($|\s+)')),
        # 11:59:00.123, 1:13:12.004  (also match timezone postfix like Z or
        # +0700 or -05:30)
        # ('time',     re.compile('(?P<hour>\d{1,2}):(?P<minute>\d{2,2})' +
        # '(?::(?P<second>\d{2,2})(?:.(?P<microsecond>\d{3,3}))?)
        # ?(?P<timezone>[0-9Z:\+\-]+)?' + '($|\s+)')),
        # offsets: +3min, -20s, +7days  (see timeunits above)
        ('offset', re.compile(r'(?P<operator>[\+-])(?P<value>\d+)(?P<unit>' +
                              r'|'.join(timeunits) + r')' + r'($|\s+)'))
    ])

    def __init__(self, start, end):
        """Initialize DateTimeBoundaries with true start/end datetime objs."""
        if start > end:
            raise ValueError('Error in DateTimeBoundaries: end cannot '
                             'be before start datetime.')

        # make sure all datetimes are timezone-aware
        self.start = start
        if not self.start.tzinfo:
            self.start = self.start.replace(tzinfo=tzutc())

        self.end = end
        if not self.end.tzinfo:
            self.end = self.end.replace(tzinfo=tzutc())

    @staticmethod
    def _replace_year(dt, year):
        """Return dt in the given year, or None if that day does not exist."""
        try:
            return dt.replace(year=year)
        except ValueError:
            # Feb 29 in a year that is not a leap year.
            return None

    def _parse_datetime(self, text, default):
        """Parse text, trying the previous year for a missing leap day.

        A yearless ``Feb 29`` does not exist in most years. Try the year
        before the default. Range checks wait until after any offset is
        applied, so a day that overlaps the log (or lands in it after
        ``+12h``) is kept. An explicit year such as ``Feb 29 2025`` still
        fails on the retry.
        """
        try:
            return parser.parse(text, default=default), False
        except ValueError:
            prior = datetime(default.year - 1, 1, 1, default.hour,
                             default.minute, default.second,
                             default.microsecond, default.tzinfo)
            return parser.parse(text, default=prior), True

    def string2dt(self, s, lower_bound=None):
        """Return datetime from a given string."""
        original_s = s

        result = {}
        dt = None
        leap_fallback = False

        # if s is completely empty, return start or end,
        # depending on what parameter is evaluated
        if s == '':
            return self.end if lower_bound else self.start

        # first try to match the defined regexes
        for idx in self.dtRegexes:
            regex = self.dtRegexes[idx]
            mo = regex.search(s)
            # if match was found, cut it out of original string and
            # store in result
            if mo:
                result[idx] = mo
                s = s[:mo.start(0)] + s[mo.end(0):]

        # handle constants
        if 'constant' in result:
            constant = result['constant'].group(0).strip()
            if constant == 'end':
                dt = self.end
            elif constant == 'start':
                dt = self.start
            elif constant == 'today':
                dt = datetime.now().replace(hour=0, minute=0, second=0,
                                            microsecond=0)
            elif constant == 'yesterday':
                dt = datetime.now().replace(hour=0, minute=0, second=0,
                                            microsecond=0) - timedelta(days=1)
            elif constant == 'now':
                dt = datetime.now()

        elif 'weekday' in result:
            weekday = result['weekday'].group(0).strip()
            # assume most-recently occured weekday in logfile
            most_recent_date = self.end.replace(hour=0, minute=0, second=0,
                                                microsecond=0)
            offset = (most_recent_date.weekday() -
                      self.weekdays.index(weekday)) % 7
            dt = most_recent_date - timedelta(days=offset)

        # if anything remains unmatched, try parsing it with dateutil's parser
        if s.strip() != '':
            try:
                if dt:
                    dt = default_tzinfo(parser.parse(s, default=dt), tzutc)
                else:
                    # check if it's only time, then use the start dt as
                    # default, else just use the current year
                    if re.match(r'(?P<hour>\d{1,2}):(?P<minute>\d{2,2})'
                                r'(?::(?P<second>\d{2,2})'
                                r'(?:.(?P<microsecond>\d{3,3}))?)?'
                                r'(?P<timezone>[0-9Z:\+\-]+)?$', s):
                        default = self.end if lower_bound else self.start
                    else:
                        default = datetime(self.end.year, 1, 1, 0, 0, 0)
                    default = default.replace(second=0, microsecond=0)

                    dt, leap_fallback = self._parse_datetime(s, default)

            except ValueError:
                raise ValueError("Error in DateTimeBoundaries: "
                                 "can't parse datetime from %s" % s)

        if not dt:
            dt = lower_bound or self.end

        # if no timezone specified, use the one from the logfile
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=self.start.tzinfo)

        # time is applied separately (not through the parser) so that string
        # containing only time don't use today as default date
        # (parser behavior)
        # if 'time' in result:
        #     dct = dict((k, int(v))
        #                for k,v in six.iteritems(result['time'].groupdict(0)))
        #     dct['microsecond'] *= 1000
        #     dt = dt.replace(**dct)

        # apply offset after recording the parsed calendar day, so a
        # leap-day fallback can be validated on the adjusted boundary
        parsed_day = dt
        if 'offset' in result:

            # separate in operator, value, unit
            dct = result['offset'].groupdict()

            mult = 1
            if dct['unit'] in ['s', 'sec', 'secs']:
                dct['unit'] = 'seconds'
            elif dct['unit'] in ['m', 'min', 'mins']:
                dct['unit'] = 'minutes'
            elif dct['unit'] in ['h', 'hour', 'hours']:
                dct['unit'] = 'hours'
            elif dct['unit'] in ['d', 'day', 'days']:
                dct['unit'] = 'days'
            elif dct['unit'] in ['w', 'week', 'weeks']:
                dct['unit'] = 'days'
                mult = 7
            elif dct['unit'] in ['mo', 'month', 'months']:
                dct['unit'] = 'days'
                mult = 30.43
            elif dct['unit'] in ['y', 'year', 'years']:
                dct['unit'] = 'days'
                mult = 365.24

            if dct['operator'] == '-':
                mult *= -1

            # %i in the old eval() call truncated month and year
            # multipliers. Keep that truncation.
            amount = int(mult * int(dct['value']))
            dt = dt + timedelta(**{dct['unit']: amount})

        # if parsed datetime is out of bounds and no year specified,
        # try to adjust year
        year_present = re.search(r'\d{4,4}', original_s)

        if not year_present and 'constant' not in result:
            if dt < self.start:
                adjusted = self._replace_year(dt, dt.year + 1)
            elif dt > self.end:
                adjusted = self._replace_year(dt, dt.year - 1)
            else:
                adjusted = dt

            # A missing Feb 29 stays put. __call__ then limits it to the log.
            if adjusted and self.start <= adjusted <= self.end:
                dt = adjusted

        if leap_fallback:
            # Accept an offset-adjusted time in the log, or a calendar
            # day that overlaps it so __call__ can clip midnight or a
            # time before the first event. Reject a leap day that the
            # log never contains.
            day_start = parsed_day.replace(hour=0, minute=0, second=0,
                                           microsecond=0)
            if day_start.tzinfo is None:
                day_start = day_start.replace(tzinfo=self.start.tzinfo)
            day_end = day_start + timedelta(days=1)
            day_overlaps = day_end > self.start and day_start <= self.end
            if not (self.start <= dt <= self.end or day_overlaps):
                raise ValueError("Error in DateTimeBoundaries: "
                                 "can't parse datetime from %s"
                                 % original_s)

        return dt

    def __call__(self, from_str=None, to_str=None):
        """Set the boundaries based on `from` and `to` strings."""
        from_dt = self.string2dt(from_str, lower_bound=None)
        to_dt = self.string2dt(to_str, lower_bound=from_dt)

        if to_dt < from_dt:
            raise ValueError('Error in DateTimeBoundaries: lower bound is '
                             'greater than upper bound.')

        # limit from and to at the real boundaries
        if to_dt > self.end:
            to_dt = self.end

        if from_dt < self.start:
            from_dt = self.start

        return from_dt, to_dt


if __name__ == '__main__':

    dtb = DateTimeBoundaries(parser.parse('Apr 8 2014 13:00-0400'),
                             parser.parse('Apr 10 2014 16:21-0400'))
    lower, upper = dtb('2014-04-08T13:21-0400', '')
    print("lower %s" % lower)
    print("upper %s" % upper)
    print(dtb.string2dt("start +3h"))

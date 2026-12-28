"""Resolve scalar versions without assuming an ordering inside a clock bucket."""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import re
from zoneinfo import ZoneInfo

from .snapshot import UNAVAILABLE
from .snapshot_io import require


UTC = timezone.utc
ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}"
                 r"(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-](?:[01][0-9]|2[0-3]):?[0-5][0-9])?")


def compact_pattern(fmt):
    # strptime accepts 0907 as 09:00:07 for %H%M%S. Only delimited parts may omit padding.
    numeric = r'%[YmdHIMSf]'
    if not re.search(numeric + numeric, fmt):
        return None
    pattern = []
    for match in re.finditer(r'%.|.', fmt):
        part = match[0]
        if part == '%p':
            pattern.append(r'\D+')
        elif part == '%z':
            pattern.append(r'(?:Z|[+-][0-9:.]+)')
        elif part.startswith('%'):
            width = {'%Y': 4, '%f': 6}.get(part, 2)
            adjacent = (re.fullmatch(numeric, fmt[max(0, match.start() - 2):match.start()]) or
                        re.match(numeric, fmt[match.end():]))
            pattern.append(r'[0-9]{%d,%d}' % (width if adjacent else 1, width))
        else:
            pattern.append(re.escape(part))
    return re.compile(''.join(pattern))


class Clock:
    def __init__(self, precision, zone='offset', fmt='iso'):
        require(precision in ('second', 'minute'), 'select second or minute precision')
        self.minute = precision == 'minute'
        self.zone = None if zone == 'offset' else ZoneInfo(zone)
        self.fmt = fmt
        if fmt != 'iso':
            directives = re.findall(r'%([a-zA-Z])', fmt)
            hours = set(directives).intersection('HIp')
            require(re.fullmatch(r'(?:%[YmdHIMpSfz]|[^%])+', fmt) and
                    set('YmdM') <= set(directives) and hours in ({'H'}, {'I', 'p'})
                    and (self.minute or 'S' in directives) and len(directives) == len(set(directives)),
                    'specify the full date and time at the declared precision')
            self.compact = compact_pattern(fmt)

    def read(self, raw, *, boundary=False):
        text = raw.strip()
        if self.fmt == 'iso':
            require(ISO.fullmatch(text) and (self.minute or text[16:17] == ':'),
                    'expected ISO date and time at the declared precision')
            # Older supported Python versions need a colon in the offset and six fractional digits.
            text = re.sub(r'([+-]\d\d)(\d\d)$', r'\1:\2', text.replace('Z', '+00:00'))
            text = re.sub(r'\.(\d+)', lambda m: '.' + m[1].ljust(6, '0'), text)
            value = datetime.fromisoformat(text)
        else:
            require(self.compact is None or self.compact.fullmatch(text),
                    'use full-width digits for adjacent time components')
            value = datetime.strptime(text, self.fmt)
        if value.tzinfo is None:
            require(self.zone is not None, 'provide a numeric offset or the confirmed source zone')
            possibilities = {value.replace(tzinfo=self.zone, fold=i).astimezone(UTC) for i in (0, 1)}
            valid = [t for t in possibilities if t.astimezone(self.zone).replace(tzinfo=None) == value]
            require(len(valid) == 1, 'ambiguous or nonexistent local time; supply an explicit offset')
            value = valid[0]
        value = value.astimezone(UTC)
        bucket = value.replace(microsecond=0, second=0 if self.minute else value.second)
        require(not boundary or bucket == value, 'align coverage boundaries to the declared precision')
        return bucket


def state(value):
    if value is UNAVAILABLE:
        return 'ambiguous_blank'
    return 'confirmed_clear' if value is None else 'value'


@dataclass(frozen=True)
class Fact:
    effective: datetime
    value: object
    available: datetime = None
    old: object = UNAVAILABLE
    deleted: bool = False

    @property
    def visible(self):
        return self.effective if self.available is None else max(self.effective, self.available)


class Timeline:
    def __init__(self, facts, observed, counts, timing=False):
        buckets = defaultdict(set)
        for fact in facts:
            buckets[fact.visible].add(fact)
        self.times = sorted(buckets)
        self.states = []
        self.timing = [] if timing and observed else None
        contenders = {}
        last = UNAVAILABLE
        newest = None
        winners = set()
        for time in self.times:
            versions = buckets[time]
            old = UNAVAILABLE
            if observed:
                # Only already visible facts can compete, even when effective times coincide.
                previous = newest
                for fact in versions:
                    if newest is None or fact.effective > newest:
                        newest = fact.effective
                        winners = {fact.value}
                    elif fact.effective == newest:
                        winners.add(fact.value)
                conflict = len(winners) > 1
                value = next(iter(winners))
                if self.timing is not None:
                    # Two distinct values suffice to explain a conflict, even across delivery buckets.
                    clocks = sorted({(f.effective, f.available) for f in versions})
                    if newest != previous:
                        contenders.clear()
                    for fact in sorted(versions, key=lambda f: f.available):
                        if fact.effective == newest and len(contenders) < 2:
                            contenders.setdefault(fact.value, (fact.effective, fact.available))
                    older = next((pair for pair in reversed(clocks) if pair[0] < newest), None)
                    tied = (clocks[0], clocks[-1]) if len(clocks) > 1 else (clocks[0],)
                    self.timing.append((tuple(contenders.values()), older, tied))
            else:
                conflict = len(versions) > 1
                change = next(iter(versions))
                value, old = change.value, change.old
            if conflict:
                last, reason = UNAVAILABLE, 'unordered_changes'
                counts['conflicting_buckets'] += 1
            elif not observed and change.deleted:
                last, reason = UNAVAILABLE, 'deleted_change'
            elif old is not UNAVAILABLE and last is not UNAVAILABLE and old != last:
                # A later old value diagnoses the chain, never seeds or rewrites an earlier state.
                last, reason = UNAVAILABLE, 'broken_chain'
                counts['chain_discontinuities'] += 1
            else:
                last, reason = value, state(value)
            self.states.append((last, reason))

    def context(self, cutoff, reason):
        """Bound the preview to the next two visibility buckets, even on long histories."""
        end = bisect_right(self.times, cutoff)
        details = {}

        def relative(pair):
            return [int((stamp - cutoff).total_seconds()) for stamp in pair]

        if self.timing is not None:
            if end:
                contenders, older, tied = self.timing[end - 1]
                if reason in ('cutoff_tie', 'unordered_changes'):
                    unresolved = tied if reason == 'cutoff_tie' else contenders
                    details['unresolved'] = [relative(pair) for pair in unresolved]
                else:
                    details['selected'] = relative(contenders[0])
                    if older:
                        details['older'] = relative(older)
            if end < len(self.times):
                details['later'] = [relative(bucket[-1]) for _, _, bucket in self.timing[end:end + 2]]
        else:
            if end and reason != 'cutoff_tie':
                details['crm'] = int((self.times[end - 1] - cutoff).total_seconds())
            if end < len(self.times):
                details['nextCrm'] = int((self.times[end] - cutoff).total_seconds())
        return details

    def at(self, cutoff):
        i = bisect_right(self.times, cutoff) - 1
        if i < 0:
            return UNAVAILABLE, 'no_prior_evidence'
        if self.times[i] == cutoff:
            return UNAVAILABLE, 'cutoff_tie'
        return self.states[i]

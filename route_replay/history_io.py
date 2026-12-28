"""Project selected columns into typed attempts and independent field timelines."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
import re
import unicodedata

from .evaluation import check_feature, check_identity
from .history_time import Clock, Fact, Timeline, state
from .snapshot import UNAVAILABLE
from .snapshot_io import DELIMITERS, alias, config, exact, local_file, mapping, parse_cell, require, table


def clean(text):
    return isinstance(text, str) and text and text.isprintable() and text == text.strip()


OUTPUT_ROLES = {
    'eventnumber', 'baselinerule', 'candidaterule', 'baselinehits', 'candidatehits', 'fieldstates',
    'blockedfields', 'blockingreasons', 'fieldcoverage', 'fieldgaps', 'blankcounts', 'releaseapproval',
    'paired', 'baselineagreement', 'baselinecorrectness', 'candidatecorrectness', 'candidateerrors',
    'baselineviolations', 'candidateviolations', 'newviolations', 'violations', 'declaredstatus', 'outcomes',
    'stillcorrect', 'corrected', 'regressed', 'stillincorrect', 'labeledindeterminate', 'changedwithoutlabel',
    'indeterminate', 'comparable', 'changed', 'unchanged', 'moves', 'movements', 'changedorunknownsample',
    'missingattempts', 'extraattempts', 'requirecapturedunmet', 'observedcoverage', 'expectedcoverage',
    'observedprovenance', 'expectedprovenance', 'maxnewregressions', 'maxcandidateerrors', 'minevaluated',
    'requirebaselineagreement', 'requirechangedlabels', 'maxchanged', 'insufficient', 'incomplete',
}


def role_token(name):
    require(clean(name), 'expected a nonempty mapped name')
    text = unicodedata.normalize('NFKC', name)
    token = ''.join(c for c in unicodedata.normalize('NFKD', text.casefold()) if c.isalnum())
    if text.casefold().endswith('__c'):
        token = token[:-1]
    return token


def check_evaluation_roles(attempt, fields):
    metadata = {'decisionfrom', 'decisionuntil', 'historymode'}
    key = role_token(attempt)
    require(key not in metadata and not re.fullmatch(
        r'(?:hubspot|hs|salesforce|sf|crm)?(?:record|entity|object|lead|account|company|contact|crm)id', key),
        'use an attempt key, not an entity ID or evidence heading')
    for name, field in fields.items():
        require(not metadata.intersection((role_token(name), role_token(field['column']))),
                'do not select evaluation metadata as features')


RESULT_ROLE = re.compile(
    r'(?:expected|recorded|observed|actual|adjudicated|reviewed|predicted|correct|native|baseline|candidate|'
    r'evaluation|final|assigned)?(?:routing)?(action|route|decision|destination|outcome|result|label|assignment|owner|ownerid)'
    r'(?:id|code|name|c)?')


def role(name, *, identity=False, feature=False, attempt=False):
    token = role_token(name)
    result = RESULT_ROLE.fullmatch(token)
    # Decision can name the clock or its ID, but must never supply a policy predicate.
    require(not result or (not feature and result[1] == 'decision'),
            'keep results and recorded actions out of the input mapping')
    require(token and token not in OUTPUT_ROLES and token not in {
            'expected', 'observed', 'baseline', 'candidate', 'provenance', 'groundtruth',
            'goldlabel', 'iscorrect', 'reviewedintent', 'accionregistrada',
            'rutaesperada', 'resultadoesperado', 'destinoesperado', 'baselineagrees', 'businessoutcome'},
        'keep results and recorded actions out of the input mapping')
    if identity:
        check_identity(token)
        require(not re.search(r'(?:row|record|line)(?:number|num|no|order|index|position|ordinal)$', token)
                and not token.endswith(('correoelectronico', 'numerodefila', 'timestamp'))
                and token not in {'nombre', 'fila', 'time', 'date', 'createddate', 'decisiontime'},
                'use stable opaque keys, not names, times or positions')
    if attempt:
        require(not token.endswith(('historyid', 'historyrowid', 'changeid', 'changerowid', 'observationid'))
                and not re.fullmatch(r'(?:event|attempt|decision)(?:number|num|no|order|index|position|ordinal)', token),
                'use an attempt ID, not an ordinal or history row ID')
    if feature:
        check_feature(token)
        require(token not in {'id', 'leadid', 'contactid', 'accountid', 'attempt', 'attemptid', 'eventid',
                              'historyid', 'changeid', 'observationid'}, 'do not select keys as policy inputs')


def opaque(value):
    require(clean(value) and '@' not in value, 'expected a nonempty opaque identifier without @')
    return value


def unique(seen, value):
    require(opaque(value) not in seen, 'duplicate identifier in source')
    seen.add(value)
    return value


@dataclass
class Attempt:
    number: int
    key: str
    entity: str
    values: dict
    reasons: dict
    cutoff: datetime


class Inputs:
    def __init__(self, path, *, timing=False):
        self.folder = path.resolve().parent
        m = self.run = config(path, 'mode revision window decision_from precision expected_events mapping '
                             'baseline candidate events history clear', optional=('expected_ids',))
        self.mode = m['mode']
        require(self.mode in ('intake', 'captured', 'observed', 'crm_proxy') and alias(m['revision']),
                'select a supported evidence mode and one revision alias')
        self.join = self.mode in ('observed', 'crm_proxy')
        require(isinstance(m['history'], list) and bool(m['history']) == self.join,
                'provide history only for observed or CRM proxy runs')
        self.boundaries = Clock(m['precision'])
        require(isinstance(m['window'], list) and len(m['window']) == 2, 'expected a two-element window')
        self.start, self.end = (self.boundaries.read(x, boundary=True) for x in m['window'])
        self.first = self.boundaries.read(m['decision_from'], boundary=True)
        require(self.start <= self.first < self.end, 'check evidence start, decision start and exclusive end')
        size = m['expected_events']
        require(size is None or type(size) is int and size >= 0, 'expected a nonnegative control total or null')
        self.expected = None
        if 'expected_ids' in m:
            ids = m['expected_ids']
            require(isinstance(ids, list) and m['events']['event'] is not None, 'expected IDs need an event key')
            self.expected = {opaque(key) for key in ids}
            require(len(ids) == len(self.expected), 'duplicate expected attempt ID')
        self.spec = mapping(local_file(self.folder, m['mapping']))
        self.fields = self.spec['fields']
        role(self.spec['id'], identity=True)
        for name, field in self.fields.items():
            role(name, feature=True)
            role(field['column'], feature=True)
        self.clear = m['clear']
        if self.clear is not None:
            require(clean(self.clear) and not re.fullmatch(r'-?[0-9]+', self.clear)
                    and all(self.clear not in f.get('values', {}) for f in self.fields.values()),
                    'clear marker must be distinct from all mapped values')
        self.lengths = set()
        self.files = set()
        self.counts = Counter()
        self.covered = set()
        self.opening = set()
        self.row_ids = set()
        self.hits = Counter()
        self.facts = defaultdict(list)
        self.index = {}
        if self.join:
            self._history(m['history'], timing)

    def _clock(self, source):
        return Clock(self.run['precision'], source['zone'], source['format'])

    def _table(self, source, *, positional=False):
        path = local_file(self.folder, source['file'])
        info = path.stat()
        # A change row must never double as a routing attempt, even under another filename.
        token = info.st_dev, info.st_ino
        require(token not in self.files, 'use separate files for attempts and each history source')
        self.files.add(token)
        require(source['sep'] in DELIMITERS, 'unsupported delimiter')
        return table(path, source['sep'], positional=positional)

    def _rows(self, source, columns):
        selected = [c for c in columns if c is not None]
        for column in selected:
            role(column)
        with self._table(source) as (headers, rows):
            require(len(set(selected)) == len(selected) and set(selected) <= set(headers),
                    'missing or overlapping column; inspect --headers privately and check the mapping')
            indices = [headers.index(c) for c in selected]
            for n, cells in rows:
                yield n, {name: cells[i] for name, i in zip(selected, indices)}

    def _entity(self, value):
        opaque(value)
        if self.spec['source'] == 'salesforce.lead' and len(value) in (15, 18):
            self.lengths.add(len(value))
            require(len(self.lengths) == 1, 'mixed Salesforce ID lengths')
        return value

    def _value(self, name, raw, n):
        if not raw.strip():
            return UNAVAILABLE
        if raw == self.clear:
            return None
        return parse_cell(raw, self.fields[name], n, name)

    def _add(self, entity, field, fact):
        if self.start <= fact.visible < self.end:
            self.facts[entity, field].append(fact)
            if not fact.deleted:
                self.counts['facts'] += 1
        else:
            self.counts['facts_outside_window'] += 1

    def _cover(self, name):
        require(name in self.fields and name not in self.covered, 'expected one version stream per mapped field')
        self.covered.add(name)

    def _history(self, sources, timing):
        for src in sources:
            kind = src['kind']
            if self.mode == 'observed':
                require(kind == 'observations' and len(sources) == 1,
                        'mode "observed" requires one history stream with kind "observations"')
                self._long(src, observed=True)
            elif kind == 'changes':
                self._long(src, observed=False)
            elif kind == 'wide':
                self._wide(src)
            else:
                require(kind == 'snapshot', 'unsupported CRM history source')
                self._opening(src)
        require(self.covered == self.fields.keys(), 'every field needs a history stream, not just a snapshot')
        self.counts['change_fields_without_rows'] = sum(n == 0 for n in self.hits.values())
        self.index = {pair: Timeline(facts, self.mode == 'observed', self.counts, timing)
                      for pair, facts in self.facts.items()}
        self.facts.clear()

    def _opening(self, src):
        exact(src, 'kind file sep at entity fields')
        at = self.boundaries.read(src['at'], boundary=True)
        require(at == self.start, 'opening evidence must be dated at the coverage start')
        fields = src['fields']
        require(fields and fields.keys() <= self.fields.keys() and not self.opening.intersection(fields),
                'expected one opening column per selected property')
        self.opening.update(fields)
        role(src['entity'], identity=True)
        for col in fields.values():
            role(col, feature=True)
        seen = set()
        for n, row in self._rows(src, [src['entity'], *fields.values()]):
            entity = unique(seen, self._entity(row[src['entity']]))
            for name, col in fields.items():
                self._add(entity, name, Fact(at, self._value(name, row[col], n)))

    def _wide(self, src):
        exact(src, 'kind file sep zone format key entity_column positions ignore')
        name, pairs, pos = src['key'], src['positions'], src['entity_column']
        self._cover(name)
        clock = self._clock(src)
        with self._table(src, positional=True) as (headers, rows):
            require(isinstance(pairs, list) and pairs and all(isinstance(p, list) and len(p) == 2 for p in pairs)
                    and isinstance(src['ignore'], list), 'expected value and timestamp pairs')
            mapped = [pos, *src['ignore'], *(i for pair in pairs for i in pair)]
            require(all(type(i) is int for i in mapped) and sorted(mapped) == list(range(1, len(headers) + 1)),
                    'account for every wide column exactly once')
            role(headers[pos - 1], identity=True)
            for val, time in pairs:
                role(headers[val - 1], feature=True)
                role(headers[time - 1])
            seen = set()
            for n, row in rows:
                entity = unique(seen, self._entity(row[pos - 1]))
                for val, time in pairs:
                    raw, stamp = row[val - 1], row[time - 1]
                    if raw.strip() or stamp.strip():
                        self._add(entity, name, Fact(clock.read(stamp), self._value(name, raw, n)))

    def _long(self, src, *, observed):
        exact(src, 'kind file sep zone format cols fields')
        clock = self._clock(src)
        c, fields = src['cols'], src['fields']
        exact(c, 'id entity field ' + ('effective available value' if observed else 'time new old type deleted'))
        for key in ('id', 'entity'):
            role(c[key], identity=True)
        for key, column in c.items():
            if column is None and key in ('type', 'old', 'deleted'):
                continue
            role(column, feature=key in ('new', 'old', 'value', 'field'))
        require(fields, 'map the exported field codes')
        for code, spec in fields.items():
            role(code, feature=True)
            if observed:
                self._cover(spec)
            else:
                exact(spec, 'key types')
                self._cover(spec['key'])
                self.hits[spec['key']] = 0
                types = spec['types']
                require(isinstance(types, list) and all(clean(t) for t in types) and (not types or c['type']),
                        'specify the exported types and type column')
        for n, row in self._rows(src, c.values()):
            unique(self.row_ids, row[c['id']])
            entity = self._entity(row[c['entity']])
            spec = fields.get(row[c['field']])
            if observed:
                require(spec is not None, 'unmapped observed property')
                self._add(entity, spec, Fact(clock.read(row[c['effective']]), self._value(spec, row[c['value']], n),
                                             available=clock.read(row[c['available']])))
                continue
            if c['deleted']:
                flag = row[c['deleted']].strip().lower()
                require(flag in ('true', 'false', '1', '0'), 'invalid deletion flag')
                if flag in ('true', '1'):
                    self.counts['excluded_deleted'] += 1
                    if spec is not None:
                        # A known hole ends the last anchor without trusting the excluded payload.
                        self._add(entity, spec['key'], Fact(clock.read(row[c['time']]), UNAVAILABLE, deleted=True))
                    continue
            if spec is None:
                self.counts['other_fields'] += 1
                continue
            name = spec['key']
            self.hits[name] += 1
            require(not spec['types'] or row[c['type']] in spec['types'], 'unexpected exported field type')
            old = self._value(name, row[c['old']], n) if c['old'] else UNAVAILABLE
            self._add(entity, name, Fact(clock.read(row[c['time']]), self._value(name, row[c['new']], n), old=old))

    def attempts(self):
        src = self.run['events']
        exact(src, 'file sep zone format event entity time revision')
        clock = self._clock(src)
        for key in ('entity', 'event'):
            if self.mode != 'intake' or src[key] is not None:
                role(src[key], identity=True, attempt=key == 'event')
        role(src['time'])
        require(self.spec['id'] not in (src['event'], src['time'], src['revision']),
                'keep the reserved entity column separate from attempt metadata')
        require(src['sep'] == self.spec['delimiter'] and (src['entity'] is None or src['entity'] == self.spec['id']),
                'match the mapping delimiter and entity heading to the roster')
        columns = [src[k] for k in ('entity', 'event', 'time', 'revision')]
        if not self.join:
            columns.extend(f['column'] for f in self.fields.values())
        seen = set()
        for n, row in self._rows(src, columns):
            key = unique(seen, row[src['event']]) if src['event'] else None
            entity = self._entity(row[src['entity']]) if src['entity'] else None
            require(not src['revision'] or row[src['revision']] == self.run['revision'], 'split mixed revisions')
            cutoff = clock.read(row[src['time']])
            require(self.first <= cutoff < self.end, 'attempt outside decision window')
            values, reasons = {}, {}
            for name, field in self.fields.items():
                if self.join:
                    series = self.index.get((entity, name))
                    values[name], reasons[name] = series.at(cutoff) if series else (UNAVAILABLE, 'no_prior_evidence')
                else:
                    values[name] = self._value(name, row[field['column']], n)
                    reasons[name] = state(values[name])
            yield Attempt(n, key, entity, values, reasons, cutoff)

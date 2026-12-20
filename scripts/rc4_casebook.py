"""Materialize operator-owned RC4 requirements and deterministic acceptance cases."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from contest.p0_workflow import contract

PLACEHOLDER_IMAGE = 'python@sha256:' + '0' * 64


def triples(*items):
    return [{'id': name, 'input': given, 'expected': expected} for name, given, expected in items]


def step(method, path, response, *, body=None, status=200, html=False):
    request = {'method': method, 'path': path}
    if method != 'GET' and body is not None:
        request['body'] = body
    if html:
        request['response'] = 'html'
    return request, {'status': status, 'body': response}


def scenario(name, *steps):
    return name, [s[0] for s in steps], [s[1] for s in steps]


CLI = {
    'L1': [
        ('compact-ranges', 'Read a list of integers. Remove duplicates, sort, and return inclusive '
         '[start,end] pairs for consecutive runs.',
         [('unordered', [7, 3, 2, 4, 7], [[2, 4], [7, 7]]), ('empty', [], [])],
         [('negative', [0, -3, -1, -2, 4], [[-3, 0], [4, 4]]), ('single', [0, 0], [[0, 0]])]),
        ('first-missing', 'Read a list of integers. Return the smallest positive integer absent from the list.',
         [('gap', [3, 4, -1, 1], 2), ('empty', [], 1)],
         [('unsorted', [2, 1, 2, 4], 3), ('nonpositive', [0, -1], 1)]),
        ('runs', 'Read a string and return [character,count] pairs for each adjacent run. Count Unicode code points.',
         [('repeat', 'aaabbca', [['a', 3], ['b', 2], ['c', 1], ['a', 1]]), ('empty', '', [])],
         [('unicode', '中中🙂中', [['中', 2], ['🙂', 1], ['中', 1]]), ('space', ' \t ', [[' ', 1], ['\t', 1], [' ', 1]])]),
        ('tally-ties', 'Read a list of strings. Return all strings tied for the highest frequency, '
         'in Unicode code point order. Empty input returns [].',
         [('winning', ['b', 'a', 'b', 'c'], ['b']), ('empty', [], [])],
         [('tie', ['林', 'a', '林', 'a', 'B'], ['a', '林']), ('blank', ['', 'a'], ['', 'a'])]),
        ('stable-partition', 'Read {"values":[integers],"pivot":integer}. Return three lists, below, equal '
         'and above pivot in that order, preserving input order within each.',
         [('mixed', {'values': [5, 2, 3, 1, 7, 3], 'pivot': 3}, [[2, 1], [3, 3], [5, 7]]),
          ('zero', {'values': [], 'pivot': 0}, [[], [], []])],
         [('signed', {'values': [-2, 0, -3, 0], 'pivot': -2}, [[-3], [-2], [0, 0]]),
          ('equal', {'values': [9, 9], 'pivot': 9}, [[], [9, 9], []])]),
        ('matrix-sparse', 'Read a rectangular integer matrix. Return nonzero cells as zero-based '
         '[row,column,value] triples in row-major order.',
         [('table', [[0, 3], [4, 0]], [[0, 1, 3], [1, 0, 4]]), ('empty', [], [])],
         [('rectangular', [[0, -1, 2, 0], [5, 0, 0, 9]], [[0, 1, -1], [0, 2, 2], [1, 0, 5], [1, 3, 9]]),
          ('zero', [[0], [0]], [])]),
        ('balanced-tokens', 'Read a string. Return true if bracket characters ()[]{} are properly nested '
         'and paired, ignoring all other characters. Return false otherwise.',
         [('nested', 'f([x,{y}])', True), ('crossed', '([)]', False)],
         [('leading-close', ') (', False), ('no-brackets', '零🙂', True)]),
        ('revision-diff', 'Read {"before":[strings],"after":[strings]}. Treat inputs as sets. Return '
         '{"added":[...],"removed":[...]} with arrays sorted by code point.',
         [('change', {'before': ['a', 'b'], 'after': ['b', 'c']}, {'added': ['c'], 'removed': ['a']}),
          ('no-change', {'before': ['a'], 'after': ['a']}, {'added': [], 'removed': []})],
         [('duplicates', {'before': ['a', 'a', 'B'], 'after': ['z', 'A', 'a']},
           {'added': ['A', 'z'], 'removed': ['B']}),
          ('removed-all', {'before': ['林', 'A'], 'after': []}, {'added': [], 'removed': ['A', '林']})]),
    ],
    'L2': [
        ('timesheet', 'Aggregate signed integer minute adjustments by project code. Read a list of '
         '[project,minutes] pairs. Return [project,total] rows sorted by code point, retaining zero totals.',
         [('multiple', [['a', 15], ['b', 25], ['a', 5]], [['a', 20], ['b', 25]]), ('empty', [], [])],
         [('corrections', [['B', 5], ['a', -2], ['B', -5]], [['B', 0], ['a', -2]]),
          ('unicode', [['林', 1], ['A', 1]], [['A', 1], ['林', 1]])]),
        ('csv-head', 'Read {"csv":string,"limit":nonnegative integer}. Parse comma-delimited CSV '
         'with Python standard CSV rules, preserve the header as an array and return '
         '{"header":[],"rows":[]} up to limit data rows. Empty text has no header.',
         [('quotes', {'csv': 'a,b\n"x,y",z\nx,q\n', 'limit': 1}, {'header': ['a', 'b'], 'rows': [['x,y', 'z']]}),
          ('empty', {'csv': '', 'limit': 1}, {'header': [], 'rows': []})],
         [('multiline', {'csv': 'a,b\r\n"foo\nbar","a""b"\r\n', 'limit': 3},
           {'header': ['a', 'b'], 'rows': [['foo\nbar', 'a"b']]}),
          ('zero', {'csv': 'id,name\n1,A', 'limit': 0}, {'header': ['id', 'name'], 'rows': []})]),
        ('uri-query', 'Read a URL string. Parse the query as form data in UTF-8, decode escaped '
         'characters and plus signs, retain empty values and repeated keys in original order. '
         'Return an object mapping keys to lists of values; ignore the fragment.',
         [('repeat', 'https://demo.invalid/?a=1&b=&a=2#top', {'a': ['1', '2'], 'b': ['']}),
          ('none', 'https://demo.invalid/#x=1', {})],
         [('escaping', 'https://demo.invalid/?a+b=%E6%9E%97&x=%2B', {'a b': ['林'], 'x': ['+']}),
          ('bare', '/?debug&flag=', {'debug': [''], 'flag': ['']})]),
        ('ledger-balances', 'Read cash movements as a list of objects with id, account, and integer cents. '
         'Keep the first occurrence of each id globally and return totals by account, keeping zero totals.',
         [('dedup', [{'id': 1, 'account': 'A', 'cents': 7}, {'id': 1, 'account': 'B', 'cents': 9}],
           {'A': 7}), ('empty', [], {})],
         [('adjust', [{'id': 2, 'account': 'A', 'cents': -7}, {'id': 3, 'account': 'A', 'cents': 7},
                      {'id': 4, 'account': 'B', 'cents': -10}], {'A': 0, 'B': -10}),
          ('zero', [{'id': 0, 'account': 'A', 'cents': 0}], {'A': 0})]),
        ('phone-redact', 'Read a string. Replace any run of exactly 11 consecutive ASCII digits with '
         'its first 3 digits, four asterisks, and last 4 digits. Leave other runs and text unchanged.',
         [('contact', 'call 13812345678.', 'call 138****5678.'), ('short', '120 and 001', '120 and 001')],
         [('adjacent', '138123456780,00000000000', '138123456780,000****0000'),
          ('nonascii', '１２３４５６７８９０１/19999999999', '１２３４５６７８９０１/199****9999')]),
        ('expense-summary', 'Read a list of [category,amount] rows, where amount is a signed decimal string '
         'with exactly two decimal places. Sum in integer cents. Return sorted [category,amount] rows '
         'with exactly two decimals and no negative zero.',
         [('sum', [['taxi', '12.10'], ['taxi', '-2.05']], [['taxi', '10.05']]), ('empty', [], [])],
         [('refund', [['A', '-1.99'], ['A', '1.99'], ['B', '-0.01']], [['A', '0.00'], ['B', '-0.01']]),
          ('precision', [['x', '1000000000000000.99'], ['x', '0.02']], [['x', '1000000000000001.01']])]),
        ('slug-index', 'Read a list of headings. Lowercase each, replace runs of non-ASCII-alphanumeric '
         'characters with a hyphen, trim hyphens, and use "entry" if empty. Keep input order. If a slug '
         'has been used, try -2, -3 etc. after the original slug until a free result is found.',
         [('basic', ['A B', 'a-b', 'hello!'], ['a-b', 'a-b-2', 'hello']), ('empty', [], [])],
         [('collision', ['Topic', 'topic-2', 'TOPIC', 'topic'], ['topic', 'topic-2', 'topic-3', 'topic-4']),
          ('fallback', ['中文', '___', 'entry'], ['entry', 'entry-2', 'entry-3'])]),
        ('file-extension-report', 'Read a list of POSIX relative file paths. Count lowercase extensions '
         'of filenames using pathlib.PurePosixPath.suffix (with leading dot), with "" for no suffix.',
         [('basic', ['a/B.PDF', 'x.pdf', 'README'], {'.pdf': 2, '': 1}), ('empty', [], {})],
         [('dotfiles', ['a/.gitignore', 'x.tar.gz', 'X/.tar.gz'], {'': 1, '.gz': 2}),
          ('nested', ['notes.md/f', 'DATA.CSV', 'A.csv'], {'': 1, '.csv': 2})]),
    ],
}


def outline(title, labels, action):
    return {'lang': 'en', 'title': title, 'headings': [title], 'labels': labels,
            'forms': [{'action': action, 'method': 'post'}], 'viewport': True}


def record_app(name, title, noun, field, description, first, second):
    """Reusable UI contract; each workflow has distinct validation or domain behavior cases."""
    path = '/' + noun
    description += (
        f' Serve GET / as text/html with lang="en", viewport width=device-width, title and '
        f'single h1 "{title}", and one form with method post, action {path} and one visible label '
        f'"{field}". The browser form or its submit handler must talk to the real API, show a '
        'human-readable result, and provide an accessible status on failure. Use Python 3.12 '
        'standard library. If storing records, put SQLite under SAITU_DB or /tmp, and initialize '
        'on first boot. No third-party packages. Supply README and run instructions.'
    )
    front = scenario('page-structure', step('GET', '/', outline(title, [field], path), html=True))
    return name, description, 'http', 'fullstack', [front, first[0]], first[1:] + second


def collections():
    """Three application trials and seven additional independently specified application contracts."""
    stock = record_app('lab-stock', 'Lab Stock', 'stock', 'Item amount',
        'Build a SQLite stock ledger. POST /stock receives {"item":string,"delta":integer}; add '
        'delta to the stock of a nonempty item and return {"quantity":integer}. On insufficient '
        'stock return HTTP 409 {"error":"insufficient"} with no write. Strictly reject missing '
        'keys, empty item, non-integer delta or booleans with HTTP 400 {"error":"invalid"}. GET /stock '
        'returns an object mapping item names to current amounts including zeros.',
        [scenario('restock', step('POST', '/stock', {'quantity': 7}, body={'item': 'wire', 'delta': 7}),
                  step('POST', '/stock', {'quantity': 5}, body={'item': 'wire', 'delta': -2}),
                  step('GET', '/stock', {'wire': 5})),
         scenario('no-overdraft', step('POST', '/stock', {'error': 'insufficient'}, status=409,
                                       body={'item': 'lens', 'delta': -1}), step('GET', '/stock', {}))],
        [scenario('type-check', step('POST', '/stock', {'error': 'invalid'}, status=400,
                                    body={'item': 'lens', 'delta': True}), step('GET', '/stock', {}))])
    report = record_app('grade-report', 'Grade Report', 'report', 'Scores',
        'Build an interactive data report. POST /report receives {"scores":[integers from 0 to 100]}. '
        'Return {"count":integer,"passing":integer,"min":integer or null,"max":integer or null}. '
        'A passing score is >=60. Reject invalid or missing scores including bool with HTTP 400 '
        '{"error":"invalid"}. Do not store scores.',
        [scenario('mixed-report', step('POST', '/report', {'count': 4, 'passing': 3, 'min': 10, 'max': 100},
                                      body={'scores': [10, 60, 85, 100]})),
         scenario('zero-and-empty', step('POST', '/report', {'count': 0, 'passing': 0, 'min': None, 'max': None},
                                        body={'scores': []}),
                  step('POST', '/report', {'count': 3, 'passing': 1, 'min': 0, 'max': 60},
                       body={'scores': [0, 59, 60]}))],
        [scenario('invalid-type-and-range', step('POST', '/report', {'error': 'invalid'}, status=400, body={'scores': [True]}),
                  step('POST', '/report', {'error': 'invalid'}, status=400, body={'scores': [101]}))])
    rooms = record_app('room-bookings', 'Room Bookings', 'bookings', 'Booking',
        'Build a room reservation app with SQLite. POST /bookings with {"room":nonempty string,'
        '"start":integer,"end":integer} adds a half-open time slot [start,end) with start>=0 and '
        'end>start. Return 201 and the same object. A conflicting slot in the same room returns '
        '409 {"error":"overlap"}. Invalid or missing fields return 400 {"error":"invalid"}. '
        'GET /bookings returns reservations sorted by room then start.',
        [scenario('successful-booking', step('POST', '/bookings', {'room': 'A', 'start': 9, 'end': 10},
                                             status=201, body={'room': 'A', 'start': 9, 'end': 10}),
                  step('GET', '/bookings', [{'room': 'A', 'start': 9, 'end': 10}])),
         scenario('overlap-and-adjacent', step('POST', '/bookings', {'room': 'B', 'start': 1, 'end': 3},
                                               status=201, body={'room': 'B', 'start': 1, 'end': 3}),
                  step('POST', '/bookings', {'error': 'overlap'}, status=409, body={'room': 'B', 'start': 2, 'end': 4}),
                  step('POST', '/bookings', {'room': 'B', 'start': 3, 'end': 4},
                       status=201, body={'room': 'B', 'start': 3, 'end': 4}))],
        [scenario('invalid-interval', step('POST', '/bookings', {'error': 'invalid'}, status=400,
                                          body={'room': 'B', 'start': 3, 'end': 3}), step('GET', '/bookings', []))])
    return [stock, report, rooms, *other_apps()]


def other_apps():
    """Distinct observable requirements and boundary cases for the application tier."""
    configs = [
        ('volunteer-shifts', 'Volunteer Shifts', 'signup', 'Availability',
         'POST /signup with {"minutes":[integer,...],"minimum":integer} returns the number of '
         'entries >= minimum as {"eligible":integer}. Inputs are nonnegative integers.',
         {'minutes': [20, 30, 40], 'minimum': 30}, {'eligible': 2},
         {'minutes': [0, 1, 1], 'minimum': 1}, {'eligible': 2},
         {'minutes': [], 'minimum': 0}, {'eligible': 0}),
        ('feedback-trends', 'Feedback Trends', 'count', 'Feedback tags',
         'POST /count with {"tags":[strings]} returns counts by tag after trimming and lowering each. '
         'Discard empty tags and return a map of tag to count.',
         {'tags': [' New', 'new ', 'fixed']}, {'new': 2, 'fixed': 1},
         {'tags': ['林', '林', '', '  ']}, {'林': 2},
         {'tags': []}, {}),
        ('air-quality', 'Air Quality', 'readings', 'Readings',
         'POST /readings with {"samples":[nonnegative integers]} returns {"safe":int,"alert":int}, '
         'a safe reading <=35 and an alert above 35. Retain duplicate measurements.',
         {'samples': [21, 35, 36]}, {'safe': 2, 'alert': 1},
         {'samples': [35, 36, 36]}, {'safe': 1, 'alert': 2},
         {'samples': []}, {'safe': 0, 'alert': 0}),
        ('campus-roster', 'Campus Roster', 'roster', 'Roster entries',
         'POST /roster with {"names":[strings]} returns sorted, unique, nonblank names after trimming '
         'whitespace. Case and Unicode spelling are significant.',
         {'names': [' Zoe ', 'Ada', 'Zoe']}, ['Ada', 'Zoe'],
         {'names': ['张', 'a', 'A', '']}, ['A', 'a', '张'],
         {'names': []}, []),
        ('travel-estimator', 'Travel Estimator', 'estimate', 'Route legs',
         'POST /estimate with {"legs":[integer minutes],"buffer":integer minutes} returns '
         '{"total":integer}, adding buffer between adjacent legs only. Integers are nonnegative.',
         {'legs': [5, 10, 8], 'buffer': 3}, {'total': 29},
         {'legs': [11], 'buffer': 100}, {'total': 11},
         {'legs': [], 'buffer': 100}, {'total': 0}),
        ('pantry-scaler', 'Pantry Scaler', 'scale', 'Ingredient amounts',
         'POST /scale with {"grams":{ingredient:integer},"factor":integer} returns an object '
         'with values multiplied by factor; retain keys even when factor or grams are zero.',
         {'grams': {'rice': 50, 'salt': 3}, 'factor': 3}, {'rice': 150, 'salt': 9},
         {'grams': {'豆': 10}, 'factor': 0}, {'豆': 0},
         {'grams': {}, 'factor': 7}, {}),
        ('donation-batches', 'Donation Batches', 'batch', 'Donation counts',
         'POST /batch with {"counts":[nonnegative integers],"batch_size":positive integer} returns '
         '{"full":integer,"remainder":integer} after aggregating all counts and dividing by batch_size.',
         {'counts': [3, 7, 8], 'batch_size': 5}, {'full': 3, 'remainder': 3},
         {'counts': [0, 4, 4], 'batch_size': 2}, {'full': 4, 'remainder': 0},
         {'counts': [], 'batch_size': 3}, {'full': 0, 'remainder': 0}),
    ]
    for name, title, path, label, req, a, ax, b, bx, c, cx in configs:
        yield record_app(name, title, path, label, req,
                         [scenario('main-flow', step('POST', '/'+path, ax, body=a)),
                          scenario('boundary', step('POST', '/'+path, bx, body=b))],
                         [scenario('empty', step('POST', '/'+path, cx, body=c))])


def contest_trials():
    text = (
        'Build a local evidence-claim classifier for student teams checking where a project submission '
        'needs stronger evidence. POST /classify takes {"message":string,"examples":[[text,label],...]}. '
        'Implement a small supervised nearest-example classifier: tokenize each string into distinct '
        'lowercase ASCII words [a-z]+; score each example by Jaccard overlap with the message. Return '
        '{"label":label} from highest score, retaining the earliest example on ties. If no positive '
        'overlap, return {"label":"unknown"}. Use the supplied training examples dynamically. No API key, '
        'external model, account, or personal data. Provide a local demo and describe the limitations.'
    )
    examples = [['tested on local demo', 'verified'], ['plan future benchmark', 'planned']]
    evidence = record_app('evidence-coach', 'Evidence Coach', 'classify', 'Claim',
        text, [scenario('classify-known', step('POST', '/classify', {'label': 'verified'},
                                               body={'message': 'LOCAL demo', 'examples': examples})),
               scenario('classify-unknown', step('POST', '/classify', {'label': 'unknown'},
                                                 body={'message': 'Unrelated words', 'examples': examples}))],
        [scenario('learn-from-new-labels', step('POST', '/classify', {'label': 'observable'},
                                               body={'message': 'logs recorded', 'examples': [
                                                   ['recorded logs', 'observable'], ['future charts', 'planned']]}))])
    yield evidence
    ideas = [
        ('accessible-agenda', 'Accessible Agenda', 'agenda', 'Agenda',
         'Summarize accessibility support requested at a student event. POST /agenda receives '
         '{"needs":[strings]} and returns sorted distinct lowercase trimmed needs, ignoring empty strings.',
         {'needs': [' Captions ', 'quiet room', 'CAPTIONS']}, ['captions', 'quiet room'],
         {'needs': ['  ', 'Ramp', 'RAMP']}, ['ramp'], {'needs': []}, []),
        ('repair-cafe', 'Repair Cafe', 'triage', 'Repair queue',
         'POST /triage takes {"items":[{"name":string,"urgent":boolean}]} and returns names with urgent '
         'items first and every priority preserving reception order. This is for everyday objects only.',
         {'items': [{'name': 'lamp', 'urgent': False}, {'name': 'chair', 'urgent': True}]}, ['chair', 'lamp'],
         {'items': [{'name': 'a', 'urgent': True}, {'name': 'b', 'urgent': True}]}, ['a', 'b'],
         {'items': []}, []),
        ('resource-share', 'Resource Share', 'match', 'Resource tags',
         'POST /match takes {"available":[strings],"requested":[strings]} and returns sorted unique '
         'requested tags present in available, case-sensitive and without trimming.',
         {'available': ['mic', 'camera'], 'requested': ['camera', 'lights', 'camera']}, ['camera'],
         {'available': ['A', 'a', 'b'], 'requested': ['a', 'A', 'A']}, ['A', 'a'],
         {'available': [], 'requested': ['camera']}, []),
    ]
    for name, title, path, label, req, a, ax, b, bx, c, cx in ideas:
        yield record_app(name, title, path, label, req,
                         [scenario('showcase', step('POST', '/'+path, ax, body=a)),
                          scenario('edge', step('POST', '/'+path, bx, body=b))],
                         [scenario('empty', step('POST', '/'+path, cx, body=c))])


def materialize(folder):
    folder.mkdir(parents=True, exist_ok=False)
    for subdirectory in ('contracts', 'requirements'):
        (folder/subdirectory).mkdir()
    index = {}
    levels = {level: [(name, req, 'json', 'algorithm', pub, hidden)
                      for name, req, pub, hidden in rows] for level, rows in CLI.items()}
    levels['L3'], levels['L4'] = collections(), list(contest_trials())
    for level, tasks in levels.items():
        for name, requirement, protocol, task_type, public, hidden in tasks:
            split = ('application-trial' if name in {'lab-stock', 'grade-report', 'room-bookings'} else
                     'competition-rehearsal' if name == 'evidence-coach' else 'reserved-validation')
            assert name not in index
            conf = contract({'image': PLACEHOLDER_IMAGE, 'strategy': 'workspace', 'protocol': protocol,
                             'argv': ['python', 'app.py'], 'task_type': task_type, 'attempts': 2,
                             'difficulty': 'simple' if level == 'L1' else 'complex',
                             'cases': triples(*public), 'holdout_cases': triples(*hidden)})
            (folder/'contracts'/f'{name}.json').write_text(
                json.dumps(conf, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
            requirement = 'Use Python 3.12 standard library and include README.md.\n\n' + requirement
            (folder/'requirements'/f'{name}.md').write_text(requirement+'\n', encoding='utf-8')
            index[name] = {'tier': level, 'split': split, 'protocol': protocol,
                           'public_cases': len(public), 'holdout_cases': len(hidden),
                           'remaining_review': ['browser interaction', 'accessibility'] if level == 'L3' else
                           ['browser interaction', 'real usefulness', 'contest rule fit', 'demonstration',
                            'originality and attribution'] if level == 'L4' else []}
    (folder/'index.json').write_text(json.dumps(index, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return index


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    args = p.parse_args()
    material = materialize(args.output)
    print(json.dumps({level: sum(row['tier'] == level for row in material.values())
                      for level in ('L1', 'L2', 'L3', 'L4')}, indent=2))

"""Select a repair starting point using only the recorded public observations."""


def _observations(record):
    report = record['acceptance']
    review = report.get('review', {})
    valid = review.get('passed', True)
    checks = report['checks'] if valid else []
    passed = {row['id'] for row in checks if row['passed']}
    failed = {row['id'] for row in checks if not row['passed']}
    issues = len(review.get('findings', [])) + sum(not c['passed'] for c in review.get('checks', []))
    return valid, passed, failed, issues


def select_base(history):
    """Replay in attempt order so resuming and uninterrupted repairs select the same files."""
    base = history[0].get('starter')
    decision = None
    for candidate in history:
        if base is None:
            base = candidate
            continue
        ready, protected, _, defects = _observations(base)
        valid, wins, failed, issues = _observations(candidate)
        # Additional successes do not compensate for losing a different working behavior.
        advance = (candidate['acceptance']['passed'] or
                   (valid and (not ready or wins > protected)) or
                   (not valid and not ready and issues < defects))
        decision = {
            'op': 'advance' if advance else 'rollback',
            'base_attempt': base['attempt'], 'candidate_attempt': candidate['attempt'],
            'resume_attempt': candidate['attempt'] if advance else base['attempt'],
            'gained': sorted(wins - protected), 'regressions': sorted(protected & failed),
            'unobserved': sorted(protected - wins - failed), 'static_passed': valid,
            'unchanged': base['manifest'] == candidate['manifest'],
        }
        if advance:
            base = candidate
    return base, decision


def rejected_changes(before, after, decision):
    """Point at the rejected patch without applying it or passing entire alternate files."""
    hints = []
    for path in sorted(set(before) | set(after)):
        old, new = before.get(path), after.get(path)
        if old == new:
            continue
        hint = {'file': path}
        if old is None or new is None:
            hint['change'] = 'added' if old is None else 'deleted'
        else:
            left, right = old.split('\n'), new.split('\n')
            index = next((i for i, (a,b) in enumerate(zip(left, right)) if a != b),
                         min(len(left), len(right)))
            hint['line'] = min(index + 1, len(left))
            if decision['gained'] and decision['static_passed']:
                hint['rejected_excerpt'] = '\n'.join(right[index:index + 5])[:320]
        hints.append(hint)
        if len(hints) == 4:
            break
    return hints

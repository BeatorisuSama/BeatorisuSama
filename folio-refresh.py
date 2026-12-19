"""Refresh GitHub profile data with verified first-party snapshots and no credentials."""
import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, build_opener
from uuid import uuid4

SNAPSHOT_URL = 'https://beatorisusama.github.io/BeatorisuSama/data/profile.json'
STATS = ('publicContributions', 'moduleCommits', 'moduleStars', 'moduleForks')


def fetch_snapshot(sync):
    request = Request(SNAPSHOT_URL, headers={
        'Accept': 'application/json',
        'Cache-Control': 'no-cache',
        'User-Agent': 'Beatorisu-public-profile-commit-gate/1.0',
    })
    with build_opener(sync['NoRedirect']).open(request, timeout=12) as response:
        if response.headers.get_content_type() != 'application/json':
            raise ValueError('Unexpected deployed snapshot content type')
        body = response.read(sync['MAX_BYTES'] + 1)
    if len(body) > sync['MAX_BYTES']:
        raise ValueError('Deployed snapshot too large')
    return json.loads(body)


def parse_time(value, sync, now):
    if not isinstance(value, str) or not sync['UTC_TIME'].fullmatch(value):
        raise ValueError('Invalid snapshot timestamp')
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp > now + timedelta(minutes=5):
        raise ValueError('Snapshot timestamp is in the future')
    return stamp


def validate_snapshot(snapshot, sync, now):
    if not isinstance(snapshot, dict):
        raise ValueError('Expected deployed snapshot object')
    published = parse_time(snapshot['updatedAt'], sync, now)
    stats_at = parse_time(snapshot.get('statsUpdatedAt', snapshot['updatedAt']), sync, now)
    if stats_at > published:
        raise ValueError('Statistics newer than the deployed snapshot')
    stats, days, latest = snapshot['stats'], snapshot['days'], snapshot['latest']
    if not isinstance(stats, dict) or not isinstance(days, list) or len(days) != 365:
        raise ValueError('Incomplete deployed snapshot')
    for k in STATS:
        sync['num'](stats[k])
    first = date.fromisoformat(days[0]['date'])
    total = 0
    for i, row in enumerate(days):
        if row['date'] != (first + timedelta(days=i)).isoformat():
            raise ValueError('Invalid deployed calendar date')
        level, count = sync['num'](row['level']), sync['num'](row['count'])
        if level > 4 or ((level == 0) != (count == 0)):
            raise ValueError('Invalid deployed calendar level')
        total += count
    if total != stats['publicContributions']:
        raise ValueError('Mismatched deployed contribution total')
    if (not isinstance(latest, dict) or latest.get('repo') not in (sync['PROFILE'], sync['MODULE'])
            or not isinstance(latest.get('sha'), str) or not sync['SHA'].fullmatch(latest['sha'])
            or not isinstance(latest.get('title'), str) or not 1 <= len(latest['title']) <= 86):
        raise ValueError('Invalid deployed latest commit')
    last = parse_time(latest['when'], sync, now)
    if last > published + timedelta(seconds=1):
        raise ValueError('Deployed commit newer than the snapshot')
    return last, published


def atomic_write(output, body):
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=output.parent, delete=False) as file:
            tmp = Path(file.name)
            file.write(body)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, output)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def go(output, sync, *, get=None, get_snapshot=None, now=None):
    """Return changed only for a strictly newer valid commit and committed staged snapshot."""
    get = get or sync['fetch']
    get_snapshot = get_snapshot or fetch_snapshot
    now = now or datetime.now(timezone.utc)
    try:
        snapshot = get_snapshot(sync)
        before, published = validate_snapshot(snapshot, sync, now)
        profile, module, api = sync['PROFILE'], sync['MODULE'], sync['API']
        a, _ = get(api + profile + '/commits?sha=main&path=README.md&per_page=1')
        b, _ = get(api + module + '/commits?sha=main&per_page=1')
        candidates = [sync['commit'](a, profile, now), sync['commit'](b, module, now)]
        stamp, latest = max(
            ((parse_time(c['when'], sync, now), c) for c in candidates),
            key=lambda entry: (entry[0], entry[1]['repo'], entry[1]['sha']),
        )
        existing = snapshot['latest']
        # A tie or stale response must not change an already published result.
        next_updated = now.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        next_time = parse_time(next_updated, sync, now)
        if stamp <= before or latest['sha'] == existing['sha'] or next_time <= published or stamp > next_time:
            print('No strictly newer public commit; deployed data preserved.')
            return False
        result = {**snapshot, 'latest': latest, 'updatedAt': next_updated,
                  'statsUpdatedAt': snapshot.get('statsUpdatedAt', snapshot['updatedAt'])}
        atomic_write(output, json.dumps(result, ensure_ascii=False, separators=(',', ':'))+'\n')
        print('New public commit verified; staged only the latest card data.')
        return True
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        print('Commit refresh skipped ('+type(exc).__name__+'); deployed data preserved.', file=sys.stderr)
        return False



def fetch_current(sync):
    """Read the public Pages origin directly, not GitHub's image proxy."""
    url = SNAPSHOT_URL + '?folioCheck=' + uuid4().hex
    request = Request(url, headers={
        'Accept': 'application/json',
        'Cache-Control': 'no-cache, no-store',
        'Pragma': 'no-cache',
        'User-Agent': 'Beatorisu-public-profile-full-sync/1.0',
    })
    try:
        with build_opener(sync['NoRedirect']).open(request, timeout=12) as response:
            if response.headers.get_content_type() != 'application/json':
                raise ValueError('Unexpected deployed snapshot content type')
            body = response.read(sync['MAX_BYTES'] + 1)
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise
    if len(body) > sync['MAX_BYTES']:
        raise ValueError('Deployed snapshot too large')
    return body.decode('utf-8')


def signed_base(snapshot):
    """Canonical identifier for comparing two independent public snapshot reads."""
    if snapshot is None:
        return 'missing'
    body = json.dumps(snapshot, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


def checked_current(sync, get_current, now):
    raw = get_current(sync)
    if raw is None:
        return None, None
    value = json.loads(raw)
    validate_snapshot(value, sync, now)
    return raw, value


def business(value):
    # Timestamp-only changes must not generate a deployment.
    return tuple(value[k] for k in ('days', 'stats', 'latest'))


def summary(message):
    if path := os.environ.get('GITHUB_STEP_SUMMARY'):
        try:
            with open(path, 'a', encoding='utf-8') as out:
                out.write('- '+message+'\n')
        except OSError:
            pass


def go_all(output, sync, *, allow_static=False, get=None, get_current=None, now=None):
    """Return deployment gate status and prior snapshot digest; never write on failure."""
    get_current = get_current or fetch_current
    now = now or datetime.now(timezone.utc)
    try:
        previous_raw, previous = checked_current(sync, get_current, now)
        if previous is None and not allow_static:
            raise ValueError('No verified public snapshot for scheduled refresh')
        current = sync['collect'](get=(get or sync['fetch']), now=now)
        next_commit, next_publish = validate_snapshot(current, sync, now)
        if next_commit > now:
            raise ValueError('Upstream commit is in the future')
        if previous is not None:
            old_commit, old_publish = validate_snapshot(previous, sync, now)
            if (current['days'][-1]['date'] < previous['days'][-1]['date']
                    or next_commit < old_commit
                    or (next_commit == old_commit and current['latest']['sha'] != previous['latest']['sha'])):
                raise ValueError('Upstream snapshot would roll back deployed data')
            if business(previous) == business(current):
                if not allow_static:
                    print('All public profile fields unchanged; no publication needed.')
                    summary('No changes: calendar, statistics, and latest public activity were verified.')
                    return False, ''
                # A code/art push or explicit manual redeploy may still publish static changes.
                atomic_write(output, previous_raw)
                print('Static rebuild uses the exact previously deployed data.')
                summary('Static rebuild only: the exact previously published data was kept.')
                return True, signed_base(previous)
            if next_publish <= old_publish:
                raise ValueError('New snapshot clock did not advance')
            if (previous['days'], previous['stats']) == (current['days'], current['stats']):
                current['statsUpdatedAt'] = previous.get('statsUpdatedAt', previous['updatedAt'])
        atomic_write(output, json.dumps(current, ensure_ascii=False, separators=(',', ':'))+'\n')
        print('Verified a changed full public profile snapshot.')
        summary('Changed public data is staged; publication is pending a final baseline check.')
        return True, signed_base(previous)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        print('Full profile refresh skipped ('+type(exc).__name__+'); deployed data preserved.', file=sys.stderr)
        summary('Refresh skipped: a source or baseline could not be verified. The published data was kept.')
        return False, ''


def verify_base(expected, sync, *, get_current=None, now=None):
    """Recheck the same deployed baseline before upload; fail closed on drift or error."""
    get_current = get_current or fetch_current
    now = now or datetime.now(timezone.utc)
    try:
        if expected != 'missing' and not (len(expected) == 64 and all(c in '0123456789abcdef' for c in expected)):
            raise ValueError('No valid preparation baseline')
        _, current = checked_current(sync, get_current, now)
        if signed_base(current) != expected:
            print('Published profile data changed after preparation; deployment skipped.', file=sys.stderr)
            summary('Publication skipped because the deployed snapshot changed during preparation.')
            return False
        print('Verified deployed snapshot is still the preparation baseline.')
        return True
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        print('Could not revalidate the published snapshot ('+type(exc).__name__+').', file=sys.stderr)
        summary('Publication skipped because the current deployed snapshot could not be rechecked.')
        return False


def report(changed, base=''):
    values = ['changed=' + str(changed).lower()]
    if changed and base:
        values.append('base=' + base)
    if path := os.environ.get('GITHUB_OUTPUT'):
        with open(path, 'a', encoding='utf-8') as out:
            out.write('\n'.join(values)+'\n')
    print(values[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sync', type=Path, default=Path(__file__).with_name('folio-sync.py'))
    parser.add_argument('--output', type=Path, default=Path('site/data/profile.json'))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--all', action='store_true', help='Check all public profile data')
    mode.add_argument('--verify-base', help='Confirm prior deployed snapshot just before upload')
    parser.add_argument('--allow-static', action='store_true',
                        help='Allow static-only rebuild using existing data when sources are healthy but unchanged')
    args = parser.parse_args()
    if args.allow_static and not args.all:
        parser.error('--allow-static requires --all')
    sync = runpy.run_path(str(args.sync))
    if args.verify_base is not None:
        report(verify_base(args.verify_base, sync))
    elif args.all:
        report(*go_all(args.output, sync, allow_static=args.allow_static))
    else:
        report(go(args.output, sync))


if __name__ == '__main__':
    main()

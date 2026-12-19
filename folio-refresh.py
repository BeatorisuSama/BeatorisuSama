"""Refresh just the latest public commit card using two anonymous GitHub reads."""
import argparse
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
from urllib.request import Request, build_opener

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sync', type=Path, default=Path(__file__).with_name('folio-sync.py'))
    parser.add_argument('--output', type=Path, default=Path('site/data/profile.json'))
    args = parser.parse_args()
    sync = runpy.run_path(str(args.sync))
    changed = go(args.output, sync)
    value = 'changed=' + str(changed).lower()
    if path := os.environ.get('GITHUB_OUTPUT'):
        with open(path, 'a', encoding='utf-8') as out:
            out.write(value+'\n')
    print(value)


if __name__ == '__main__':
    main()

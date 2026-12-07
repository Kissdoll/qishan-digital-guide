"""Remove one explicitly named scenic spot from active content and records.

Default is a dry run. Existing files are backed up before atomic replacement.
"""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path
import uuid

ROOT = Path(__file__).resolve().parents[1]


def plan(root, name):
    changes, counts = {}, {}
    registry = root / 'data/scenic_sites.json'
    state = json.loads(registry.read_text(encoding='utf-8-sig'))
    removed = 0
    for site in state['sites']:
        before = site.get('spots', [])
        after = [row for row in before if row.get('name') != name]
        if len(after) != len(before):
            removed += len(before)-len(after)
            site['spots'] = after
            site['version'] = site.get('version', 0)+1
    if removed:
        state['epoch'] = state.get('epoch', 0)+1
        changes[registry] = state
        counts['scenic_spots'] = removed
    folders = [root/'data'] + list((root/'data/scenics').glob('*'))
    for folder in folders:
        for filename in ('chat_logs.json','feedback.json','visitor_reviews.json','spot_visits.json'):
            file = folder / filename
            if not file.is_file():
                continue
            rows = json.loads(file.read_text(encoding='utf-8-sig'))
            if not isinstance(rows, list):
                raise ValueError('Unexpected record format: '+str(file))
            after = [row for row in rows if name not in json.dumps(row, ensure_ascii=False)]
            if len(rows) != len(after):
                changes[file] = after
                counts[str(file.relative_to(root))] = len(rows)-len(after)
        file = folder / 'tour_routes.json'
        if file.is_file():
            routes = json.loads(file.read_text(encoding='utf-8-sig'))
            changed = False
            for route in routes['routes']:
                stops = route['stops']
                route['stops'] = [stop for stop in stops if stop.get('spot') != name]
                if len(stops) != len(route['stops']):
                    route['version'] = route.get('version', 0)+1
                    changed = True
            if changed:
                changes[file] = routes
    return changes, counts


def apply(root, changes):
    backup = root/'data/backups'/('retired-spot-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
    originals = {file:file.read_bytes() for file in changes}
    for file, content in originals.items():
        destination = backup/file.relative_to(root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
    for file, payload in changes.items():
        if file.read_bytes() != originals[file]:
            raise RuntimeError('Source changed during migration: '+str(file))
        temporary = file.with_name(file.name+'.'+uuid.uuid4().hex+'.tmp')
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        os.replace(temporary, file)
    return backup


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--name', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    changes, counts = plan(ROOT, args.name)
    result = dict(changed=counts, applied=False)
    if args.apply and changes:
        result.update(applied=True, backup=str(apply(ROOT, changes)))
    print(json.dumps(result, ensure_ascii=True))

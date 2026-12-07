"""Public synthetic visitor fixtures; never exports accounts or private logs."""
import hashlib
from collections import defaultdict
from datetime import date

from src.utils import data_store as store, scenic_sites as sites
from src.utils.miniprogram_api import public_review


def synthetic(row):
    return row.get('is_demo') is True or bool(row.get('demo_batch')) or row.get('source') == 'synthetic'


def demo_visits(site=None):
    site = site or sites.editable_site()
    names = [row['name'] for row in site['spots']]
    groups = defaultdict(lambda: defaultdict(lambda: [0] * 13))
    count = 0
    for row in store._load_json('spot_visits.json'):
        if not synthetic(row) or row.get('spot') not in names:
            continue
        stamp, hour, visits = row.get('date'), row.get('hour'), row.get('visits')
        try:
            date.fromisoformat(stamp)
        except (ValueError, TypeError):
            continue
        if type(hour) is not int or not 7 <= hour <= 19 or type(visits) is not int or visits < 0:
            continue
        groups[stamp][row['spot']][hour-7] += visits
        count += 1
    # Dense arrays preserve every source value without repeating names 11,700 times.
    days = sorted(groups)
    return dict(synthetic=True, site_id=site['id'], source_records=count, spots=names, hours=list(range(7, 20)),
                dates=days, values=[[groups[stamp][name] for name in names] for stamp in days])


def visitor_demo_data():
    site = sites.editable_site()
    reviews = []
    for name in [''] + [row['name'] for row in site['spots']]:
        for row in store.get_public_feedback(name):
            if not synthetic(row):
                continue
            public = public_review(row)
            public['id'] = 'seed-' + hashlib.sha256(str(row['id']).encode()).hexdigest()[:20]
            # Interactions are public totals; personal vote identities are not exported.
            public['my_vote'] = ''
            public['replies'] = []
            public['is_demo'] = True
            reviews.append(public)
    reviews.sort(key=lambda row: (row['timestamp'], row['id']), reverse=True)
    return dict(synthetic=True, site_id=site['id'], reviews=reviews, visits=demo_visits(site))

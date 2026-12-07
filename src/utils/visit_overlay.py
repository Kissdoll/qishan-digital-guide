"""Layout and paging for the session's route preference cards."""


def page_layout(preferences, selected='', page=None):
    preferences = list(preferences)
    count = len(preferences)
    capacity = 4 if count < 5 else 6 if count <= 6 else 9
    pages = max(1, (count + 8) // 9)
    if isinstance(page, dict):
        page = page.get('page', 0)
    if page is None:
        index = next((i for i, pref in enumerate(preferences) if pref['route_id'] == selected), 0)
        page = index // 9
    try:
        page = max(0, min(int(page), pages - 1))
    except (TypeError, ValueError):
        page = 0
    cards = preferences[page * 9:page * 9 + capacity]
    return dict(page=page, pages=pages, capacity=capacity, columns=2 if capacity == 4 else 3,
                cards=cards + [None] * (9 - len(cards)))

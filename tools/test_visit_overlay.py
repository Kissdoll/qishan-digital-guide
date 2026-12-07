import unittest

from src.utils.visit_overlay import page_layout


class VisitOverlayTest(unittest.TestCase):
    def preferences(self, count):
        return [dict(route_id=str(i)) for i in range(count)]

    def test_route_count_boundaries_and_empty_slots(self):
        for count, capacity, columns in ((0, 4, 2), (1, 4, 2), (4, 4, 2), (5, 6, 3),
                                         (6, 6, 3), (7, 9, 3), (9, 9, 3), (10, 9, 3)):
            with self.subTest(count=count):
                layout = page_layout(self.preferences(count))
                self.assertEqual((layout['capacity'], layout['columns']), (capacity, columns))
                self.assertEqual(sum(card is not None for card in layout['cards']), min(count, 9))
                self.assertEqual(layout['pages'] > 1, count > 9)

    def test_all_routes_reachable_and_selection_opens_correct_batch(self):
        prefs = self.preferences(23)
        cards = [card for page in range(3) for card in page_layout(prefs, page=page)['cards'] if card]
        self.assertEqual(cards, prefs)
        self.assertEqual(page_layout(prefs, selected='20')['page'], 2)
        self.assertEqual(page_layout(prefs, selected='20', page=0)['page'], 0)

    def test_deleted_routes_and_old_pages_do_not_leak_previous_cards(self):
        layout = page_layout(self.preferences(3), selected='20', page=2)
        self.assertEqual(layout['page'], 0)
        self.assertEqual([card['route_id'] for card in layout['cards'] if card], ['0', '1', '2'])


if __name__ == '__main__':
    unittest.main()

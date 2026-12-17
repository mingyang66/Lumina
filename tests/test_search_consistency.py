import unittest

from lumina.database import Database


class SearchCountConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        self.db.init_schema()
        self.assertTrue(self.db._fts, '测试环境应支持 FTS5 trigram')
        self.ids = {
            '100% ready': self.db.add_text('100% ready', category='text'),
            '100 points': self.db.add_text('100 points', category='text'),
            'a_b': self.db.add_text('a_b', category='text'),
            'axb': self.db.add_text('axb', category='text'),
            'http://example.com': self.db.add_text(
                'http://example.com', category='link'),
            '50% off': self.db.add_text('50% off', category='text'),
        }

    def tearDown(self):
        self.db.close()

    def test_search_and_count_use_literal_wildcards_and_match(self):
        expectations = {
            '100%': {'100% ready'},
            'a_b': {'a_b'},
            '50%': {'50% off'},
            'http': {'http://example.com'},
            '100': {'100% ready', '100 points'},
            'a_': {'a_b'},
            '%': {'100% ready', '50% off'},
            'not-found': set(),
        }
        for query, expected_texts in expectations.items():
            with self.subTest(query=query):
                rows = self.db.search(query, 100)
                self.assertEqual(
                    {row['id'] for row in rows},
                    {self.ids[text] for text in expected_texts})
                self.assertEqual(self.db.count(query), len(expected_texts))

    def test_pinned_and_category_filters_agree_between_search_and_count(self):
        self.db.set_pinned(self.ids['100% ready'])
        self.assertEqual(self.db.count('100%', pinned=True), 1)
        self.assertEqual(
            len(self.db.search('100%', 100, pinned=True)), 1)
        self.assertEqual(self.db.count('100', category='link'), 0)
        self.assertEqual(
            self.db.search('100', 100, category='link'), [])


if __name__ == '__main__':
    unittest.main()

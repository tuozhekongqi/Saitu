import unittest

from contest.notice_facts import extract_facts


class NoticeDateTests(unittest.TestCase):
    def test_day_first_submission_keeps_source(self):
        text = 'Submission deadline: 15 March 2027'
        self.assertEqual(extract_facts([{'number': 8, 'text': text}]), [
            {'kind': 'submission', 'value': '2027-03-15', 'line': 8, 'quote': text, 'conditional': False}
        ])

    def test_registration_requires_a_real_date(self):
        for year, expected in [(2028, ['2028-02-29']), (2027, [])]:
            with self.subTest(year=year):
                text = f'Registration deadline: 29 February {year}'
                facts = extract_facts([{'number': 1, 'text': text}])
                self.assertEqual([(f['kind'], f['value']) for f in facts],
                                 [('registration', value) for value in expected])

    def test_existing_date_formats(self):
        for text in ('Submission deadline: March 15, 2027', '交件截止：2027年3月15日'):
            with self.subTest(text=text):
                facts = extract_facts([{'number': 1, 'text': text}])
                self.assertEqual([(f['kind'], f['value']) for f in facts], [('submission', '2027-03-15')])

    def test_no_deadline_from_publication_or_incomplete_date(self):
        for text in ('Registration notice published on 15 March 2027', 'Registration deadline: 15 March'):
            with self.subTest(text=text):
                self.assertEqual(extract_facts([{'number': 1, 'text': text}]), [])

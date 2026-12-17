import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from lumina.database import Database
from lumina.ledger_tools import MAX_AMOUNT_CENTS, RECORD_FIELDS, build_entry, summarize


def record(kind='expense', amount='100', category='餐饮', account='现金',
           day='2026-11-01', **kwargs):
    return build_entry(kind, amount, category, account, day, **kwargs)


class LedgerDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        self.db.init_schema()

    def tearDown(self):
        self.db.close()

    def add(self, **kwargs):
        return self.db.add_ledger_entry(**record(**kwargs))

    def test_crud_defaults_and_rows(self):
        self.assertEqual(self.db.list_ledger_accounts(), ['现金', '银行卡'])
        original = self.add()
        row = self.db.get_ledger_entry(original)
        self.assertIsInstance(row, sqlite3.Row)
        self.assertEqual(set(row.keys()), {'id', 'created_at', *RECORD_FIELDS})
        self.assertEqual(row['amount_cents'], 10000)
        self.assertTrue(row['created_at'])
        self.assertTrue(self.db.update_ledger_entry(original, note='更新', amount_cents=99))
        updated = self.db.get_ledger_entry(original)
        self.assertEqual(updated['note'], '更新')
        self.assertEqual(updated['amount_cents'], 99)
        self.assertEqual(updated['created_at'], row['created_at'])
        self.assertTrue(self.db.delete_ledger_entry(original))
        self.assertFalse(self.db.delete_ledger_entry(original))
        self.assertIsNone(self.db.get_ledger_entry(original))
        with self.assertRaisesRegex(ValueError, '不存在'):
            self.db.update_ledger_entry(original, note='无效')

    def test_refunds_are_independent_and_do_not_protect_expense(self):
        refund = self.add(kind='refund', amount='200', category='独立退款',
                          account='退款账户', day='2025-01-01')
        original = self.add(amount='1', day='2026-11-02')
        self.add(kind='refund', amount='300', category='其他退款')
        self.assertTrue(self.db.update_ledger_entry(refund, amount_cents=40000,
                                                    category='自选分类', account='自选账户',
                                                    entry_date='2024-02-29'))
        row = self.db.get_ledger_entry(refund)
        self.assertEqual((row['kind'], row['amount_cents'], row['category'],
                          row['account'], row['entry_date']),
                         ('refund', 40000, '自选分类', '自选账户', '2024-02-29'))
        self.db.update_ledger_entry(original, kind='income', category='工资', amount_cents=1,
                                    entry_date='2026-12-01')
        self.assertTrue(self.db.delete_ledger_entry(original))
        self.assertIsNotNone(self.db.get_ledger_entry(refund))
        self.assertTrue(self.db.delete_ledger_entry(refund))

    def test_transfer_single_account_and_type_changes(self):
        transfer = self.add(kind='transfer', category='内部调拨', account='备用钱包')
        self.assertEqual(self.db.get_ledger_entry(transfer)['account'], '备用钱包')
        for kind in ('refund', 'expense', 'income', 'transfer'):
            self.db.update_ledger_entry(transfer, kind=kind)
            self.assertEqual(self.db.get_ledger_entry(transfer)['kind'], kind)

    def test_sql_filter_inclusive_order_and_literal_search(self):
        start = self.add(day='2026-11-01', note="100%_ ' OR 1=1 --")
        end = self.add(day='2026-11-30', category='购物', account='电子钱包')
        same_day = self.add(day='2026-11-30', kind='income', category='工资')
        self.add(day='2026-10-31')
        self.add(day='2026-12-01')
        self.add(kind='transfer', account='储蓄账户')
        statements = []
        self.db.conn.set_trace_callback(statements.append)
        rows = self.db.list_ledger_entries('2026-11-01', '2026-11-30',
                                           kind='expense', category='购物', query='电子钱包')
        self.db.conn.set_trace_callback(None)
        self.assertEqual([row['id'] for row in rows], [end])
        sql = ' '.join(statements)
        for expected in ('entry_date>=', 'entry_date<=', 'kind=', 'category=', 'instr('):
            self.assertIn(expected, sql)
        self.assertNotIn('to_account', sql)
        rows = self.db.list_ledger_entries('2026-11-01', '2026-11-30')
        self.assertEqual([row['id'] for row in rows[:2]], [same_day, end])
        self.assertIn(start, [row['id'] for row in rows])
        for query in ('%', '_', "' OR 1=1 --"):
            self.assertEqual([row['id'] for row in self.db.list_ledger_entries(
                '2026-11-01', '2026-11-30', query=query)], [start])
        self.assertEqual(len(self.db.list_ledger_entries(
            '2026-11-01', '2026-11-30', query='储蓄账户')), 1)
        self.assertEqual(self.db.list_ledger_entries('2026-11-01', '2026-11-30',
                                                    kind="expense' OR 1=1 --"), [])
        self.assertEqual(self.db.list_ledger_entries('2026-11-01', '2026-11-30',
                                                    category="购物' OR 1=1 --"), [])
        for start_date, end_date in [('2026-11-02', '2026-11-01'),
                                      ("2026-11-01' OR 1=1", '2026-11-30'),
                                      ('2026-02-30', '2026-11-30')]:
            with self.assertRaises(ValueError):
                self.db.list_ledger_entries(start_date, end_date)

    def test_custom_accounts_categories_and_independence(self):
        bank = self.db.add_vault_bank('不应成为记账账户')
        clip = self.db.add_text('不应成为记账分类', category='剪贴分类')
        self.add(account='电子钱包', category='宠物')
        self.add(kind='transfer', category='转账', account='备用钱包')
        self.add(kind='income', category='稿费')
        self.add(kind='refund', category='退款自定义', account='退款账户')
        accounts = self.db.list_ledger_accounts()
        self.assertEqual(accounts[:2], ['现金', '银行卡'])
        self.assertIn('备用钱包', accounts)
        self.assertIn('电子钱包', accounts)
        self.assertIn('退款账户', accounts)
        self.assertNotIn('不应成为记账账户', accounts)
        self.assertEqual(len(accounts), len(set(accounts)))
        self.assertIn('宠物', self.db.list_ledger_categories('expense'))
        self.assertNotIn('稿费', self.db.list_ledger_categories('expense'))
        self.assertIn('稿费', self.db.list_ledger_categories())
        self.assertIn('退款自定义', self.db.list_ledger_categories('refund'))
        self.assertNotIn('剪贴分类', self.db.list_ledger_categories())
        with self.assertRaises(ValueError):
            self.db.list_ledger_categories('bad')
        self.db.cleanup(0, 0)
        self.db.delete(clip)
        self.db.delete_vault_bank(bank)
        self.assertEqual(len(self.db.list_ledger_entries('2026-01-01', '2026-12-31')), 4)

    def test_database_boundary_validation_and_injection(self):
        original = self.add()
        for fields in [{'amount_cents': 0}, {'amount_cents': -1}, {'amount_cents': True},
                       {'amount_cents': 1.0}, {'amount_cents': '100'},
                       {'amount_cents': MAX_AMOUNT_CENTS + 1}, {'category': ''},
                       {'entry_date': '2026-02-30'}, {'account': ''},
                       {'note=? WHERE 1=1 --': '坏字段'}, {'id': 55}, {'created_at': 'bad'},
                       {'to_account': ''}, {'to_account': '银行卡'},
                       {'refund_of': None}, {'refund_of': 1}]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.db.update_ledger_entry(original, **fields)
            self.assertFalse(self.db.conn.in_transaction)
            bad = record()
            bad.update(fields)
            with self.subTest(add_fields=fields), self.assertRaises(ValueError):
                self.db.add_ledger_entry(**bad)
        self.assertIsNone(self.db.get_ledger_entry('1 OR 1=1'))
        self.assertFalse(self.db.delete_ledger_entry('1 OR 1=1'))
        self.assertEqual(self.db.get_ledger_entry(original)['amount_cents'], 10000)
        malicious = self.add(category="x'); DROP TABLE clipboard; --", note="';DELETE FROM ledger_entry;--")
        self.assertIsNotNone(self.db.get_ledger_entry(malicious))
        self.assertEqual(self.db.count(), 0)

    def test_schema_amount_checks_for_all_kinds(self):
        for kind in ('expense', 'income', 'transfer', 'refund'):
            for amount in (0, -1, 1.5, MAX_AMOUNT_CENTS + 1):
                with self.subTest(kind=kind, amount=amount), self.assertRaises(sqlite3.IntegrityError):
                    with self.db.conn:
                        self.db.conn.execute(
                            'INSERT INTO ledger_entry(kind,amount_cents,category,account,entry_date) '
                            "VALUES (?,?,'餐饮','现金','2026-11-01')", (kind, amount))
            with self.db.conn:
                self.db.conn.execute(
                    'INSERT INTO ledger_entry(kind,amount_cents,category,account,entry_date) '
                    "VALUES (?,1,'独立分类','现金','2026-11-01')", (kind,))

    def test_memory_database_does_not_touch_disk(self):
        with patch('lumina.database.os.makedirs', side_effect=AssertionError('不能创建目录')):
            db = Database(':memory:')
            try:
                db.init_schema()
                db.add_ledger_entry(**record())
            finally:
                db.close()

    def test_cross_year_independent_refund_sql_and_statistics(self):
        self.add(day='2025-12-31')
        self.add(kind='refund', amount='20', category='独立退款', day='2026-01-01')
        self.add(kind='transfer', amount='10000', day='2026-01-01')
        self.add(kind='income', amount='30', day='2026-02-01')
        rows = self.db.list_ledger_entries('2026-01-01', '2026-12-31')
        summary = summarize(rows, 'year', 2026, 1, '2026-11-11')
        self.assertEqual((summary['income_cents'], summary['expense_cents'],
                          summary['balance_cents']), (3000, -2000, 5000))
        self.assertEqual(summary['categories'][0]['category'], '独立退款')
        self.assertEqual(summary['months'][0]['expense_cents'], -2000)


class LedgerPersistenceTests(unittest.TestCase):
    def test_fresh_schema_reopen_and_auto_vacuum(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'fresh.db'
            db = Database(path)
            try:
                db.init_schema()
                self.assertEqual(
                    db.conn.execute('PRAGMA auto_vacuum').fetchone()[0], 2)
                bank_id = db.add_vault_bank('新银行')
                db.add_vault_deposit(
                    bank_id, '新存单', 1000.0, 1.5, 12, '2027-01-01')
                first = db.add_ledger_entry(**record(day='2024-02-29'))
                refund = db.add_ledger_entry(
                    **record(kind='refund', amount='10', day='2024-03-01'))
                db.close()

                db.init_schema()
                self.assertEqual(db.get_ledger_entry(first)['amount_cents'], 10000)
                self.assertEqual(db.get_ledger_entry(refund)['kind'], 'refund')
                self.assertEqual(db.list_vault_banks()[0]['name'], '新银行')
                columns = {
                    row['name'] for row in db.conn.execute(
                        'PRAGMA table_info(ledger_entry)')}
                self.assertEqual(
                    columns, {'id', 'created_at', *RECORD_FIELDS})
                self.assertTrue(columns.isdisjoint({'to_account', 'refund_of'}))
            finally:
                db.close()

    def test_concurrent_independent_refunds_both_succeed(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / 'concurrent.db')
            try:
                db.init_schema()
                barrier = threading.Barrier(2)

                def refund():
                    try:
                        barrier.wait(timeout=10)
                        return db.add_ledger_entry(
                            **record(kind='refund', amount='60'))
                    finally:
                        db.close()

                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [pool.submit(refund) for _ in range(2)]
                    results = [future.result(timeout=40) for future in futures]
                self.assertEqual(len(set(results)), 2)
                rows = db.list_ledger_entries(
                    '2026-11-01', '2026-11-01', kind='refund')
                self.assertEqual(len(rows), 2)
                self.assertEqual(sum(row['amount_cents'] for row in rows), 12000)
            finally:
                db.close()


if __name__ == '__main__':
    unittest.main()

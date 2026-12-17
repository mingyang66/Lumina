import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from lumina import settings
from lumina.database import Database


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(str(self.root / 'history.db'))
        self.db.init_schema()

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def pending(self, name='source'):
        return self.db.add_file_pending(str(self.root / name))

    def test_memory_database_does_not_create_directories(self):
        with patch('lumina.database.os.makedirs', side_effect=AssertionError('内存库不应创建目录')):
            db = Database(':memory:')
            try:
                db.init_schema()
                clip = db.add_file_pending(str(self.root / 'memory-source'))
                with patch('lumina.database.FILE_STORE_THRESHOLD', 1):
                    db.complete_file(clip, b'large')
                self.assertEqual(db.get_file_data(clip)['data'], b'large')
                db.delete(clip)
            finally:
                db.close()

    def test_current_schema_data_and_reinitialization(self):
        text = self.db.add_text('plain text', source='first')
        image = self.db.add_image(b'image')
        file = self.pending()
        self.assertEqual(self.db.get(file)['file_status'], 'pending')
        self.assertTrue(self.db.complete_file(file, b''))
        self.assertEqual(self.db.add_text('plain text', source='second'), text)
        code = self.db.add_text('plain text', category='code')
        self.assertNotEqual(code, text)
        self.db.set_tags(text, 'one,two')
        self.db.set_pinned(text)
        self.db.init_schema()
        self.db.close()
        self.db.init_schema()
        columns = {row['name'] for row in self.db.conn.execute('PRAGMA table_info(clipboard)')}
        self.assertIn('data', columns)
        self.assertTrue(columns.isdisjoint({'image', 'file_data', 'file_name', 'file_error', 'file_size'}))
        self.assertEqual(self.db.get(text)['category'], 'text')
        self.assertEqual(self.db.get(text)['source'], 'second')
        self.assertEqual(self.db.get(text)['tags'], 'one,two')
        self.assertEqual(self.db.get(text)['pinned'], 1)
        self.assertEqual(self.db.get(image)['data'], b'image')
        self.assertEqual(self.db.get(image)['category'], 'image')
        self.assertEqual(self.db.get_file_data(file)['data'], b'')
        self.assertEqual(self.db.get(file)['file_status'], 'ready')
        self.assertEqual(self.db.count(), 4)
        self.assertEqual({row['id'] for row in self.db.search('plain')}, {text, code})
        self.assertEqual({row['cat'] for row in self.db.stats()[0]}, {'text', 'code', 'image', 'file'})

    def test_checkpoint_uses_current_wal_mode(self):
        self.db.add_text('checkpoint')
        self.assertEqual(self.db.conn.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
        statements = []
        self.db.conn.set_trace_callback(statements.append)
        try:
            self.db.checkpoint()
        finally:
            self.db.conn.set_trace_callback(None)
        self.assertIn('PRAGMA wal_checkpoint(PASSIVE)', statements)
        self.assertFalse(self.db.conn.in_transaction)

    def test_legacy_schema_is_not_migrated(self):
        db = Database(':memory:')
        try:
            db.conn.execute('CREATE TABLE clipboard (id INTEGER PRIMARY KEY, kind TEXT, '
                            'content TEXT, image BLOB, hash TEXT, source TEXT, created_at TEXT)')
            db.conn.executemany("INSERT INTO clipboard VALUES (?,'image',NULL,?,'h','','2020-01-01')",
                                [(1, b'one'), (2, b'two')])
            db.conn.commit()
            schema = db.conn.execute("SELECT sql FROM sqlite_master WHERE name='clipboard'").fetchone()[0]
            with self.assertRaises(sqlite3.OperationalError):
                db.init_schema()
            self.assertEqual(db.conn.execute("SELECT sql FROM sqlite_master WHERE name='clipboard'").fetchone()[0], schema)
            self.assertEqual([tuple(row) for row in db.conn.execute('SELECT id, image FROM clipboard')],
                             [(1, b'one'), (2, b'two')])
        finally:
            db.close()

    def test_clipboard_category_must_be_non_empty(self):
        clip = self.pending()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.conn:
                self.db.conn.execute(
                    "UPDATE clipboard SET category='' WHERE id=?", (clip,))

    def test_file_archive_threshold_is_ten_mib(self):
        from lumina.database import FILE_STORE_THRESHOLD
        self.assertEqual(FILE_STORE_THRESHOLD, 10 * 1024 * 1024)
        clip = self.pending()
        data = b'x' * FILE_STORE_THRESHOLD
        self.db.complete_file(clip, data)
        row = self.db.get(clip)
        self.assertEqual(row['data'], data)
        self.assertEqual(row['file_path'], '')
        self.assertFalse((self.root / 'file_store').exists())
        data += b'x'
        self.db.complete_file(clip, data)
        row = self.db.get(clip)
        self.assertIsNone(row['data'])
        archived = Path(self.db.resolve_file_path(row['file_path']))
        self.assertEqual(archived.read_bytes(), data)

    def test_complete_file_from_path_streams_large_files(self):
        clip = self.pending('stream-source')
        source = self.root / 'stream-source'
        payload = b'0123456789' * 10
        source.write_bytes(payload)
        with patch('lumina.database.FILE_STORE_THRESHOLD', 16):
            self.assertTrue(self.db.complete_file_from_path(
                clip, str(source), max_bytes=len(payload)))
        row = self.db.get(clip)
        self.assertIsNone(row['data'])
        self.assertEqual(row['file_status'], 'ready')
        archived = Path(self.db.resolve_file_path(row['file_path']))
        self.assertEqual(archived.read_bytes(), payload)
        self.assertTrue(self.db.delete(clip))
        self.assertFalse(archived.exists())

    def test_complete_file_from_path_rejects_oversize_and_missing_rows(self):
        source = self.root / 'too-big'
        source.write_bytes(b'x' * 33)
        clip = self.pending('too-big')
        with patch('lumina.database.FILE_STORE_THRESHOLD', 16):
            with self.assertRaisesRegex(ValueError, 'bytes limit'):
                self.db.complete_file_from_path(clip, str(source), max_bytes=32)
        self.assertEqual(self.db.get(clip)['file_status'], 'pending')

        gone = self.pending('gone')
        self.assertTrue(self.db.delete(gone))
        with patch('lumina.database.FILE_STORE_THRESHOLD', 16):
            self.assertFalse(self.db.complete_file_from_path(
                gone, str(source), max_bytes=100))
        store = self.root / 'file_store'
        self.assertEqual(list(store.iterdir()) if store.exists() else [], [])

    def test_cleanup_reclaims_free_pages_on_fresh_database(self):
        self.assertEqual(self.db.conn.execute('PRAGMA auto_vacuum').fetchone()[0], 2)
        clip = self.db.add_image(b'x' * (512 * 1024))
        with self.db.conn:
            self.db.conn.execute(
                "UPDATE clipboard SET created_at='2000-01-01' WHERE id=?", (clip,))
        self.db.conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        size_before = os.path.getsize(self.db.path)
        self.assertEqual(self.db.cleanup(1, 0), 1)
        self.db.conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        self.assertLess(os.path.getsize(self.db.path), size_before // 2)
        self.assertEqual(
            self.db.conn.execute('PRAGMA freelist_count').fetchone()[0], 0)

    def test_manual_delete_reclaims_free_pages(self):
        clip = self.db.add_image(b'x' * (512 * 1024))
        self.db.conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        size_before = os.path.getsize(self.db.path)
        self.assertTrue(self.db.delete(clip))
        self.assertLess(os.path.getsize(self.db.path), size_before // 2)
        self.assertEqual(
            self.db.conn.execute('PRAGMA freelist_count').fetchone()[0], 0)

    def test_delete_and_replace_archive(self):
        with patch('lumina.database.FILE_STORE_THRESHOLD', 1):
            clip = self.pending()
            self.assertTrue(self.db.complete_file(clip, b'large'))
            archived = Path(self.db.get_file_data(clip)['file_path'])
            self.assertEqual(archived.read_bytes(), b'large')
            self.db.complete_file(clip, b'')
            self.assertFalse(archived.exists())
            self.assertEqual(self.db.get_file_data(clip)['data'], b'')
            self.db.complete_file(clip, b'large')
            archived = Path(self.db.get_file_data(clip)['file_path'])
            self.assertTrue(self.db.delete(clip))
            self.assertFalse(archived.exists())
            self.assertFalse(self.db.complete_file(clip, b'late'))
            self.assertFalse(list((self.root / 'file_store').iterdir()))

    def test_cleanup_archives_and_pinned(self):
        with patch('lumina.database.FILE_STORE_THRESHOLD', 1):
            ids = [self.pending(str(i)) for i in range(3)]
            for clip in ids:
                self.db.complete_file(clip, b'large')
            paths = [Path(self.db.get_file_data(clip)['file_path']) for clip in ids]
            self.db.set_pinned(ids[0])
            self.assertEqual(self.db.cleanup(0, 1), 1)
            self.assertTrue(paths[0].exists())
            self.assertFalse(paths[1].exists())
            with self.db.conn:
                self.db.conn.execute("UPDATE clipboard SET created_at='2000-01-01'")
            self.assertEqual(self.db.cleanup(1, 0), 1)
            self.assertTrue(paths[0].exists())
            self.assertFalse(paths[2].exists())

    def test_reclamation_permission_error_preserves_committed_results(self):
        for operation in ('complete_file', 'cleanup', 'delete'):
            with self.subTest(operation=operation):
                clip = self.pending(operation)
                with patch('lumina.database.FILE_STORE_THRESHOLD', 1):
                    self.assertTrue(self.db.complete_file(clip, b'old archive'))
                archived = Path(self.db.get_file_data(clip)['file_path'])
                with patch('lumina.database.os.remove', side_effect=PermissionError('文件被占用')) as remove, \
                        self.assertLogs('lumina.database', level='WARNING') as captured:
                    if operation == 'complete_file':
                        self.assertTrue(self.db.complete_file(clip, b''))
                        row = self.db.get(clip)
                        self.assertEqual(row['file_status'], 'ready')
                        self.assertEqual(row['data'], b'')
                        self.assertEqual(row['file_path'], '')
                    elif operation == 'cleanup':
                        with self.db.conn:
                            self.db.conn.execute(
                                "UPDATE clipboard SET created_at='2000-01-01' WHERE id=?", (clip,))
                        self.assertEqual(self.db.cleanup(1, 0), 1)
                        self.assertIsNone(self.db.get(clip))
                    else:
                        self.assertTrue(self.db.delete(clip))
                        self.assertIsNone(self.db.get(clip))
                    remove.assert_called_once_with(str(archived))
                self.assertFalse(self.db.conn.in_transaction)
                self.assertEqual(archived.read_bytes(), b'old archive')
                self.assertEqual(len(captured.records), 1)
                self.assertIn('待后续回收', captured.records[0].getMessage())
                self.assertIn(str(archived), captured.records[0].getMessage())
                self.assertIsInstance(captured.records[0].exc_info[1], PermissionError)

    def test_current_archives_are_independent(self):
        with patch('lumina.database.FILE_STORE_THRESHOLD', 1):
            first, second = self.pending('one'), self.pending('two')
            self.db.complete_file(first, b'large')
            self.db.complete_file(second, b'large')
            first_path = Path(self.db.get_file_data(first)['file_path'])
            second_path = Path(self.db.get_file_data(second)['file_path'])
            self.assertNotEqual(first_path, second_path)
            self.assertEqual(self.pending('two'), second)
            self.assertEqual(self.db.get_file_data(second)['file_path'], str(second_path))
            self.db.complete_file(first, b'replacement')
            replacement = Path(self.db.get_file_data(first)['file_path'])
            self.assertNotEqual(replacement, first_path)
            self.assertFalse(first_path.exists())
            self.db.delete(first)
            self.assertFalse(replacement.exists())
            self.assertEqual(second_path.read_bytes(), b'large')
            self.db.delete(second)
            self.assertFalse(second_path.exists())

    def test_escape_is_not_read_or_deleted(self):
        outside = self.root / 'outside.bin'
        outside.write_bytes(b'private')
        for stored in ('../outside.bin', 'outside.bin', str(outside), 'file_store/../outside.bin'):
            with self.subTest(stored=stored):
                clip = self.pending(stored)
                with self.db.conn:
                    self.db.conn.execute('UPDATE clipboard SET file_path=? WHERE id=?', (stored, clip))
                with self.assertRaises(ValueError):
                    self.db.get_file_data(clip)
                self.db.delete(clip)
                self.assertEqual(outside.read_bytes(), b'private')

    def test_symlink_escape(self):
        store = self.root / 'file_store'
        store.mkdir()
        outside = self.root / 'outside.bin'
        outside.write_bytes(b'private')
        link = store / 'link.bin'
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest('当前环境不允许创建符号链接')
        clip = self.pending()
        with self.db.conn:
            self.db.conn.execute("UPDATE clipboard SET file_path='file_store/link.bin' WHERE id=?", (clip,))
        with self.assertRaises(ValueError):
            self.db.get_file_data(clip)
        self.db.delete(clip)
        self.assertEqual(outside.read_bytes(), b'private')

    def test_archive_delete_race_across_connections(self):
        clip = self.pending()
        entered, release, deleting = threading.Event(), threading.Event(), threading.Event()
        errors = []
        original = self.db._store_file_on_disk

        def delayed(clip_id, data):
            entered.set()
            if not release.wait(10):
                raise AssertionError('归档测试同步超时')
            return original(clip_id, data)

        def archive():
            try:
                self.db.complete_file(clip, b'large')
            except Exception as exc:
                errors.append(exc)
            finally:
                self.db.close()

        def delete():
            other = Database(self.db.path)
            try:
                deleting.set()
                other.delete(clip)
            except Exception as exc:
                errors.append(exc)
            finally:
                other.close()

        with patch('lumina.database.FILE_STORE_THRESHOLD', 1), patch.object(self.db, '_store_file_on_disk', delayed):
            worker = threading.Thread(target=archive)
            remover = threading.Thread(target=delete)
            worker.start()
            try:
                self.assertTrue(entered.wait(10))
                remover.start()
                self.assertTrue(deleting.wait(10))
            finally:
                release.set()
                worker.join(10)
                if remover.ident is not None:
                    remover.join(10)
        self.assertFalse(worker.is_alive())
        self.assertFalse(remover.is_alive())
        self.assertEqual(errors, [])
        self.assertIsNone(self.db.get(clip))
        self.assertEqual(list((self.root / 'file_store').iterdir()), [])

    def test_failed_archive_update_rolls_back_disk_file(self):
        clip = self.pending()
        self.db.conn.executescript("CREATE TRIGGER reject_archive BEFORE UPDATE ON clipboard "
                                   "BEGIN SELECT RAISE(ABORT, 'reject'); END;")
        with patch('lumina.database.FILE_STORE_THRESHOLD', 1):
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.complete_file(clip, b'large')
        self.assertEqual(self.db.get(clip)['file_status'], 'pending')
        self.assertEqual(list((self.root / 'file_store').iterdir()), [])

    def test_delete_rollback_keeps_archive(self):
        clip = self.pending()
        with patch('lumina.database.FILE_STORE_THRESHOLD', 1):
            self.db.complete_file(clip, b'large')
        archived = Path(self.db.get_file_data(clip)['file_path'])
        self.db.conn.executescript("CREATE TRIGGER reject_delete BEFORE DELETE ON clipboard "
                                   "BEGIN SELECT RAISE(ABORT, 'reject'); END;")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.delete(clip)
        self.assertIsNotNone(self.db.get(clip))
        self.assertEqual(archived.read_bytes(), b'large')

    def test_archive_root_symlink_is_rejected(self):
        outside = self.root / 'outside'
        outside.mkdir()
        store = self.root / 'file_store'
        try:
            store.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest('当前环境不允许创建符号链接')
        clip = self.pending()
        with patch('lumina.database.FILE_STORE_THRESHOLD', 1):
            with self.assertRaises(ValueError):
                self.db.complete_file(clip, b'large')
        self.assertEqual(list(outside.iterdir()), [])

    def test_cli_process_exit_codes(self):
        config = self.root / 'config.json'
        config.write_text(json.dumps({'db_path': self.db.path}), encoding='utf-8')
        clip = self.pending()
        self.db.complete_file(clip, b'')
        target = self.root / 'empty.out'
        command = [sys.executable, '-B', str(Path(main.__file__).resolve()), '-c', str(config), 'export']
        result = subprocess.run([*command, str(clip), str(target)], cwd=self.root,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(target.read_bytes(), b'')
        missing = self.pending('missing')
        result = subprocess.run([*command, str(missing), str(self.root / 'missing.out')],
                                cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertIn('export failed', result.stderr)
        self.assertFalse((self.root / 'missing.out').exists())

    def test_pinned_and_category_filters_are_pushed_into_sql(self):
        """收藏/分类筛选必须下推到 SQL，不得依赖「先取最近 N 条再内存过滤」。

        回归背景：列表页原先固定 list_recent(60) 后再在内存里筛收藏，导致被
        后续新记录挤出前 60 名的收藏在界面上凭空"消失"（库中仍有 8 条，界面
        只显示 1 条）。这里用「收藏早于大量非收藏记录」的构造复现该场景。
        """
        pinned_id = self.db.add_text('最早的收藏', source='old')
        self.db.set_pinned(pinned_id)
        for i in range(80):
            self.db.add_text(f'后续记录 {i}', source='new')

        # 未下推时：最近 N 条窗口内已看不到那条收藏。
        window = {r['id'] for r in self.db.list_recent(60)}
        self.assertNotIn(pinned_id, window)

        # 下推后：LIMIT 作用在匹配集合上，收藏必然可见。
        pinned_rows = self.db.list_recent(60, pinned=True)
        self.assertEqual([r['id'] for r in pinned_rows], [pinned_id])
        self.assertEqual(self.db.count('', pinned=True), 1)

        # 分类筛选同样下推：结果全部属于该分类，且不超过 limit；
        # limit 内的条数等于「该分类总数」与 limit 的较小值。
        for category in ('text', 'code'):
            rows = self.db.list_recent(60, category=category)
            total = self.db.count('', category=category)
            self.assertEqual(len(rows), min(60, total))
            for row in rows:
                self.assertEqual(row['category'], category)

    def test_search_pushes_filters_into_sql(self):
        """搜索与筛选组合时，条件也必须同时下推，否则命中会被窗口截断。"""
        pinned_id = self.db.add_text('needle 收藏', source='old')
        self.db.set_pinned(pinned_id)
        for i in range(80):
            self.db.add_text(f'needle 后续 {i}', source='new')

        # 窗口内未下推时搜不到那条老收藏。
        window = {r['id'] for r in self.db.search('needle', 60)}
        self.assertNotIn(pinned_id, window)

        rows = self.db.search('needle', 60, pinned=True)
        self.assertEqual([r['id'] for r in rows], [pinned_id])

        # 分类 + 搜索组合下推，结果必须同时满足两个条件。
        code_id = self.db.add_text('needle code', category='code')
        rows = self.db.search('needle', 60, category='code')
        self.assertEqual([r['id'] for r in rows], [code_id])

    def test_category_filter_uses_exact_category(self):
        clip = self.db.add_text('普通文本', category='text')
        self.assertIn(clip, [
            row['id'] for row in self.db.list_recent(60, category='text')])
        self.assertNotIn(clip, [
            row['id'] for row in self.db.list_recent(60, category='code')])

    def test_empty_export_and_missing_data_nonzero(self):
        cfg = {'db_path': self.db.path}
        clip = self.pending()
        self.db.complete_file(clip, b'')
        output = self.root / 'export.bin'
        with contextlib.redirect_stdout(io.StringIO()):
            main.cmd_export(cfg, clip, str(output))
        self.assertEqual(output.read_bytes(), b'')
        for kind in ('file', 'image', 'absent'):
            clip = self.pending(kind) if kind == 'file' else self.db.add_image(b'x')
            if kind == 'image':
                with self.db.conn:
                    self.db.conn.execute('UPDATE clipboard SET data=NULL WHERE id=?', (clip,))
            if kind == 'absent':
                clip = 999999
            target = self.root / (kind + '.out')
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    main.cmd_export(cfg, clip, str(target))
            self.assertEqual(error.exception.code, 1)
            self.assertFalse(target.exists())


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.previous = os.getcwd()
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self.previous)
        self.temp.cleanup()

    def write_config(self, path, db_path='data/history.db'):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'db_path': db_path, 'autostart': False}), encoding='utf-8')

    def test_relative_database_uses_only_config_directory(self):
        config = self.root / 'configdir' / 'config.json'
        self.write_config(config)
        original = config.read_bytes()
        target = config.parent / 'data' / 'history.db'
        legacy = self.root / 'data' / 'history.db'
        legacy.parent.mkdir()
        legacy.write_bytes(b'legacy')
        self.assertEqual(settings.load_config(config)['db_path'], str(target))
        self.assertFalse(target.exists())
        target.parent.mkdir()
        target.write_bytes(b'current')
        self.assertEqual(settings.load_config(config)['db_path'], str(target))
        elsewhere = self.root / 'elsewhere'
        elsewhere.mkdir()
        os.chdir(elsewhere)
        self.assertEqual(settings.load_config(config)['db_path'], str(target))
        self.assertEqual(config.read_bytes(), original)
        self.assertEqual(legacy.read_bytes(), b'legacy')
        self.assertEqual(target.read_bytes(), b'current')

    def test_absolute_and_memory_database_paths_are_preserved(self):
        config = self.root / 'configdir' / 'config.json'
        for db_path in (str(self.root / 'absolute.db'), ':memory:'):
            with self.subTest(db_path=db_path):
                self.write_config(config, db_path)
                original = config.read_bytes()
                self.assertEqual(settings.load_config(config)['db_path'], db_path)
                self.assertEqual(config.read_bytes(), original)

    def test_missing_default_config_is_created_from_builtin_defaults(self):
        """仓库不跟踪 config.json：首次运行按代码内默认值生成。"""
        target = self.root / 'config.json'
        self.assertFalse(target.exists())
        with patch.object(settings, 'default_config_path', return_value=str(target)):
            cfg = settings.load_config()
        self.assertTrue(target.is_file())
        self.assertEqual(cfg['db_path'], str(self.root / 'data' / 'lumina.db'))
        self.assertEqual(cfg['retention_days'], 30)
        written = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(written['db_path'], 'data/lumina.db')
        self.assertEqual(written['panel_split'], 0.38)
        self.assertNotIn('money_crypto', written)

    def test_frozen_bootstrap_uses_bundle_template_and_leaves_exe_config_absent(self):
        executable = self.root / 'portable' / 'Lumina.exe'
        executable.parent.mkdir(parents=True)
        bundle = self.root / 'unpack'
        self.write_config(bundle / 'config.json', 'data/lumina.db')
        local_config = self.root / 'local' / 'Lumina' / 'config.json'
        self.write_config(local_config, 'old/history.db')
        local_before = local_config.read_bytes()
        with patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, '_MEIPASS', str(bundle), create=True), \
                patch.object(sys, 'executable', str(executable)), \
                patch.dict(os.environ, {'LOCALAPPDATA': str(self.root / 'local')}):
            stable = Path(settings.default_config_path())
            self.assertEqual(
                stable, executable.parent / 'data' / 'config.json')
            cfg = settings.load_config()
            target = str(executable.parent / 'data' / 'lumina.db')
            self.assertEqual(cfg['db_path'], target)
            self.assertFalse(Path(target).exists())
            self.assertFalse((executable.parent / 'config.json').exists())
            self.assertTrue(stable.is_file())
            self.assertEqual(stable.parent, Path(target).parent)
            written = json.loads(stable.read_text(encoding='utf-8'))
            self.assertEqual(written['db_path'], 'data/lumina.db')
            self.assertEqual(settings.load_config(stable)['db_path'], cfg['db_path'])
            cfg['autostart'] = True
            settings.save_config(cfg)
            (bundle / 'config.json').unlink()
            os.chdir(executable.parent)
            self.assertEqual(settings.load_config(), cfg)
        self.assertEqual(local_config.read_bytes(), local_before)

    def test_frozen_without_template_ignores_legacy_localappdata_config(self):
        executable = self.root / 'portable' / 'Lumina.exe'
        bundle = self.root / 'unpack'
        bundle.mkdir()
        local_config = self.root / 'local' / 'Lumina' / 'config.json'
        self.write_config(local_config, 'old/history.db')
        with patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, '_MEIPASS', str(bundle), create=True), \
                patch.object(sys, 'executable', str(executable)), \
                patch.dict(os.environ, {'LOCALAPPDATA': str(self.root / 'local')}):
            with self.assertRaises(FileNotFoundError):
                settings.load_config()
            self.assertFalse((executable.parent / 'config.json').exists())
            self.assertFalse(Path(settings.default_config_path()).exists())
            self.assertTrue(local_config.exists())

    def test_frozen_database_is_created_next_to_exe(self):
        executable = self.root / 'portable' / 'Lumina.exe'
        bundle = self.root / 'unpack'
        self.write_config(bundle / 'config.json', 'data/lumina.db')
        (bundle / 'data').mkdir()
        (bundle / 'data' / 'schema.sql').write_bytes(
            (Path(__file__).resolve().parent.parent / 'data' / 'schema.sql').read_bytes())
        with patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, '_MEIPASS', str(bundle), create=True), \
                patch.object(sys, 'executable', str(executable)), \
                patch.dict(os.environ, {'LOCALAPPDATA': str(self.root / 'local')}):
            cfg = settings.load_config()
            db = Database(cfg['db_path'])
            try:
                db.init_schema()
                expected = executable.parent / 'data' / 'lumina.db'
                self.assertEqual(Path(db.path), expected)
                self.assertTrue(expected.is_file())
                self.assertFalse((bundle / 'data' / 'lumina.db').exists())
                self.assertFalse((executable.parent / 'config.json').exists())
                self.assertTrue(
                    (executable.parent / 'data' / 'config.json').is_file())
            finally:
                db.close()

    def test_autostart_uses_stable_config_without_registry_access(self):
        fake_registry = unittest.mock.MagicMock()
        executable = self.root / 'portable' / 'Lumina.exe'
        with patch.object(sys, 'frozen', True, create=True), \
                patch.object(sys, 'executable', str(executable)), \
                patch.dict(os.environ, {'LOCALAPPDATA': str(self.root / 'local')}), \
                patch.dict(sys.modules, {'winreg': fake_registry}), patch.object(settings.os, 'name', 'nt'):
            settings.set_autostart(True, None)
            command = fake_registry.SetValueEx.call_args.args[-1]
            self.assertIn(settings.default_config_path(), command)
            self.assertIn(str(executable), command)


if __name__ == '__main__':
    unittest.main()

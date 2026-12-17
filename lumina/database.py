import hashlib
import logging
import os
import sqlite3
import sys
import threading
import uuid

FILE_STORE_DIR = "file_store"
FILE_STORE_THRESHOLD = 10 * 1024 * 1024  # 10 MiB

FTS_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS clipboard_ai AFTER INSERT ON clipboard BEGIN
    INSERT INTO clipboard_fts(rowid, content, tags, source)
    VALUES (new.id, new.content, new.tags, new.source);
END;
CREATE TRIGGER IF NOT EXISTS clipboard_ad AFTER DELETE ON clipboard BEGIN
    INSERT INTO clipboard_fts(clipboard_fts, rowid, content, tags, source)
    VALUES ('delete', old.id, old.content, old.tags, old.source);
END;
CREATE TRIGGER IF NOT EXISTS clipboard_au AFTER UPDATE OF content, tags, source ON clipboard BEGIN
    INSERT INTO clipboard_fts(clipboard_fts, rowid, content, tags, source)
    VALUES ('delete', old.id, old.content, old.tags, old.source);
    INSERT INTO clipboard_fts(rowid, content, tags, source)
    VALUES (new.id, new.content, new.tags, new.source);
END;
"""

LIST_COLUMNS = (
    "id, kind, category, source, pinned, tags, created_at, "
    "CASE WHEN content IS NULL THEN length(data) ELSE length(content) END AS size, "
    "substr(replace(replace(content, char(13), ' '), char(10), ' '), 1, 60) AS preview "
)

JOIN_COLUMNS = (
    "c.id, c.kind, c.category, c.source, c.pinned, c.tags, c.created_at, "
    "CASE WHEN c.content IS NULL THEN length(c.data) "
    "ELSE length(c.content) END AS size, "
    "substr(replace(replace(c.content, char(13), ' '), char(10), ' '), 1, 60) AS preview "
)


class Database:
    def __init__(self, path):
        self.path = os.fspath(path) if os.fspath(path) == ':memory:' else os.path.abspath(path)
        self._local = threading.local()
        self._fts = None
        self._financial_encryption_enabled = False
        self._financial_key = None
        db_dir = os.path.dirname(os.path.abspath(path))
        self._file_store_dir = os.path.join(db_dir, FILE_STORE_DIR)
        # 仅真正归档时创建目录；内存数据库不接触文件系统。

    @staticmethod
    def _schema_path():
        base = getattr(sys, "_MEIPASS", None)
        if base:
            return os.path.join(base, "data", "schema.sql")
        return os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "schema.sql")

    def _load_schema(self):
        with open(self._schema_path(), encoding="utf-8") as stream:
            return stream.read()

    def resolve_file_path(self, stored_path):
        """只接受数据库旁真实 file_store 内的相对路径，拒绝链接逃逸。"""
        if not stored_path or self.path == ':memory:' or os.path.isabs(stored_path):
            raise ValueError("无效的归档文件路径")
        # 先规范数据库目录，兼容 Windows 的 8.3 短路径别名。
        db_dir = os.path.realpath(os.path.dirname(self.path))
        root = os.path.join(db_dir, FILE_STORE_DIR)
        candidate = os.path.abspath(os.path.join(db_dir, stored_path))
        if (os.path.normcase(os.path.realpath(root)) != os.path.normcase(root)
                or os.path.commonpath((root, candidate)) != root
                or candidate == root
                or os.path.normcase(os.path.realpath(candidate)) != os.path.normcase(candidate)):
            raise ValueError("归档文件路径越界或包含符号链接")
        return candidate

    def _remove_stored_file(self, stored_path):
        if not stored_path:
            return
        try:
            path = self.resolve_file_path(stored_path)
        except ValueError:
            return
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except OSError:
            # 回收是提交后的尽力操作，不能把数据库成功误报为失败。
            logging.getLogger(__name__).warning(
                "归档文件回收失败，待后续回收: %s", path, exc_info=True)

    def _new_store_path(self, clip_id):
        os.makedirs(self._file_store_dir, exist_ok=True)
        relative = os.path.join(FILE_STORE_DIR, f"{clip_id}_{uuid.uuid4().hex}.bin")
        return relative, self.resolve_file_path(relative)

    def _store_file_on_disk(self, clip_id, data):
        relative, store_path = self._new_store_path(clip_id)
        try:
            with open(store_path, "xb") as stream:
                stream.write(data)
        except Exception:
            if os.path.isfile(store_path):
                os.remove(store_path)
            raise
        return relative

    def _store_file_from_path(self, clip_id, source_path, max_bytes=0):
        relative, store_path = self._new_store_path(clip_id)
        total = 0
        try:
            with open(source_path, "rb") as source, open(store_path, "xb") as target:
                while chunk := source.read(1024 * 1024):
                    total += len(chunk)
                    if max_bytes and max_bytes > 0 and total > max_bytes:
                        raise ValueError(f"file exceeds {max_bytes} bytes limit")
                    target.write(chunk)
        except Exception:
            if os.path.isfile(store_path):
                os.remove(store_path)
            raise
        return relative

    @property
    def conn(self):
        conn = getattr(self._local, "conn", None)
        if conn is None:
            if self.path != ':memory:':
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
            conn = sqlite3.connect(self.path, timeout=30)
            conn.row_factory = sqlite3.Row
            # 新库直接启用增量回收；释放记录后只需 incremental_vacuum，
            # 不再留下长期不收缩的数据库文件。已有库需 VACUUM 才能切换模式。
            conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.execute("PRAGMA busy_timeout=30000")
            self._local.conn = conn
        return conn

    def unlock_financial_data(self, data_key):
        if not isinstance(data_key, bytes) or len(data_key) != 32:
            raise ValueError("金额数据密钥无效")
        self._financial_key = data_key

    def lock_financial_data(self):
        self._financial_key = None

    def _require_financial_key(self):
        if not self._financial_encryption_enabled:
            return None
        if self._financial_key is None:
            raise PermissionError("金额数据尚未解锁")
        return self._financial_key

    @staticmethod
    def _next_table_id(conn, table):
        row = conn.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
        sequence = row[0] if row else 0
        maximum = conn.execute(f"SELECT COALESCE(MAX(id),0) FROM {table}").fetchone()[0]
        return max(sequence, maximum) + 1

    def _decode_money_row(self, row, table, field):
        if row is None or not self._financial_encryption_enabled:
            return row
        from .money_crypto import decrypt_amount
        data_key = self._require_financial_key()
        record = dict(row)
        record[field] = decrypt_amount(
            data_key, table, record["id"], field, record[field])
        if field == "principal":
            record[field] = record[field] / 100
        return record

    def init_schema(self, *, encrypted_finances=False, reset_financial_data=False):
        self._financial_encryption_enabled = bool(encrypted_finances)
        conn = self.conn
        if reset_financial_data:
            if not self._financial_encryption_enabled:
                raise ValueError("只能在财务加密模式下清理旧数据")
            # 用户明确选择丢弃旧财务数据；不复制、不导出，也不备份旧金额。
            conn.execute("PRAGMA secure_delete=ON")
            conn.execute("BEGIN IMMEDIATE")
            try:
                for table in ("ledger_entry", "vault_deposit", "vault_bank"):
                    conn.execute(f"DROP TABLE IF EXISTS {table}")
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        self.conn.executescript(self._load_schema())
        self._init_fts()
        self.conn.commit()
        if reset_financial_data and self.path != ":memory:":
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("VACUUM")

    def _init_fts(self):
        if self._fts is not None:
            return
        token = None
        for candidate in ("trigram", "unicode61"):
            try:
                self.conn.execute(
                    "CREATE VIRTUAL TABLE temp.fts_probe_tmp "
                    f"USING fts5(x, tokenize='{candidate}')")
                self.conn.execute("DROP TABLE temp.fts_probe_tmp")
                token = candidate
                break
            except sqlite3.OperationalError:
                continue
        if token is None:
            self._fts = False
            return
        try:
            has_fts = self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='clipboard_fts'").fetchone()
            if not has_fts:
                self.conn.execute(
                    "CREATE VIRTUAL TABLE clipboard_fts USING fts5("
                    "content, tags, source, content='clipboard', content_rowid='id', "
                    f"tokenize='{token}')")
                self.conn.execute(
                    "INSERT INTO clipboard_fts(clipboard_fts) VALUES('rebuild')")
            self.conn.executescript(FTS_TRIGGERS)
            self._fts = True
        except sqlite3.OperationalError:
            self._fts = False

    def _add(self, kind, category, content, blob, source):
        digest_data = content.encode("utf-8") if content is not None else blob
        h = hashlib.sha256(digest_data).hexdigest()
        try:
            self.conn.execute(
                "INSERT INTO clipboard(kind, category, content, data, hash, "
                "source, created_at) "
                "VALUES (?,?,?,?,?,?,strftime('%Y-%m-%d %H:%M:%f','now','localtime')) "
                "ON CONFLICT(category, hash) DO UPDATE SET "
                "source=excluded.source, "
                "created_at=strftime('%Y-%m-%d %H:%M:%f','now','localtime')",
                (kind, category, content, blob, h, source or ""),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT id FROM clipboard WHERE category=? AND hash=? "
                "ORDER BY id DESC LIMIT 1", (category, h)
            ).fetchone()
            return row["id"]
        except Exception:
            self.conn.rollback()
            raise

    def add_text(self, text, source="", max_bytes=512 * 1024, category=None):
        data = text.encode("utf-8")
        if len(data) > max_bytes:
            text = data[:max_bytes].decode("utf-8", "ignore")
        if category is None:
            from .text_classifier import classify_text
            category = classify_text(text)
        return self._add("text", category, text, None, source)

    def add_image(self, png, source=""):
        return self._add("image", "image", None, png, source)

    def add_file_pending(self, path, source="", status="pending"):
        """快速插入文件元数据，工作线程随后填充 data 或独立归档文件。"""
        path = os.path.abspath(path)
        h = hashlib.sha256(path.encode("utf-8")).hexdigest()
        try:
            self.conn.execute(
                "INSERT INTO clipboard(kind, category, content, "
                "file_status, hash, source, created_at) "
                "VALUES ('text', 'file', ?, ?, ?, ?, "
                "strftime('%Y-%m-%d %H:%M:%f','now','localtime')) "
                "ON CONFLICT(category, hash) DO UPDATE SET "
                "source=excluded.source, "
                "created_at=strftime('%Y-%m-%d %H:%M:%f','now','localtime'), "
                "file_status=CASE WHEN clipboard.file_status='ready' "
                "THEN clipboard.file_status ELSE excluded.file_status END",
                (path, status, h, source or ""))
            self.conn.commit()
            row = self.conn.execute(
                "SELECT id FROM clipboard WHERE category='file' AND hash=?",
                (h,)).fetchone()
            return row["id"]
        except Exception:
            self.conn.rollback()
            raise

    def complete_file(self, clip_id, data):
        new_path = ''
        try:
            # 与删除/清理跨线程、跨连接串行化，避免删除后重新生成孤儿文件。
            self.conn.execute("BEGIN IMMEDIATE")
            row = self.conn.execute(
                "SELECT file_path FROM clipboard WHERE id=? AND category='file'",
                (clip_id,)).fetchone()
            if row is None:
                self.conn.rollback()
                return False
            if len(data) > FILE_STORE_THRESHOLD and self.path != ':memory:':
                new_path = self._store_file_on_disk(clip_id, data)
            self.conn.execute(
                "UPDATE clipboard SET data=?, file_path=?, file_status='ready' WHERE id=?",
                (None if new_path else data, new_path, clip_id))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            self._remove_stored_file(new_path)
            raise
        self._reclaim_free_pages()
        self._remove_stored_file(row['file_path'])
        return True

    def complete_file_from_path(self, clip_id, source_path, max_bytes=0):
        """归档剪贴板文件；大文件直接流式写入 file_store，不先整块读入内存。"""
        size = os.path.getsize(source_path)
        if max_bytes and max_bytes > 0 and size > max_bytes:
            raise ValueError(f"file exceeds {max_bytes} bytes limit")
        if self.path == ":memory:" or size <= FILE_STORE_THRESHOLD:
            with open(source_path, "rb") as stream:
                data = stream.read()
            if max_bytes and max_bytes > 0 and len(data) > max_bytes:
                raise ValueError(f"file exceeds {max_bytes} bytes limit")
            return self.complete_file(clip_id, data)

        new_path = ''
        try:
            new_path = self._store_file_from_path(clip_id, source_path, max_bytes)
            self.conn.execute("BEGIN IMMEDIATE")
            row = self.conn.execute(
                "SELECT file_path FROM clipboard WHERE id=? AND category='file'",
                (clip_id,)).fetchone()
            if row is None:
                self.conn.rollback()
                self._remove_stored_file(new_path)
                return False
            self.conn.execute(
                "UPDATE clipboard SET data=NULL, file_path=?, file_status='ready' WHERE id=?",
                (new_path, clip_id))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            self._remove_stored_file(new_path)
            raise
        self._reclaim_free_pages()
        self._remove_stored_file(row['file_path'])
        return True

    def fail_file(self, clip_id, error):
        with self.conn:
            self.conn.execute(
                "UPDATE clipboard SET file_status='failed' WHERE id=?", (clip_id,))

    def _reclaim_free_pages(self):
        """Shrink an incremental-auto-vacuum database without a full VACUUM."""
        try:
            # 该 PRAGMA 每释放一页返回一行；必须取尽结果集才会执行完。
            self.conn.execute("PRAGMA incremental_vacuum").fetchall()
        except sqlite3.Error:
            logging.getLogger(__name__).warning(
                "释放 SQLite 空闲页失败，将在下次清理重试", exc_info=True)

    def cleanup(self, retention_days, max_rows):
        deleted = 0
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            old_files = []
            if retention_days and retention_days > 0:
                rows = self.conn.execute(
                    "SELECT id, file_path FROM clipboard WHERE pinned=0 "
                    "AND julianday(created_at) < julianday('now','localtime',?)",
                    (f"-{int(retention_days)} days",),
                ).fetchall()
                for r in rows:
                    if r["file_path"]:
                        old_files.append(r["file_path"])
                cur = self.conn.execute(
                    "DELETE FROM clipboard WHERE pinned=0 "
                    "AND julianday(created_at) < julianday('now','localtime',?)",
                    (f"-{int(retention_days)} days",),
                )
                deleted += cur.rowcount
            if max_rows and max_rows > 0:
                rows = self.conn.execute(
                    "SELECT id, file_path FROM clipboard WHERE pinned=0 AND id NOT IN "
                    "(SELECT id FROM clipboard WHERE pinned=0 "
                    "ORDER BY created_at DESC, id DESC LIMIT ?)",
                    (int(max_rows),),
                ).fetchall()
                for r in rows:
                    if r["file_path"]:
                        old_files.append(r["file_path"])
                cur = self.conn.execute(
                    "DELETE FROM clipboard WHERE pinned=0 AND id NOT IN "
                    "(SELECT id FROM clipboard WHERE pinned=0 "
                    "ORDER BY created_at DESC, id DESC LIMIT ?)",
                    (int(max_rows),),
                )
                deleted += cur.rowcount
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        if deleted:
            self._reclaim_free_pages()
        for fp in old_files:
            self._remove_stored_file(fp)
        self.checkpoint()
        return deleted

    @staticmethod
    def _filter_clauses(category, pinned, alias=""):
        """收藏/分类筛选条件，供下推到 SQL 复用。

        筛选必须在 SQL 层完成，LIMIT 才会作用在匹配集合上；新库由 schema
        保证 category 非空，分类索引可直接命中。
        """
        prefix = f"{alias}." if alias else ""
        clauses, params = [], []
        if pinned:
            clauses.append(f"{prefix}pinned=1")
        elif category:
            clauses.append(f"{prefix}category=?")
            params.append(category)
        return clauses, params

    def list_recent(self, n=20, category=None, pinned=False, offset=0):
        clauses, params = self._filter_clauses(category, pinned)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        return self.conn.execute(
            f"SELECT {LIST_COLUMNS} FROM clipboard{where} "
            "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (*params, n, offset),
        ).fetchall()

    @staticmethod
    def _like_pattern(query):
        """把用户输入当字面子串；`%` / `_` 不再充当通配符。"""
        escaped = (query.replace("\\", "\\\\")
                   .replace("%", "\\%")
                   .replace("_", "\\_"))
        return f"%{escaped}%"

    def _search_plan(self, query):
        """列表和计数共用同一查询后端，避免两边命中集合不一致。"""
        query = (query or "").strip()
        if not query:
            return None, None
        if self._fts and len(query) >= 3:
            return "fts", '"' + query.replace('"', '""') + '"'
        return "like", self._like_pattern(query)

    def search(self, query, n=20, category=None, pinned=False, offset=0):
        mode, value = self._search_plan(query)
        if mode is None:
            return []
        clauses, params = self._filter_clauses(category, pinned, alias="c")
        extra = " AND " + " AND ".join(clauses) if clauses else ""
        if mode == "fts":
            return self.conn.execute(
                f"SELECT {JOIN_COLUMNS} "
                "FROM clipboard_fts f JOIN clipboard c ON c.id = f.rowid "
                f"WHERE clipboard_fts MATCH ?{extra} "
                "ORDER BY c.created_at DESC, c.id DESC LIMIT ? OFFSET ?",
                (value, *params, n, offset),
            ).fetchall()
        return self.conn.execute(
            f"SELECT {LIST_COLUMNS} FROM clipboard c "
            "WHERE (c.content LIKE ? ESCAPE '\\' OR c.tags LIKE ? ESCAPE '\\' "
            f"OR c.source LIKE ? ESCAPE '\\'){extra} "
            "ORDER BY c.created_at DESC, c.id DESC LIMIT ? OFFSET ?",
            (value, value, value, *params, n, offset),
        ).fetchall()

    def count(self, query="", category=None, pinned=False):
        """Count records for the history status line."""
        mode, value = self._search_plan(query)
        clauses, params = self._filter_clauses(category, pinned, alias="c")
        if mode == "fts":
            clauses.append("clipboard_fts MATCH ?")
            params.append(value)
            source = "clipboard_fts f JOIN clipboard c ON c.id = f.rowid"
        else:
            if mode == "like":
                clauses.append(
                    "(c.content LIKE ? ESCAPE '\\' OR c.tags LIKE ? ESCAPE '\\' "
                    "OR c.source LIKE ? ESCAPE '\\')")
                params.extend((value, value, value))
            source = "clipboard c"
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        return self.conn.execute(
            f"SELECT COUNT(*) FROM {source}{where}", params).fetchone()[0]

    def set_pinned(self, clip_id, pinned=True):
        with self.conn:
            cur = self.conn.execute(
                "UPDATE clipboard SET pinned=? WHERE id=?",
                (1 if pinned else 0, clip_id))
        return cur.rowcount > 0

    def set_tags(self, clip_id, tags):
        norm = ",".join(t.strip() for t in str(tags).replace("\uff0c", ",").split(",")
                        if t.strip())
        with self.conn:
            cur = self.conn.execute(
                "UPDATE clipboard SET tags=? WHERE id=?", (norm, clip_id))
        return cur.rowcount > 0

    def delete(self, clip_id):
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            row = self.conn.execute(
                "SELECT file_path FROM clipboard WHERE id=?", (clip_id,)).fetchone()
            cur = self.conn.execute("DELETE FROM clipboard WHERE id=?", (clip_id,))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        deleted = cur.rowcount > 0
        if deleted:
            self._reclaim_free_pages()
            self.checkpoint()
        if row:
            self._remove_stored_file(row['file_path'])
        return deleted

    def checkpoint(self):
        self.conn.execute("PRAGMA wal_checkpoint(PASSIVE)")

    def close(self):
        self.lock_financial_data()
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            # 退出前把 WAL 截断：PASSIVE 的 checkpoint() 只把页写回主库，
            # -wal 文件会一直保持运行期的峰值大小（实测 83 MB 的库旁边躺着
            # 83 MB 的 -wal，直到下次有写入才慢慢回收）。TRUNCATE 在有别的
            # 连接读取时会返回 busy，但页已经落盘，截断失败不影响正确性。
            try:
                if self.path != ":memory:":
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                logging.debug("lumina: wal checkpoint on close failed", exc_info=True)
            conn.close()
            self._local.conn = None

    def get(self, clip_id):
        return self.conn.execute(
            "SELECT * FROM clipboard WHERE id=?", (clip_id,)
        ).fetchone()

    def get_text(self, clip_id):
        """文本和文件记录的轻量读取，不加载图片或文件 BLOB。"""
        return self.conn.execute(
            "SELECT id, kind, category, source, pinned, tags, created_at, content, "
            "file_path, file_status, length(data) AS data_size "
            "FROM clipboard WHERE id=?", (clip_id,)
        ).fetchone()

    def get_file_data(self, clip_id):
        row = self.conn.execute(
            "SELECT content AS source_path, file_path, data, file_status "
            "FROM clipboard WHERE id=? AND category='file'", (clip_id,)
        ).fetchone()
        if not row:
            return None

        result = dict(row)
        stored_path = result.get("file_path") or ""
        if stored_path:
            abs_path = self.resolve_file_path(stored_path)
            result["file_path"] = abs_path
            if result['data'] is None:
                with open(abs_path, "rb") as stream:
                    result["data"] = stream.read()
        return result

    # ---------- 密匣：银行资产 ----------
    #
    # 这几条刻意**不复用** ``clipboard`` 表的任何机制：密匣是另一类数据
    # （结构化记录，不是剪贴历史），混进同一张表会被 cleanup 的保留天数
    # 清掉、被 FTS 索引进去、被列表页当成一条剪贴记录显示出来。独立表是
    # 唯一能保证「密匣里的东西不会被别的功能碰」的做法。
    #
    # 排序一律 ``ORDER BY sort_index, id``：sort_index 全为 0 时退化成按 id，
    # 也就是插入顺序；将来接拖拽就只需重写 sort_index。

    def list_vault_banks(self):
        return self.conn.execute(
            "SELECT id, name, sort_index FROM vault_bank "
            "ORDER BY sort_index, id").fetchall()

    def add_vault_bank(self, name, sort_index=0):
        name = (name or "").strip()
        if not name:
            raise ValueError("银行名不能为空")
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO vault_bank(name, sort_index) VALUES (?,?)",
                (name, int(sort_index)))
        return cur.lastrowid

    def rename_vault_bank(self, bank_id, name):
        name = (name or "").strip()
        if not name:
            raise ValueError("银行名不能为空")
        with self.conn:
            cur = self.conn.execute(
                "UPDATE vault_bank SET name=? WHERE id=?", (name, bank_id))
        return cur.rowcount > 0

    def delete_vault_bank(self, bank_id):
        """删银行**连同它的存单**。两步在一个事务里，不会留下孤儿存单。"""
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            self.conn.execute(
                "DELETE FROM vault_deposit WHERE bank_id=?", (bank_id,))
            cur = self.conn.execute(
                "DELETE FROM vault_bank WHERE id=?", (bank_id,))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        return cur.rowcount > 0

    def list_vault_deposits(self, bank_id=None):
        """列出存单；金额加密模式仅在解锁后返回明文本金。"""
        self._require_financial_key()
        if bank_id is None:
            rows = self.conn.execute(
                "SELECT * FROM vault_deposit "
                "ORDER BY bank_id, sort_index, id").fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM vault_deposit WHERE bank_id=? "
                "ORDER BY sort_index, id", (bank_id,)).fetchall()
        if self._financial_encryption_enabled:
            return [self._decode_money_row(
                row, "vault_deposit", "principal") for row in rows]
        return rows

    @staticmethod
    def _principal_to_cents(principal):
        from decimal import Decimal, InvalidOperation
        try:
            value = Decimal(str(principal))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("本金金额无效") from exc
        if not value.is_finite() or value <= 0:
            raise ValueError("本金须为正数且最多两位小数")
        cents = value * 100
        if cents != cents.to_integral_value() or cents >= 10 ** 20:
            raise ValueError("本金最多两位小数且不能超出安全范围")
        return int(cents)

    def add_vault_deposit(self, bank_id, name, principal, rate, months,
                          end_date, sort_index=0):
        conn = self.conn
        if not self._financial_encryption_enabled:
            with conn:
                cur = conn.execute(
                    "INSERT INTO vault_deposit(bank_id, name, principal, rate, "
                    "months, end_date, sort_index) VALUES (?,?,?,?,?,?,?)",
                    (int(bank_id), name, float(principal), float(rate),
                     int(months), end_date, int(sort_index)))
            return cur.lastrowid
        from .money_crypto import encrypt_amount
        key = self._require_financial_key()
        cents = self._principal_to_cents(principal)
        try:
            conn.execute("BEGIN IMMEDIATE")
            deposit_id = self._next_table_id(conn, "vault_deposit")
            encrypted = encrypt_amount(key, "vault_deposit", deposit_id, "principal", cents)
            conn.execute(
                "INSERT INTO vault_deposit(id, bank_id, name, principal, "
                "rate, months, end_date, sort_index) VALUES (?,?,?,?,?,?,?,?)",
                (deposit_id, int(bank_id), name, encrypted, float(rate), int(months),
                 end_date, int(sort_index)))
            conn.commit()
            return deposit_id
        except Exception:
            conn.rollback()
            raise

    def update_vault_deposit(self, deposit_id, **fields):
        """改存单。只接受白名单里的列名，避免拼接出任意 SQL。"""
        allowed = ("bank_id", "name", "principal", "rate", "months",
                   "end_date", "sort_index")
        pairs = {k: v for k, v in fields.items() if k in allowed}
        if not pairs:
            return False
        if self._financial_encryption_enabled:
            key = self._require_financial_key()
            if "principal" in pairs:
                from .money_crypto import encrypt_amount
                cents = self._principal_to_cents(pairs.pop("principal"))
                pairs["principal"] = encrypt_amount(
                    key, "vault_deposit", deposit_id, "principal", cents)
        assignments = ", ".join(f"{k}=?" for k in pairs)
        with self.conn:
            cur = self.conn.execute(
                f"UPDATE vault_deposit SET {assignments} WHERE id=?",
                (*pairs.values(), deposit_id))
        return cur.rowcount > 0

    def delete_vault_deposit(self, deposit_id):
        self._require_financial_key()
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM vault_deposit WHERE id=?", (deposit_id,))
        return cur.rowcount > 0

    # ---------- 独立记账 ----------

    def add_ledger_entry(self, **record):
        from .ledger_tools import RECORD_FIELDS, _validate_record
        record = _validate_record(record)
        conn = self.conn
        try:
            conn.execute('BEGIN IMMEDIATE')
            if self._financial_encryption_enabled:
                from .money_crypto import encrypt_amount
                key = self._require_financial_key()
                entry_id = self._next_table_id(conn, "ledger_entry")
                stored = dict(record)
                stored["amount_cents"] = encrypt_amount(
                    key, "ledger_entry", entry_id, "amount_cents", record["amount_cents"])
                cur = conn.execute(
                    'INSERT INTO ledger_entry (id, ' + ', '.join(RECORD_FIELDS) + ') '
                    'VALUES (?, ' + ', '.join('?' for _ in RECORD_FIELDS) + ')',
                    (entry_id, *(stored[field] for field in RECORD_FIELDS)))
                entry_id = cur.lastrowid
            else:
                cur = conn.execute(
                    'INSERT INTO ledger_entry (' + ', '.join(RECORD_FIELDS) + ') '
                    'VALUES (' + ', '.join('?' for _ in RECORD_FIELDS) + ')',
                    tuple(record[field] for field in RECORD_FIELDS))
                entry_id = cur.lastrowid
            conn.commit()
            return entry_id
        except Exception:
            conn.rollback()
            raise

    def update_ledger_entry(self, entry_id, **record):
        from .ledger_tools import RECORD_FIELDS, _validate_record
        conn = self.conn
        try:
            conn.execute('BEGIN IMMEDIATE')
            original = self.get_ledger_entry(entry_id)
            if original is None:
                raise ValueError('记账记录不存在')
            merged = {field: original[field] for field in RECORD_FIELDS}
            merged.update(record)
            merged = _validate_record(merged)
            if self._financial_encryption_enabled:
                from .money_crypto import encrypt_amount
                key = self._require_financial_key()
                merged["amount_cents"] = encrypt_amount(
                    key, "ledger_entry", entry_id, "amount_cents", merged["amount_cents"])
                conn.execute(
                    'UPDATE ledger_entry SET ' + ', '.join(field + '=?' for field in RECORD_FIELDS)
                    + ' WHERE id=?', (*(merged[field] for field in RECORD_FIELDS), entry_id))
            else:
                conn.execute(
                    'UPDATE ledger_entry SET ' + ', '.join(field + '=?' for field in RECORD_FIELDS)
                    + ' WHERE id=?', (*[merged[field] for field in RECORD_FIELDS], entry_id))
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise

    def delete_ledger_entry(self, entry_id):
        self._require_financial_key()
        conn = self.conn
        try:
            conn.execute('BEGIN IMMEDIATE')
            cur = conn.execute('DELETE FROM ledger_entry WHERE id=?', (entry_id,))
            conn.commit()
            return cur.rowcount > 0
        except Exception:
            conn.rollback()
            raise

    def get_ledger_entry(self, id):
        self._require_financial_key()
        row = self.conn.execute('SELECT * FROM ledger_entry WHERE id=?', (id,)).fetchone()
        return self._decode_money_row(row, "ledger_entry", "amount_cents")

    def list_ledger_entries(self, start, end, kind=None, category=None, query=''):
        self._require_financial_key()
        from .ledger_tools import _date
        _date(start)
        _date(end)
        if start > end:
            raise ValueError('开始日期不能晚于结束日期')
        clauses = ['entry_date>=?', 'entry_date<=?']
        params = [start, end]
        for column, value in (('kind', kind), ('category', category)):
            if value is not None:
                clauses.append(column + '=?')
                params.append(value)
        if not isinstance(query, str):
            raise ValueError('搜索词须为文本')
        query = query.strip()
        if query:
            # instr 实现字面子串搜索，百分号及下划线不是通配符。
            clauses.append('(instr(lower(note),lower(?))>0 OR '
                           'instr(lower(category),lower(?))>0 OR '
                           'instr(lower(account),lower(?))>0)')
            params.extend([query] * 3)
        rows = self.conn.execute(
            'SELECT * FROM ledger_entry WHERE ' + ' AND '.join(clauses)
            + ' ORDER BY entry_date DESC, id DESC', params).fetchall()
        if self._financial_encryption_enabled:
            return [self._decode_money_row(
                row, "ledger_entry", "amount_cents") for row in rows]
        return rows

    def list_ledger_accounts(self):
        rows = self.conn.execute(
            "SELECT DISTINCT account AS name FROM ledger_entry ORDER BY name").fetchall()
        return list(dict.fromkeys(['现金', '银行卡'] + [row['name'] for row in rows]))

    def list_ledger_categories(self, kind=None):
        from .ledger_tools import DEFAULT_CATEGORIES
        if kind is not None and kind not in DEFAULT_CATEGORIES:
            raise ValueError('无效的记账类型')
        defaults = (DEFAULT_CATEGORIES[kind] if kind else
                    [category for values in DEFAULT_CATEGORIES.values() for category in values])
        rows = self.conn.execute(
            'SELECT DISTINCT category FROM ledger_entry'
            + (' WHERE kind=?' if kind is not None else '') + ' ORDER BY category',
            (kind,) if kind is not None else ()).fetchall()
        return list(dict.fromkeys(defaults + [row['category'] for row in rows]))

    def stats(self):
        rows = self.conn.execute(
            "SELECT category AS cat, "
            "COUNT(*) AS cnt, MIN(created_at) AS oldest, "
            "MAX(created_at) AS newest FROM clipboard GROUP BY cat"
        ).fetchall()
        pinned = self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM clipboard WHERE pinned=1").fetchone()["cnt"]
        size = sum(
            os.path.getsize(self.path + suffix)
            for suffix in ("", "-wal", "-shm")
            if os.path.exists(self.path + suffix)
        )
        return rows, size, pinned

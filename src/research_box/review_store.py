"""Local diagnostic storage. No persistent connections or writes to the ledger."""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import sqlite3
import stat

from .validation import Rejected, ensure

DB = "autocheck-review.local.sqlite3"
OLD = "autocheck-recent.local.json"
SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO meta VALUES('application','research-box-review');
CREATE TABLE attempts(n INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, stamp INTEGER, day TEXT,
 project TEXT, op TEXT, seq INTEGER, fingerprint TEXT, bypass INTEGER, missing INTEGER, summary TEXT NOT NULL);
CREATE INDEX latest ON attempts(bypass,stamp DESC,n DESC,missing);
CREATE INDEX scope ON attempts(project,op,day);
CREATE INDEX committed ON attempts(seq) WHERE bypass;
CREATE TABLE details(id TEXT PRIMARY KEY, body TEXT, size INTEGER);
CREATE INDEX bytes ON details(size);
CREATE TABLE versions(rule TEXT, version TEXT, text TEXT, PRIMARY KEY(rule,version));
CREATE TABLE hits(id TEXT, rule TEXT, version TEXT, issues TEXT, mark TEXT DEFAULT '',
 PRIMARY KEY(id,rule));
CREATE INDEX by_rule ON hits(rule,version,id);
CREATE TABLE daily(day TEXT, project TEXT, op TEXT, rule TEXT, version TEXT,
 participated INTEGER, triggered INTEGER, valid INTEGER DEFAULT 0, mistaken INTEGER DEFAULT 0,
 PRIMARY KEY(day,project,op,rule,version));
CREATE TABLE migrations(source TEXT PRIMARY KEY, amount INTEGER, old_limit TEXT, size INTEGER, modified INTEGER);
PRAGMA user_version=1;
"""
ERROR = "审查数据库不可用，记录可能不完整。请检查锁、磁盘、权限及版本，保留原文件。"


def encode(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"))


def version(text):
    return hashlib.sha256(text.encode()).hexdigest()


def safe(path):
    if path.is_symlink() or path.resolve() != path:
        raise ValueError
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or getattr(info,"st_file_attributes",0) & 0x400:
        raise ValueError
    return info


@contextmanager
def connect(base):
    path = base / DB
    for suffix in ("-journal","-shm","-wal"):
        safe(base / (DB+suffix))
    info = safe(path)
    db = sqlite3.connect(path,timeout=0.5,isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        v = db.execute("PRAGMA user_version").fetchone()[0]
        if v == 0:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("PRAGMA user_version").fetchone()[0]:
                if (info and info.st_size) or db.execute("SELECT 1 FROM sqlite_master").fetchone():
                    raise ValueError
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        db.execute(statement)
            db.commit()
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError
        if db.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view')").fetchone():
            raise ValueError
        if metadata(db,"application") != "research-box-review":
            raise ValueError
        yield db
    finally:
        db.close()


def metadata(db, key):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def migrate(db, base, decode):
    """The source is immutable after import. Parse one snapshot, then recheck under SQLite lock."""
    warning = "旧诊断文件异常或迁移未完成，修复后可重试。新诊断独立保存。"
    path = base / OLD
    try:
        info = safe(path)
        previous = db.execute("SELECT * FROM migrations").fetchone()
        if info is None:
            return "旧诊断快照已移走，已导入记录仍保留。" if previous else ""
        identity = (info.st_size,info.st_mtime_ns)
        if previous and (previous["size"],previous["modified"]) == identity:
            return ""
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if previous:
            return "" if digest == previous["source"] else "旧诊断已发生分叉，未重复导入。请保留两份数据并核对。"
        limit, rows = decode(raw)
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM migrations").fetchone():
            db.rollback()
            return migrate(db,base,decode)
        current = safe(path)
        if (current.st_size,current.st_mtime_ns) != identity:
            raise ValueError
        before = db.execute("SELECT count(*) FROM attempts").fetchone()[0]
        for row, rules, issues in reversed(rows):
            insert(db,row,rules,issues)
        if db.execute("SELECT count(*) FROM attempts").fetchone()[0] != before + len(rows):
            raise ValueError
        db.execute("INSERT INTO migrations VALUES(?,?,?,?,?)",(digest,len(rows),str(limit),*identity))
        db.commit()
        return ""
    except Exception:
        db.rollback()
        return warning


def write_detail(db, key, detail):
    body = encode(detail)
    db.execute("INSERT INTO details VALUES(?,?,?)", (key, body, len(body.encode())))


def insert(db,row,rules,issues):
    row = dict(row)
    detail = {k:row.pop(k) for k in ("messages","output","scopes") if k in row}
    when = datetime.fromisoformat(row["at"])
    scope = (when.date().isoformat(),row.get("project",""),row["op"])
    bypass = row["written"] and row["outcome"] in ("overridden","fallback")
    missing = row["verdict"] in ("allow","reject") and rules is None
    db.execute("""INSERT INTO attempts(id,stamp,day,project,op,seq,fingerprint,bypass,missing,summary)
                  VALUES(?,?,?,?,?,?,?,?,?,?)""",
               (row["id"],round(when.timestamp()*1000000),*scope,row.get("seq"),row.pop("fingerprint",None),bypass,missing,encode(row)))
    if detail:
        write_detail(db, row["id"], detail)
    for rule,ver,text in rules or [(r,"unknown",None) for r in issues]:
        db.execute("INSERT OR IGNORE INTO versions VALUES(?,?,?)",(rule,ver,text))
        db.execute("""INSERT INTO daily(day,project,op,rule,version,participated,triggered)
                      VALUES(?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET
                      participated=participated+excluded.participated,triggered=triggered+excluded.triggered""",
                   (*scope,rule,ver,int(rules is not None),int(rule in issues)))
        if rule in issues:
            db.execute("INSERT INTO hits(id,rule,version,issues) VALUES(?,?,?,?)",
                       (row["id"],rule,ver,encode(issues[rule])))


def feedback(db,req):
    values = ("","valid","mistaken")
    ensure(set(req)=={"id","rule","mark","previous"} and req["mark"] in values and req["previous"] in values,
           "INVALID_FIELD","请提供标记和原值")
    db.execute("BEGIN IMMEDIATE")
    hit = db.execute("""SELECT day,project,op,rule,version,mark FROM hits JOIN attempts USING(id)
                        WHERE id=? AND rule=?""",(req["id"],req["rule"])).fetchone()
    ensure(hit,"UNKNOWN_REF","找不到此规则命中")
    old,new = hit["mark"],req["mark"]
    if old != new:
        ensure(old == req["previous"],"REV_CONFLICT","标记已变化，请刷新案例")
        db.execute("UPDATE hits SET mark=? WHERE id=? AND rule=?",(new,req["id"],req["rule"]))
        db.execute("""UPDATE daily SET valid=valid+?, mistaken=mistaken+?
                      WHERE day=? AND project=? AND op=? AND rule=? AND version=?""",
                   ((new=="valid")-(old=="valid"),(new=="mistaken")-(old=="mistaken"),*hit[:5]))
    db.commit()
    return dict(mark=new)

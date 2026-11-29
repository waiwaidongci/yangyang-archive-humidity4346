from uuid import uuid4

from psycopg.types.json import Jsonb


SUMMARY = "id, name, checksum, row_count, created_at, lineage_id, version"


def insert(conn, name, checksum, rows, actor_id):
    dataset_id = uuid4()
    created = conn.execute(
        f"INSERT INTO datasets(id,name,checksum,rows,row_count,created_by,lineage_id,version) "
        f"VALUES (%s,%s,%s,%s,%s,%s,%s,1) ON CONFLICT(name) DO NOTHING RETURNING {SUMMARY}",
        (dataset_id, name, checksum, Jsonb(rows), len(rows), actor_id, dataset_id),
    ).fetchone()
    if created:
        return created, True
    return conn.execute(f"SELECT {SUMMARY} FROM datasets WHERE name=%s", (name,)).fetchone(), False


def append_version(conn, lineage_id, name, checksum, rows, actor_id):
    """Add the next dataset version to an existing lineage, reusing or creating it."""
    existing = conn.execute(
        f"SELECT {SUMMARY} FROM datasets WHERE name=%s", (name,),
    ).fetchone()
    if existing is not None:
        return existing, False
    return conn.execute(
        f"""INSERT INTO datasets(id,name,checksum,rows,row_count,created_by,lineage_id,version)
        VALUES (%s,%s,%s,%s,%s,%s,%s,
            (SELECT COALESCE(max(version),0)+1 FROM datasets WHERE lineage_id=%s))
        RETURNING {SUMMARY}""",
        (uuid4(), name, checksum, Jsonb(rows), len(rows), actor_id, lineage_id, lineage_id),
    ).fetchone(), True


def retrieve(conn, dataset_id, lock=False):
    statement = "SELECT * FROM datasets WHERE id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (dataset_id,)).fetchone()


def by_name(conn, name):
    return conn.execute(f"SELECT {SUMMARY} FROM datasets WHERE name=%s", (name,)).fetchone()


def latest(conn, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM datasets ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()


def lineage(conn, lineage_id):
    return conn.execute(
        f"SELECT {SUMMARY} FROM datasets WHERE lineage_id=%s ORDER BY version",
        (lineage_id,),
    ).fetchall()


import psycopg2
import psycopg2.extras

PG_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "restaurante",
    "user": "postgres",
    "password": "pass"
}

def get_connection():
    return psycopg2.connect(**PG_CONFIG)

def fetch_one(query, params=None):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    cur.execute(query, params or ())
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row

def fetch_all(query, params=None):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    cur.execute(query, params or ())
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows

def execute(query, params=None):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(query, params or ())
    conn.commit()
    cur.close()
    conn.close()

def execute_returning(query, params=None):
    conn = get_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    cur.execute(query, params or ())
    row = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()
    return row
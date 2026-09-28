import psycopg

CONNECT_TIMEOUT_S = 5  # explicit: an unreachable host must fail, not hang (seen on Windows)


def connect(database_url: str, *, autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(database_url, autocommit=autocommit, connect_timeout=CONNECT_TIMEOUT_S)

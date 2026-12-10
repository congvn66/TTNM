"""Optional PostgreSQL timing instrumentation; imported only on DB use."""

import psycopg
from report_qa.infrastructure.observability import measure


class ObservedCursor(psycopg.Cursor):
    def execute(self, query, params=None, *, prepare=None, binary=None):
        with measure("sql"):
            return super().execute(query, params, prepare=prepare, binary=binary)

    def executemany(self, query, params_seq, *, returning=False):
        with measure("sql"):
            return super().executemany(query, params_seq, returning=returning)


class ObservedConnection(psycopg.Connection):
    def commit(self):
        with measure("db_commit"):
            return super().commit()

    def rollback(self):
        with measure("db_rollback"):
            return super().rollback()

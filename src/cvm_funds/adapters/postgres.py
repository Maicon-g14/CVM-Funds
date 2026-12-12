import psycopg

from cvm_funds.settings import DatabaseSettings


class Postgres:
    def __init__(self, config: DatabaseSettings) -> None:
        self.config = config

    def connect(self) -> psycopg.Connection:
        return psycopg.connect(
            host=self.config.host,
            port=self.config.port,
            dbname=self.config.name,
            user=self.config.user,
            password=self.config.password.get_secret_value(),
            connect_timeout=10,
        )

    def fetch_all(self, query: str, params: tuple | None = None):
        with self.connect() as conn:
            return conn.execute(query, params).fetchall()
    
    def fetch_one(self, query: str, params: tuple | None = None):
        with self.connect() as conn:
            return conn.execute(query, params).fetchone()

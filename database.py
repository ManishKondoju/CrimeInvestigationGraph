from neo4j import GraphDatabase
from neo4j.exceptions import ServiceUnavailable, SessionExpired, TransientError
import config


class Database:
    """Neo4j connection with recovery.

    The driver used to be built once in __init__ and never rebuilt. That is
    fine for a script, but the API holds this object as a process-global
    singleton: when the Aura instance paused, the driver lost its routing
    table and every later query failed with "Unable to retrieve routing
    information" - permanently, even once the database came back, because
    nothing ever reconnected. Only a redeploy fixed it.

    query() now treats those failures as recoverable: it rebuilds the driver
    and retries once, so an instance waking up heals itself.
    """

    # Failures that mean "the connection is stale", not "the query is wrong".
    _RECOVERABLE = (ServiceUnavailable, SessionExpired, TransientError)

    def __init__(self):
        self.driver = None
        self._connect()

    def _connect(self):
        if self.driver is not None:
            try:
                self.driver.close()
            except Exception:
                pass            # already broken; closing is best-effort
        self.driver = GraphDatabase.driver(
            config.NEO4J_URI,
            auth=(config.NEO4J_USER, config.NEO4J_PASSWORD),
            # Don't hand out connections that died while the instance slept.
            connection_acquisition_timeout=30,
            max_connection_lifetime=300,
            liveness_check_timeout=30,
        )

    def close(self):
        if self.driver is not None:
            self.driver.close()

    def query(self, cypher, params=None):
        try:
            return self._run(cypher, params)
        except self._RECOVERABLE as e:
            print(f"⚠️  Neo4j connection stale ({type(e).__name__}); reconnecting")
            self._connect()
            return self._run(cypher, params)   # a second failure is real

    def _run(self, cypher, params=None):
        with self.driver.session() as session:
            result = session.run(cypher, params or {})
            return [dict(record) for record in result]

    def clear_all(self):
        self.query("MATCH (n) DETACH DELETE n")
        print("🗑️  Database cleared")

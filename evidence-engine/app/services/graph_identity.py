"""Indexed, case-scoped identity lookup across supported entity categories."""
from app.ontology import load_ontology

ENTITY_LABELS = tuple(load_ontology().categories)
# Match all supported categories: an investigator may have changed a node's
# category since extraction. Label-specific property indexes remain usable.
ENTITY_LABEL_EXPRESSION = '|'.join('`' + label.replace('`', '``') + '`' for label in ENTITY_LABELS)


MARK_LOCKS = ('MATCH (n:IngestionCaseWriteLock) WHERE coalesce(n.system_node, false) <> true '
              'SET n.system_node = true')


async def ensure_identity_indexes():
    from app.services.neo4j_client import execute_schema
    await execute_schema('CREATE CONSTRAINT ingestion_case_write_lock IF NOT EXISTS FOR (n:IngestionCaseWriteLock) REQUIRE n.case_id IS UNIQUE')
    # Locks written before every lock write marked one a system node (30 on live, 19 Dec) showed in the Graph.
    try:
        from app.services.neo4j_client import execute_write
        await execute_write(MARK_LOCKS)
    except Exception:  # noqa: BLE001 - a lock left unmarked is hidden by the backend's filter; never stop a batch
        import logging
        logging.getLogger(__name__).exception('case write locks not marked as system nodes')
    for label in ENTITY_LABELS:
        escaped = '`' + label.replace('`', '``') + '`'
        await execute_schema(f'CREATE INDEX IF NOT EXISTS FOR (n:{escaped}) ON (n.case_id, n.id)')

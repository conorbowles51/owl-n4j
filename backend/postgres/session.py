from collections.abc import Generator
from contextlib import contextmanager
import logging
import os
import sys
import threading
import time
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import QueuePool

from config import DATABASE_URL

logger = logging.getLogger(__name__)

# Lazy initialization - engine and sessionmaker created on first use
_engine = None
_SessionLocal = None
# Web workers only: background work (lifespan loops, background sessions) has its own small pool, so it can never
# take the connections a person's request waits for. Other processes use the one engine.
_background_engine = None
_BackgroundSessionLocal = None

# A wait for a pooled connection at least this long is logged with the process role, so pool exhaustion is
# visible before it becomes a 30 s timeout.
POOL_WAIT_LOG_SECONDS = 1.0


def process_role(argv=None, environ=None):
    """What this process is, for Postgres's application_name: LOUPE_DB_ROLE when set, else the entry point
    (``web`` for uvicorn, ``prepare`` for the release prepare, else the script or module name)."""
    environ = os.environ if environ is None else environ
    if environ.get('LOUPE_DB_ROLE'):
        return environ['LOUPE_DB_ROLE']
    argv = sys.argv if argv is None else argv
    name = os.path.basename(argv[0] if argv else '') or 'python'
    name = name[:-3] if name.endswith('.py') else name
    if name in ('uvicorn', 'gunicorn'):
        return 'web'
    if name == 'view_warmup' and any(flag in argv[1:] for flag in ('--prepare', '--prepare-share')):
        return 'prepare'
    return name


def application_name(argv=None, environ=None, pid=None):
    """``loupe-<role>-<pid>``, within Postgres's 63-byte limit."""
    return ('loupe-%s-%d' % (process_role(argv, environ), os.getpid() if pid is None else pid))[:63]


def _note_pool_wait(seconds, pool):
    """Hands the wait to the request timing (when it records pool waits) and logs a long one."""
    try:
        from services import request_speed
        note = getattr(request_speed, 'note_pool_wait', None)
        if note is not None:
            note(seconds)
    except Exception:
        pass
    if seconds >= POOL_WAIT_LOG_SECONDS:
        logger.warning('Postgres pool wait %.2f s in %s (%s)', seconds, application_name(), pool.status())


class TimedQueuePool(QueuePool):
    """QueuePool that measures how long each checkout waited for a free connection: once per checkout (QueuePool
    retries call _do_get again), and without the time spent opening a new connection."""

    _timing = threading.local()

    def _do_get(self):
        timing = self._timing
        if getattr(timing, 'depth', 0):
            return super()._do_get()
        timing.depth, timing.connecting = 1, 0.0
        started = time.perf_counter()
        try:
            return super()._do_get()
        finally:
            timing.depth = 0
            _note_pool_wait(max(0.0, time.perf_counter() - started - timing.connecting), self)

    def _create_connection(self):
        started = time.perf_counter()
        try:
            return super()._create_connection()
        finally:
            timing = self._timing
            if getattr(timing, 'depth', 0):
                timing.connecting += time.perf_counter() - started


def pool_options(environ=None, prefix='POSTGRES', defaults=(5, 10, 30)):
    """Pool size, overflow and wait timeout from <prefix>_POOL_SIZE / _MAX_OVERFLOW / _POOL_TIMEOUT; the request
    pool's defaults are SQLAlchemy's own (5, 10, 30 s)."""
    environ = os.environ if environ is None else environ

    def read(suffix, kind, default):
        # A value that is not a number (or is negative) keeps the default and says so, instead of failing every
        # request at its first database use.
        raw = environ.get(prefix + suffix)
        if raw is None or not str(raw).strip():
            return kind(default)
        try:
            value = kind(str(raw).strip())
        except ValueError:
            value = None
        if value is None or value < 0:
            logger.warning('%s%s=%r is not a usable number; using the default %s', prefix, suffix, raw, default)
            return kind(default)
        return value

    return dict(pool_size=read('_POOL_SIZE', int, defaults[0]),
                max_overflow=read('_MAX_OVERFLOW', int, defaults[1]),
                pool_timeout=read('_POOL_TIMEOUT', float, defaults[2]))


# The web worker's background pool: 2 kept + 6 more when busy (POSTGRES_BACKGROUND_*).
BACKGROUND_POOL_DEFAULTS = (2, 6, 30)

# A background session left idle inside a transaction this long is ended by Postgres (its work rolls back and
# the next use of the connection fails and is replaced). 1 Nov: one sat idle in transaction 2 h 28 min holding
# row locks and stalled document processing and two releases; the longest lock wait in the 43 h of Postgres logs
# before it was 99 s. POSTGRES_BACKGROUND_IDLE_IN_TRANSACTION_SECONDS changes it; 0 turns it off.
BACKGROUND_IDLE_IN_TRANSACTION_SECONDS = 600


def idle_in_transaction_option(environ=None, prefix='POSTGRES_BACKGROUND',
                               default=BACKGROUND_IDLE_IN_TRANSACTION_SECONDS):
    """The libpq ``options`` value that sets idle_in_transaction_session_timeout, or None when it is off."""
    environ = os.environ if environ is None else environ
    raw = environ.get(prefix + '_IDLE_IN_TRANSACTION_SECONDS')
    seconds = default
    if raw is not None and str(raw).strip():
        try:
            seconds = float(str(raw).strip())
        except ValueError:
            seconds = -1
        if seconds < 0:
            logger.warning('%s_IDLE_IN_TRANSACTION_SECONDS=%r is not a usable number; using the default %s',
                           prefix, raw, default)
            seconds = default
    milliseconds = int(seconds * 1000)
    return '-c idle_in_transaction_session_timeout=%d' % milliseconds if milliseconds > 0 else None


# How long opening a Postgres connection may take. Opening one takes 13-70 ms (2 Nov, 20 in a row); a database that
# is down refuses at once. The limit only has to outlast the moments the web worker itself stalls: on 1 Nov every one
# of its 9 connect timeouts (2 s limit) fell inside an event-loop stall of 2.2-5.1 s in the same worker, Postgres
# waiting on a client that had not sent its next message. POSTGRES_CONNECT_TIMEOUT changes it.
CONNECT_TIMEOUT_SECONDS = 10


def connect_timeout(environ=None, default=CONNECT_TIMEOUT_SECONDS):
    """Whole seconds for libpq's connect_timeout (libpq treats anything under 2 as 2); an unusable value keeps the
    default and is logged."""
    environ = os.environ if environ is None else environ
    raw = environ.get('POSTGRES_CONNECT_TIMEOUT')
    if raw is None or not str(raw).strip():
        return default
    try:
        seconds = int(str(raw).strip())
    except ValueError:
        seconds = 0
    if seconds < 2:
        logger.warning('POSTGRES_CONNECT_TIMEOUT=%r is not a usable number of seconds; using the default %s',
                       raw, default)
        return default
    return seconds


def _database_url():
    if DATABASE_URL is None:
        raise RuntimeError(
            "DATABASE_URL is not set. Please configure it in your .env file. "
            "Example: DATABASE_URL=postgresql+psycopg://user:password@localhost/dbname"
        )
    # Convert postgresql:// to postgresql+psycopg:// for psycopg3 compatibility
    db_url = DATABASE_URL
    if db_url.startswith("postgresql://") and "+psycopg" not in db_url:
        db_url = db_url.replace("postgresql://", "postgresql+psycopg://", 1)
    elif db_url.startswith("postgres://") and "+psycopg" not in db_url:
        db_url = db_url.replace("postgres://", "postgresql+psycopg://", 1)
    return db_url


def _new_engine(db_url, role_suffix='', prefix='POSTGRES', defaults=(5, 10, 30)):
    connect_args = {}
    pool_args = {}
    if db_url.startswith("postgresql+psycopg://"):
        connect_args["connect_timeout"] = connect_timeout()
        name = application_name()
        if role_suffix:
            role, _, pid = name.rpartition('-')
            name = ('%s%s-%s' % (role, role_suffix, pid))[:63]
        connect_args["application_name"] = name
        if role_suffix == '-bg':
            option = idle_in_transaction_option()
            if option:
                connect_args["options"] = option
        pool_args = dict(poolclass=TimedQueuePool, **pool_options(prefix=prefix, defaults=defaults))
    return create_engine(
        db_url,
        pool_pre_ping=True,
        connect_args=connect_args,
        **pool_args,
    )


# Guards the first build of each engine/sessionmaker: without it, threads arriving together each build an engine
# and all but one leak their pool's connections until exit.
_build_lock = threading.RLock()


def _get_engine():
    """Get or create the database engine."""
    global _engine
    if _engine is None:
        with _build_lock:
            if _engine is None:
                engine = _new_engine(_database_url())
                # a request's connections, so its statement stops when its client has gone (services.request_cancel)
                from services.request_cancel import watch_engine
                watch_engine(engine)
                _engine = engine
    return _engine


def _get_session_local():
    """Get or create the sessionmaker."""
    global _SessionLocal
    if _SessionLocal is None:
        with _build_lock:
            if _SessionLocal is None:
                engine = _get_engine()
                _SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return _SessionLocal


def _get_background_session_local():
    """The sessionmaker for background work: in a web worker on Postgres, its own pool; elsewhere the one
    sessionmaker (so a process has one pool, and tests that replace _get_session_local are followed)."""
    global _background_engine, _BackgroundSessionLocal
    if process_role() != 'web' or not _database_url().startswith('postgresql+psycopg://'):
        return _get_session_local()
    if _BackgroundSessionLocal is None:
        with _build_lock:
            if _BackgroundSessionLocal is None:
                _background_engine = _new_engine(_database_url(), '-bg', 'POSTGRES_BACKGROUND',
                                                 BACKGROUND_POOL_DEFAULTS)
                _BackgroundSessionLocal = sessionmaker(bind=_background_engine, autoflush=False, autocommit=False)
    return _BackgroundSessionLocal


def _get_background_engine():
    """The engine behind _get_background_session_local (for work that needs a connection of its own)."""
    if process_role() != 'web' or not _database_url().startswith('postgresql+psycopg://'):
        return _get_engine()
    _get_background_session_local()
    return _background_engine


def get_db() -> Generator[Session, None, None]:
    """Get a database session."""
    SessionLocal = _get_session_local()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def get_background_session() -> Generator[Session, None, None]:
    """Get a database session for use in background threads outside the request lifecycle."""
    SessionLocal = _get_background_session_local()
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

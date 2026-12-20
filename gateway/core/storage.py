"""SQLite persistence for PuzzleNet B4; each operation owns its connection."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def utcnow():
    return datetime.now(timezone.utc).isoformat()


class Storage:
    def __init__(self, db_path):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.init()

    @contextmanager
    def connect(self):
        """Yield a transactional connection and ALWAYS close it, including on Windows."""
        conn = sqlite3.connect(self.db_path, timeout=10)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA busy_timeout=10000')
            with conn:  # commit on success, rollback on exception
                yield conn
        finally:
            conn.close()

    def init(self):
        with self.lock, self.connect() as conn:
            conn.executescript('''
            CREATE TABLE IF NOT EXISTS sessions (
              session_id TEXT PRIMARY KEY,
              difficulty INTEGER,
              state TEXT NOT NULL,
              started_at_utc TEXT,
              finished_at_utc TEXT,
              last_event_at_utc TEXT
            );
            CREATE TABLE IF NOT EXISTS events (
              event_id TEXT PRIMARY KEY,
              session_id TEXT,
              src TEXT NOT NULL,
              type TEXT NOT NULL,
              seq INTEGER NOT NULL,
              t_ms INTEGER,
              received_at_utc TEXT NOT NULL,
              data_json TEXT NOT NULL,
              raw_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_events_session ON events(session_id);
            CREATE INDEX IF NOT EXISTS ix_events_time ON events(received_at_utc);
            CREATE TABLE IF NOT EXISTS commands (
              command_id TEXT PRIMARY KEY,
              type TEXT NOT NULL,
              request_json TEXT NOT NULL,
              status TEXT NOT NULL,
              requested_at_utc TEXT NOT NULL,
              completed_at_utc TEXT,
              result_json TEXT
            );
            ''')

    def save_event(self, msg):
        """Commit event before ACK; return True for insert, False for duplicate."""
        required = ('event_id', 'src', 'type', 'seq')
        if (msg.get('v') != 1 or any(k not in msg for k in required)):
            raise ValueError('invalid event schema')
        if not isinstance(msg['event_id'], str) or not msg['event_id']:
            raise ValueError('invalid event_id')
        if not isinstance(msg['seq'], int) or isinstance(msg['seq'], bool):
            raise ValueError('invalid seq')
        timestamp = utcnow()
        data = msg.get('data', {})
        if not isinstance(data, dict):
            raise ValueError('invalid event data')
        with self.lock, self.connect() as conn:
            with conn:
                existing = conn.execute('SELECT raw_json FROM events WHERE event_id=?', (msg['event_id'],)).fetchone()
                if existing is not None and json.loads(existing['raw_json']) != msg:
                    raise ValueError('event_id collision: same ID, different payload (board may have rebooted)')
                cursor = conn.execute('''
                  INSERT OR IGNORE INTO events
                  (event_id,session_id,src,type,seq,t_ms,received_at_utc,data_json,raw_json)
                  VALUES (?,?,?,?,?,?,?,?,?)
                ''', (msg['event_id'], msg.get('session_id'), msg['src'], msg['type'], msg['seq'],
                      msg.get('t_ms'), timestamp, json.dumps(data, ensure_ascii=False),
                      json.dumps(msg, ensure_ascii=False)))
                inserted = cursor.rowcount == 1
                if inserted and msg.get('session_id'):
                    state = data.get('state')
                    if state:
                        sid = msg['session_id']
                        conn.execute('''
                        INSERT INTO sessions(session_id,difficulty,state,started_at_utc,finished_at_utc,last_event_at_utc)
                        VALUES (?,?,?,?,?,?)
                        ON CONFLICT(session_id) DO UPDATE SET
                            difficulty=COALESCE(sessions.difficulty,excluded.difficulty),
                            state=CASE WHEN excluded.state='IDLE' AND sessions.state IN ('COMPLETED','FAILED')
                                       THEN sessions.state ELSE excluded.state END,
                            finished_at_utc=COALESCE(excluded.finished_at_utc,sessions.finished_at_utc),
                            last_event_at_utc=excluded.last_event_at_utc
                        ''', (sid, data.get('difficulty'), state, timestamp if state == 'SHOWING' else None,
                              timestamp if state in ('COMPLETED', 'FAILED') else None, timestamp))
        return inserted

    def create_command(self, cmd):
        with self.lock, self.connect() as conn:
            with conn:
                conn.execute('''INSERT INTO commands
                (command_id,type,request_json,status,requested_at_utc)
                VALUES(?,?,?,?,?)''', (cmd['command_id'],cmd['type'],json.dumps(cmd,ensure_ascii=False),'PENDING',utcnow()))

    def update_command(self, cmd_id, status, result=None):
        with self.lock, self.connect() as conn:
            with conn:
                conn.execute('''UPDATE commands SET status=?,completed_at_utc=?,result_json=? WHERE command_id=?''',
                             (status, utcnow(), json.dumps(result,ensure_ascii=False) if result is not None else None, cmd_id))

    def update_session_difficulty(self, sid, difficulty):
        if not sid or difficulty is None:
            return
        with self.lock, self.connect() as conn:
            with conn:
                conn.execute('UPDATE sessions SET difficulty=? WHERE session_id=?', (difficulty,sid))

    def list_events(self, limit=100, session_id=None, event_type=None):
        filters=[]; args=[]
        if session_id:
            filters.append('session_id=?'); args.append(session_id)
        if event_type:
            filters.append('type=?'); args.append(event_type)
        sql='SELECT * FROM events'
        if filters: sql+=' WHERE '+' AND '.join(filters)
        sql+=' ORDER BY received_at_utc DESC, rowid DESC LIMIT ?'
        args.append(limit)
        with self.lock, self.connect() as conn:
            rows = [dict(r) for r in conn.execute(sql,args)]
        for row in rows:
            row['data']=json.loads(row.pop('data_json'))
            row.pop('raw_json')
        return rows

    def list_sessions(self, limit=100):
        with self.lock, self.connect() as conn:
            return [dict(r) for r in conn.execute('SELECT * FROM sessions ORDER BY last_event_at_utc DESC LIMIT ?', (limit,))]

    def list_commands(self, limit=50):
        with self.lock, self.connect() as conn:
            rows=[dict(r) for r in conn.execute('SELECT * FROM commands ORDER BY requested_at_utc DESC LIMIT ?', (limit,))]
        for row in rows:
            row['request']=json.loads(row.pop('request_json'))
            row['result']=json.loads(row['result_json']) if row['result_json'] else None
            row.pop('result_json')
        return rows

    def get_command(self, cmd_id):
        with self.lock, self.connect() as conn:
            row=conn.execute('SELECT * FROM commands WHERE command_id=?',(cmd_id,)).fetchone()
        if not row: return None
        result=dict(row)
        result['request']=json.loads(result.pop('request_json'))
        result['result']=json.loads(result['result_json']) if result['result_json'] else None
        result.pop('result_json')
        return result

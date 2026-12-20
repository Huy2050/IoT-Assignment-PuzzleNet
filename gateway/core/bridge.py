"""Single-owner Serial Bridge; ACK only AFTER SQLite commit."""
import json
import logging
import queue
import threading
import uuid

import serial

log = logging.getLogger('puzzlenet.bridge')


class SerialLineReader:
    """Keep an incomplete JSON Lines frame across serial read timeouts."""

    def __init__(self, port, max_bytes=4096):
        self.port = port
        self.max_bytes = max_bytes
        self.pending = bytearray()
        self.discarding = False

    def read(self):
        fragment = self.port.readline(self.max_bytes + 1)
        if not fragment:
            return None
        complete = fragment.endswith(b'\n')
        if self.discarding:
            self.discarding = not complete
            return None
        if len(self.pending) + len(fragment) > self.max_bytes:
            self.pending.clear()
            self.discarding = not complete
            log.warning('Discarded oversized serial frame')
            return None
        self.pending.extend(fragment)
        if not complete:
            return None
        line = bytes(self.pending)
        self.pending.clear()
        return line


class SerialBridge:
    def __init__(self, storage, port='COM3', baud=115200, *, probe_on_connect=True, quiet_control_lines=False):
        self.storage=storage
        self.port=port
        self.baud=baud
        self.probe_on_connect = probe_on_connect
        self.quiet_control_lines = quiet_control_lines
        self.stop=threading.Event()
        self.thread=None
        self.outgoing=queue.Queue()
        self.responses={}
        self.response_lock=threading.Lock()
        self.connected=False
        self.last_event=None
        self.last_state='UNKNOWN'
        self.last_session_id=''
        self.last_error=None
        self.snapshot = {}

    def start(self):
        if self.thread and self.thread.is_alive(): return
        self.stop.clear()
        self.thread=threading.Thread(target=self._run, name='puzzlenet-serial',daemon=True)
        self.thread.start()

    def shutdown(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)

    def queue_command(self, cmd, reply_waiter):
        with self.response_lock:
            self.responses[cmd['command_id']]=reply_waiter
        self.outgoing.put(cmd)

    def discard_waiter(self, cmd_id):
        with self.response_lock:
            self.responses.pop(cmd_id,None)

    def status(self):
        return {'serial_connected':self.connected,'port':self.port,'baud':self.baud,
                'state':self.last_state,'session_id':self.last_session_id,
                'last_event':self.last_event,'last_error':self.last_error,
                **self.snapshot, 'node_b_online':self.connected,
                'node_a_online': self.snapshot.get('node_a_online') if self.connected else None}

    def _update_snapshot(self, data):
        for key in ("wifi_mac", "node_a_online", "difficulty", "configured_difficulty", "round", "seq_len", "retries_left", "step_a", "step_b", "wrong_a", "wrong_b"):
            if key in data:
                self.snapshot[key] = data[key]

    def _write(self, ser, msg):
        payload=(json.dumps(msg,separators=(',',':'),ensure_ascii=False)+'\n').encode('utf-8')
        ser.write(payload)
        log.info('TX %s',payload.decode().strip())

    def _on_message(self, ser, msg):
        typ=msg.get('type')
        if typ=='COMMAND_RESULT':
            cmd_id=msg.get('command_id','')
            if not cmd_id:return
            accepted=msg.get('data',{}).get('accepted',False)
            self.storage.update_command(cmd_id,'ACCEPTED' if accepted else 'REJECTED',msg)
            self._update_snapshot(msg.get('data', {}))
            state=msg.get('data',{}).get('state')
            if state:self.last_state=state
            sid=msg.get('data',{}).get('session_id')
            if sid is not None:self.last_session_id=sid
            with self.response_lock:
                waiter=self.responses.pop(cmd_id,None)
            if waiter:
                waiter.put(msg)
            return
        if typ=='DEBUG_ANSWER':
            # Test only; never save secret sequence to telemetry/event table.
            cmd_id=msg.get('command_id','')
            with self.response_lock:
                waiter=self.responses.get(cmd_id)
            if waiter:
                waiter.put(msg)
            return
        if 'event_id' in msg:
            # No ACK on malformed event or SQLite failure: board will retry.
            inserted=self.storage.save_event(msg)
            if inserted:
                self.last_event=msg.get('event_id')
                data=msg.get('data',{})
                self._update_snapshot(data)
                if data.get("state"): self.last_state=data["state"]
                if "session_id" in msg:
                    self.last_session_id = "" if data.get("state") == "IDLE" else msg["session_id"]
            self._write(ser,{'v':1,'type':'EVENT_ACK','event_id':msg['event_id']})
            log.info('%s event %s', 'inserted' if inserted else 'duplicate ACK',msg['event_id'])

    def _on_invalid_line(self, raw, error):
        log.warning(
            'Invalid serial JSON (%d bytes, %s): head=%r tail=%r',
            len(raw), error, raw[:120], raw[-120:],
        )

    def _serial_port(self):
        if not self.quiet_control_lines:
            return serial.Serial(self.port, self.baud, timeout=.1, write_timeout=2)
        port = serial.Serial(port=None, baudrate=self.baud, timeout=.1, write_timeout=2)
        port.dtr = False
        port.rts = False
        port.port = self.port
        port.open()
        return port

    def _run(self):
        while not self.stop.is_set():
            try:
                with self._serial_port() as ser:
                    reader = SerialLineReader(ser)
                    # Give the host's USB CDC port time to settle before sending commands.
                    if self.stop.wait(1):
                        return
                    self.last_error=None
                    if self.probe_on_connect:
                        self._write(ser, {"v": 1, "command_id": str(uuid.uuid4()), "type": "STATUS", "data": {}})
                    self.connected=True
                    log.info('Serial connected: %s', self.port)
                    while not self.stop.is_set():
                        # Process queued commands, owned by this same thread.
                        try:
                            cmd=self.outgoing.get_nowait()
                        except queue.Empty:
                            cmd=None
                        if cmd:
                            with self.response_lock:
                                active = cmd["command_id"] in self.responses
                            if active:
                                self._write(ser,cmd)
                        raw = reader.read()
                        if not raw or not raw.strip():
                            continue
                        try:
                            msg=json.loads(raw.decode('utf-8'))
                            if not isinstance(msg,dict):continue
                        except (UnicodeDecodeError,json.JSONDecodeError) as exc:
                            self._on_invalid_line(raw, exc)
                            continue
                        try:
                            self._on_message(ser,msg)
                        except (ValueError,KeyError) as exc:
                            log.error('Reject invalid event: %s',exc)
                        # Database exceptions are not swallowed: reconnect, no premature ACK.
            except (serial.SerialException,OSError,serial.SerialTimeoutException) as exc:
                self.last_error=str(exc)
                log.warning('Serial unavailable: %s',exc)
            except Exception as exc:
                self.last_error=str(exc)
                log.exception('Serial loop failed; will retry')
            finally:
                self.connected=False
            if not self.stop.is_set():self.stop.wait(2)

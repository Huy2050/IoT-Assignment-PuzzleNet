"""PuzzleNet B5 hardware checks. Run with the existing B4 virtual environment."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import queue
import sys
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import uuid

now = time.monotonic


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def packet(kind, **data):
    return dict(v=1, command_id=str(uuid.uuid4()), type=kind, data=data)


def result(reply, state, sid=None):
    data = reply['data']
    check(reply['type'] == 'COMMAND_RESULT' and data['accepted'] is True
          and data['state'] == state and data['step_b'] == 0,
          f'Unexpected reply: {reply}')
    if sid is not None:
        check(data['session_id'] == sid, f'Session changed: {reply}')
    return data['session_id']


def delta(event, anchor):
    return ((event['t_ms'] - anchor['t_ms']) % 2**32) / 1000


def wrong(rows):
    matches = [r for r in rows if r['type'] == 'B_WRONG']
    check(len(matches) <= 1, 'Multiple B_WRONG events')
    if matches:
        r = matches[0]
        check(r['data'].get('value') == 0 and r['data']['step_b'] == 0
              and r['data']['state'] == 'B_ACTIVE', f'Unexpected B_WRONG: {r}')
        return r


def active(send):
    result(send('STATUS'), 'IDLE', '')
    result(send('RESET'), 'IDLE', '')
    sid = result(send('START', difficulty=3), 'SHOWING')
    check(sid, 'Missing session_id')
    result(send('SHOW_DONE'), 'A_INPUT', sid)
    lo = now()
    result(send('A_SOLVED'), 'B_ACTIVE', sid)
    return sid, lo, now()


def anchor_event(rows):
    anchors = [r for r in rows if r['type'] == 'A_SOLVED']
    check(len(anchors) == 1, 'Missing or repeated A_SOLVED anchor')
    return anchors[0]


def http_timer(args, log):
    def api(path, body=None):
        request = Request(args.url.rstrip('/') + '/api/' + path,
                          data=None if body is None else json.dumps(body).encode(),
                          headers={'Content-Type': 'application/json'})
        with urlopen(request, timeout=8) as response:
            return json.load(response)

    def send(kind, **data):
        log('request', dict(type=kind, data=data))
        reply = api('commands', dict(type=kind, data=data))
        log('response', reply)
        return reply['response']

    check(api('health')['serial_connected'], 'Gateway offline')
    sid, a0, a1 = active(send)
    path = 'events?' + urlencode(dict(session_id=sid, limit=100))
    anchor = anchor_event(api(path))
    k0 = now()
    result(send('KNOB', value=0), 'B_ACTIVE', sid)
    k1 = now()
    time.sleep(1)
    p0 = now()
    result(send('PAUSE'), 'PAUSED', sid)
    p1 = now()
    while now() < p1 + 5:
        check(not wrong(api(path)), 'B_WRONG during PAUSE')
        time.sleep(.08)
    r0 = now()
    result(send('RESUME'), 'B_ACTIVE', sid)
    r1 = now()
    check(max(a1-a0, k1-k0, p1-p0, r1-r0) <= .25, 'Timing inconclusive: slow HTTP')
    event = None
    while now() < r1 + 5 and not event:
        event = wrong(api(path))
        if not event:
            time.sleep(.05)
    check(event, 'Timed out waiting for B_WRONG')
    # Anchor board time to the interval of the A_SOLVED request.
    d = delta(event, anchor)
    low = a0 + d - r1
    high = a1 + d - r0
    active_low = low + p0 - k1
    active_high = high + p1 - k0
    log('timing', dict(anchor=anchor, event=event, paused_min=r0-p1,
                       post_resume_s=[low, high], active_s=[active_low, active_high]))
    check(1.5 <= low <= high <= 2.5 and 2.65 <= active_low <= active_high <= 3.35,
          'Hold outside acceptance interval; inspect timing log')
    result(send('RESET'), 'IDLE', '')


def serial_duplicate(args, log):
    import serial

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from bridge import SerialLineReader
    with serial.Serial(args.port, 115200, timeout=.1, write_timeout=2) as port:
        time.sleep(1)
        reader = SerialLineReader(port)
        events = {}
        sid = None

        def write(msg):
            log('TX', msg)
            port.write((json.dumps(msg) + '\n').encode())

        def call(msg):
            write(msg)
            until = now() + 5
            while now() < until:
                raw = reader.read()
                if not raw or not raw.strip():
                    continue
                try:
                    item = json.loads(raw)
                except (UnicodeDecodeError, ValueError):
                    log('invalid_serial', repr(raw))
                    continue
                if not isinstance(item, dict):
                    continue
                log('RX', item)
                if 'event_id' in item:
                    eid = item['event_id']
                    check(events.setdefault(eid, item) == item, 'event_id collision')
                    if sid and item.get('session_id') == sid:
                        write(dict(v=1, type='EVENT_ACK', event_id=eid))
                if item.get('type') == 'COMMAND_RESULT' and item.get('command_id') == msg['command_id']:
                    return item
            raise TimeoutError(msg['type'])

        def status():
            return call(packet('STATUS'))

        probe = packet('STATUS')
        try:
            first_status = call(probe)
        except TimeoutError:
            log('probe_retry', 'No complete STATUS reply after opening COM')
            first_status = call(probe)
        result(first_status, 'IDLE', '')
        reset = packet('RESET')
        reset_reply = call(reset)
        result(reset_reply, 'IDLE', '')
        start = packet('START', difficulty=3)
        start_reply = call(start)
        sid = result(start_reply, 'SHOWING')
        check(sid, 'Missing session_id')
        for eid, event in events.items():
            if event.get('session_id') == sid:
                write(dict(v=1, type='EVENT_ACK', event_id=eid))
        result(call(packet('SHOW_DONE')), 'A_INPUT', sid)
        check(call(start) == start_reply, 'Duplicate START reply changed')
        result(status(), 'A_INPUT', sid)
        check(call(reset) == reset_reply, 'Duplicate RESET reply changed')
        result(status(), 'A_INPUT', sid)
        showing = [e for e in events.values() if e['session_id'] == sid
                   and e['type'] == 'GAME_STATE' and e['data']['state'] == 'SHOWING']
        check(len(showing) == 1, 'Expected one unique SHOWING event')
        result(call(packet('RESET')), 'IDLE', '')


def disconnect(args, log):
    sys.path.insert(0, str(args.gateway.resolve()))
    from bridge import SerialBridge
    from storage import Storage
    store = Storage(str(args.db))

    class Probe(SerialBridge):
        def _write(self, ser, msg):
            super()._write(ser, msg)
            log('TX', msg)
            if msg.get('type') == 'EVENT_ACK':
                self.acks.append(msg['event_id'])

        def _on_message(self, ser, msg):
            log('RX', msg)
            super()._on_message(ser, msg)

        def _on_invalid_line(self, raw, error):
            log('invalid_serial', dict(error=str(error), length=len(raw),
                                       head=repr(raw[:120]), tail=repr(raw[-120:])))
            super()._on_invalid_line(raw, error)

    @contextmanager
    def connect():
        bridge = Probe(store, port=args.port, probe_on_connect=False, quiet_control_lines=True)
        bridge.acks = []
        bridge.start()
        try:
            until = now() + 8
            while not bridge.connected and now() < until:
                time.sleep(.05)
            check(bridge.connected, f'Cannot open port: {bridge.last_error}')
            yield bridge
        finally:
            bridge.shutdown()
            check(not bridge.thread.is_alive(), 'Bridge failed to close COM')

    def send(kind, **data):
        msg = packet(kind, **data)
        waiter = queue.Queue(1)
        store.create_command(msg)
        bridge.queue_command(msg, waiter)
        try:
            if kind == 'STATUS':
                try:
                    return waiter.get(timeout=3)
                except queue.Empty:
                    log('probe_retry', 'No complete STATUS reply; retrying the same ID')
                    bridge.queue_command(msg, waiter)
            return waiter.get(timeout=6)
        except queue.Empty as exc:
            raise TimeoutError(f'{kind} on {args.port}; see serial TX/RX in trace.jsonl') from exc
        finally:
            bridge.discard_waiter(msg['command_id'])

    with connect() as bridge:
        sid, a0, a1 = active(send)
        anchor = anchor_event(store.list_events(session_id=sid))
        k0 = now()
        knob_reply = send('KNOB', value=0)
        result(knob_reply, 'B_ACTIVE', sid)
        boot_before = knob_reply['data'].get('boot_id')
        k1 = now()
    closed = now()
    log('COM_closed', sid)
    check(not wrong(store.list_events(session_id=sid)), 'Event already received')
    time.sleep(7)
    reopen = now()
    log('COM_reopening', sid)
    with connect() as bridge:
        status_reply = send('STATUS')
        status_data = status_reply['data']
        boot_after = status_data.get('boot_id')
        log('reconnect_status', dict(boot_before=boot_before, boot_after=boot_after,
                                     state=status_data.get('state'),
                                     session_id=status_data.get('session_id')))
        if boot_before is not None and boot_after is not None and boot_before != boot_after:
            raise RuntimeError(f'Board rebooted during COM disconnect/reconnect (boot_id {boot_before} -> {boot_after})')
        if status_data.get('state') == 'IDLE' and not status_data.get('session_id'):
            raise RuntimeError('Board lost the active session after reopening COM; expected B_ACTIVE')
        result(status_reply, 'B_ACTIVE', sid)
        until = now() + 8
        while now() < until:
            event = wrong(store.list_events(session_id=sid))
            if event and event['event_id'] in bridge.acks:
                break
            time.sleep(.05)
        else:
            raise TimeoutError('Missing persisted B_WRONG or matching ACK')
        d = delta(event, anchor)
        log('offline_event', dict(event=event, anchor=anchor, interval=[closed, reopen],
                                  event_interval=[a0+d, a1+d]))
        check(closed < a0+d <= a1+d < reopen, 'Event not proven inside offline interval')
        check(a0+d >= k0+2.6 and a1+d <= k1+3.4, 'Unexpected offline hold time')
        # Allow buffered transmissions to drain, then observe two retry periods.
        time.sleep(.5)
        count = bridge.acks.count(event['event_id'])
        time.sleep(3.5)
        result(send('STATUS'), 'B_ACTIVE', sid)
        check(bridge.acks.count(event['event_id']) == count, 'Retry continued after ACK')
        result(send('RESET'), 'IDLE', '')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=['B5-01', 'B5-04', 'B5-05'])
    parser.add_argument('--url', default='http://127.0.0.1:8000')
    parser.add_argument('--port', default='COM3')
    parser.add_argument('--gateway', type=Path, default=Path.cwd())
    args = parser.parse_args()
    directory = Path('b5-evidence') / (args.case + '-' + uuid.uuid4().hex[:10])
    directory.mkdir(parents=True)
    args.db = directory / 'b5.sqlite3'
    print(directory.resolve())
    with (directory / 'trace.jsonl').open('w', encoding='utf-8', buffering=1) as f:
        def log(label, value):
            f.write(json.dumps(dict(monotonic=now(), label=label, value=value)) + '\n')
        try:
            {'B5-01': http_timer, 'B5-04': serial_duplicate, 'B5-05': disconnect}[args.case](args, log)
        except Exception as exc:
            log('FAIL', repr(exc))
            print('FAIL:', repr(exc), file=sys.stderr)
            return 1
        log('PASS', args.case)
        print('PASS', args.case)
        return 0


if __name__ == '__main__':
    sys.exit(main())

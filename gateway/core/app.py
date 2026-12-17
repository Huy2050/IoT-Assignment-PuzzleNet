"""PuzzleNet Gateway B4 API. Run: py -m uvicorn gateway.core.app:app --host 127.0.0.1 --port 8000"""
import os
import queue
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from dotenv import load_dotenv

from .bridge import SerialBridge
from .live_store import LiveStorage, tv3_state
from .storage import Storage

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

def project_path(env, default):
    return ROOT / os.getenv(env, default)

local_path = project_path("PUZZLENET_DB", "gateway/core/data/puzzlenet.sqlite3")
shared_path = project_path("SQLITE_DB_PATH", "gateway/db/puzzlenet.db")
if (ROOT / "gateway/db/sqlite_store.py").is_file():
    if local_path.resolve() == shared_path.resolve():
        raise RuntimeError("PUZZLENET_DB and SQLITE_DB_PATH must be different files")
    storage = LiveStorage(local_path, shared_path)
else:
    storage = Storage(local_path)
bridge=SerialBridge(storage,port=os.environ.get('PUZZLENET_PORT','COM3'))

@asynccontextmanager
async def lifespan(app):
    bridge.start()
    yield
    bridge.shutdown()

app=FastAPI(title='PuzzleNet B4 Gateway',version='1.0',lifespan=lifespan)

class CommandInput(BaseModel):
    type: str
    data: dict = Field(default_factory=dict)

ALLOWED={'START','RESET','STATUS','PAUSE','RESUME','SHOW_DONE','A_SOLVED','KNOB','SET_DIFFICULTY'}

@app.get('/api/health')
def health():
    return {'service':'running',**bridge.status()}

@app.get('/api/status')
def status():
    return bridge.status()

@app.get('/api/events')
def events(limit:int=Query(50,ge=1,le=500),session_id:str|None=None,event_type:str|None=None):
    return storage.list_events(limit,session_id,event_type)

@app.get('/api/sessions')
def sessions(limit:int=Query(50,ge=1,le=500)):
    return storage.list_sessions(limit)

@app.get('/api/commands')
def commands(limit:int=Query(50,ge=1,le=500)):
    return storage.list_commands(limit)

@app.get('/api/commands/{command_id}')
def command(command_id:str):
    result=storage.get_command(command_id)
    if result is None:raise HTTPException(404,'Command not found')
    return result

@app.post('/api/commands')
def send_command(request: CommandInput):
    return dispatch_command(request.type, request.data, timeout=6)


def dispatch_command(kind, data, timeout, cmd_id=None):
    typ = kind.strip().upper()
    if typ not in ALLOWED:
        raise HTTPException(422,f'Command {typ} not permitted')
    if typ in {'START', 'SET_DIFFICULTY'}:
        if type(data.get('difficulty')) is not int or not 3<=data['difficulty']<=6:
            raise HTTPException(422, typ + ' requires integer difficulty 3..6')
    elif typ=='KNOB':
        if type(data.get('value')) is not int or not 0<=data['value']<=100 or data['value']%10:
            raise HTTPException(422,'KNOB requires value 0..100 step 10')
    elif data:
        raise HTTPException(422,typ+' accepts no data fields')
    if not bridge.connected:
        raise HTTPException(503,'Yolo UNO disconnected; close Arduino Serial Monitor and verify COM port')
    cmd_id = cmd_id or str(uuid.uuid4())
    previous = storage.get_command(cmd_id)
    if previous is not None:
        raise HTTPException(409, 'duplicate_command_id')
    packet={'v':1,'command_id':cmd_id,'type':typ,'data':data}
    try:
        storage.create_command(packet)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "duplicate_command_id") from exc
    waiter=queue.Queue(maxsize=1)
    bridge.queue_command(packet,waiter)
    try:
        response=waiter.get(timeout=timeout)
    except queue.Empty:
        bridge.discard_waiter(cmd_id)
        storage.update_command(cmd_id,'TIMEOUT',{'error':'no COMMAND_RESULT before deadline'})
        raise HTTPException(504,{'message':'Board did not respond','command_id':cmd_id})
    if typ=='START' and response.get('data',{}).get('accepted'):
        storage.update_session_difficulty(response.get('data',{}).get('session_id'), data['difficulty'])
    return {'command_id':cmd_id,'accepted':bool(response.get('data',{}).get('accepted')),
            'response':response}


class TV3Command(BaseModel):
    cmd_id: str = Field(min_length=1, max_length=64)
    source: str
    method: str
    params: dict = Field(default_factory=dict)


@app.post("/api/command")
def send_tv3_command(request: TV3Command):
    start = time.perf_counter()
    method = request.method.strip().upper()
    params = request.params.copy()
    if method == "DIFF":
        method = "SET_DIFFICULTY"
    response_data = {}
    try:
        if method not in {"START", "SET_DIFFICULTY", "PAUSE", "RESUME", "RESET"}:
            raise HTTPException(422, f"UNSUPPORTED_METHOD:{method}")
        if method == "SET_DIFFICULTY":
            params = {"difficulty": params.get("difficulty", params.get("value", params.get("N")))}
        if method == "START" and params.get("difficulty") is None:
            params["difficulty"] = bridge.status().get("configured_difficulty", 3)
        response = dispatch_command(method, params, timeout=2, cmd_id=request.cmd_id)
        response_data = response["response"]["data"]
        ok = response["accepted"]
        error = response_data.get("reason")
    except HTTPException as exc:
        ok = False
        error = {503: "SERIAL_DISCONNECTED", 504: "DEVICE_TIMEOUT"}.get(exc.status_code, exc.detail)

    return {
        "cmd_id": request.cmd_id,
        "ok": ok,
        "session_id": response_data.get("session_id") or None,
        "state": tv3_state(response_data.get("state", bridge.last_state)),
        "error": error,
        "latency_ms": round((time.perf_counter() - start) * 1000, 2),
    }

import tempfile
from pathlib import Path
from gateway.core.storage import Storage


def test_event_insert_duplicate_and_persistence():
    with tempfile.TemporaryDirectory() as d:
        filename=Path(d)/'events.sqlite3'
        store=Storage(filename)
        event={'v':1,'session_id':'S001','event_id':'B-0001','src':'B','type':'GAME_STATE','seq':1,
               't_ms':1000,'data':{'state':'SHOWING','step_b':0}}
        assert store.save_event(event) is True
        assert store.save_event(event) is False
        assert len(store.list_events())==1
        assert Storage(filename).list_sessions()[0]['state']=='SHOWING'
        event2={**event,'event_id':'B-0002','seq':2,'type':'COMPLETE','data':{'state':'COMPLETED','step_b':3}}
        assert store.save_event(event2)
        assert store.list_sessions()[0]['state']=='COMPLETED'


def test_command_roundtrip():
    with tempfile.TemporaryDirectory() as d:
        s=Storage(Path(d)/'db.sqlite3')
        cmd={'v':1,'command_id':'c1','type':'RESET','data':{}}
        s.create_command(cmd)
        assert s.get_command('c1')['status']=='PENDING'
        s.update_command('c1','ACCEPTED',{'type':'COMMAND_RESULT','data':{'accepted':True}})
        assert s.get_command('c1')['status']=='ACCEPTED'


def test_event_id_collision_rejected():
    import pytest
    with tempfile.TemporaryDirectory() as d:
        store=Storage(Path(d)/'db.sqlite3')
        a={'v':1,'session_id':'S001','event_id':'B-0001','src':'B','type':'GAME_STATE','seq':1,'t_ms':100,'data':{'state':'SHOWING'}}
        store.save_event(a)
        with pytest.raises(ValueError,match='collision'):
            store.save_event({**a,'t_ms':200})

from organize import Organizer,category,candidates
import sqlite3,pytest,time
from datetime import datetime,timezone

def test_private_db(tmp_path):
    db=sqlite3.connect(tmp_path/'state');o=Organizer(db);o.label(-2,note='服务');o.label(-2,grp=1);o.mark(-129,True);o.mark(-129,True);db.close()
    o=Organizer(sqlite3.connect(tmp_path/'state'));assert o.label(-2)==('服务',1) and o.stars()==[-129];o.mark(-129,False);assert not o.starred(-129)
    with pytest.raises(ValueError):o.label(-1,grp=-1)

def test_wait():
    o=Organizer(sqlite3.connect(':memory:'));assert not o.waiting();o.fast(True);assert o.waiting() and o.wake.is_set();o.fast_until=time.monotonic()-1;assert not o.waiting()

@pytest.mark.asyncio
async def test_candidates():
    r=dict(id=1,subject='Verification code',receivedAt=datetime.now(timezone.utc).isoformat())
    class Box:
        async def unread(self,**kw):return [r],''
        async def inbox(self,**kw):return [r,dict(r,id=2,receivedAt='2020-01-01T00:00:00Z'),dict(r,id=3,subject='Invoice')],3
    assert await candidates(Box())==[r];assert category({'subject':'maintenance'})=='运维'

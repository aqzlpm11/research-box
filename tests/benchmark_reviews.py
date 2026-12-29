"""Synthetic local summary and detail benchmark. Does not open an installed library."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from src.research_box import review_log as log


def run(base,count=20001):
    def load(**kwargs):
        return (None,)

    def attempt(i):
        row = log.Attempt()
        row.begin(dict(request_id=str(i),op="edit"),"样例"+str(i%4))
        row.rules = [dict(id="AC01",enabled=True,text="核对样本")]
        row.data.update(verdict="allow",output=dict(decision="allow",issues=[]),messages="x"*7100)
        return row

    first = attempt(0)
    start = perf_counter()
    with log.store.connect(base) as db:
        db.execute("BEGIN IMMEDIATE")
        for i in range(count):
            row = first if i==0 else attempt(i)
            log.store.insert(db,dict(row.data,id=row.id),*log.projection(row.data,row.rules,()))
        db.commit()
    print("bulk seconds",round(perf_counter()-start,2))
    start = perf_counter()
    attempt(count).finish(base)
    print("append ms",round(1000*(perf_counter()-start),2))
    for action,req in (("history",{}),("history",dict(project="样例0",days=7)),("stats",dict(op="edit")),
                       ("history",dict(id=first.id))):
        start = perf_counter()
        result = log.query(base,req,load,action)
        print(action,req,round(1000*(perf_counter()-start),2),"ms")
        if "items" in result:
            print(result["attempts"],result["detail_bytes"],result["database_bytes"])
            assert len(result["items"])==100 and result["detail_bytes"]>128*1024**2
            assert result["attempts"]==count+1
    assert result["messages"]==first.data["messages"]


if __name__=="__main__":
    with TemporaryDirectory() as folder:
        run(Path(folder).resolve())

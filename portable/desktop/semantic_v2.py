"""Explicit opt-in, loopback-only passage embeddings. No model download or outbound fallback."""
import heapq
import http.client
import json
import math
from contextlib import closing
from pathlib import Path
import sqlite3
import struct
import tempfile

from assets_v2 import member
from catalogue_v2 import request_text,request_int
from diagnostics import Fault
from documents_v2 import publish_db
from queries_v2 import Pin,rdonly
from store_v2 import pack,safe
from transport import MIB,check_room


def settings(args):
    port=request_int(args.get("port"),1024,65535)
    model=request_text(args.get("model"),160).strip()
    if not model or args.get("local_consent") is not True:
        raise Fault("invalid_request","请确认本机模型及端口，并明确允许发送文本。")
    return port,model


def embeddings(port,model,texts):
    # No proxy, redirect, address discovery or external requests.
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=45)
    try:
        raw=pack(dict(model=model,input=texts)).encode()
        conn.request("POST","/v1/embeddings",body=raw,headers={"Content-Type":"application/json"})
        answer=conn.getresponse()
        if answer.status!=200:
            raise Fault("model","本机模型服务响应 "+str(answer.status)+"。")
        result=json.loads(answer.read(4*MIB))
        rows=sorted(result["data"],key=lambda r:r["index"])
        if [r["index"] for r in rows]!=list(range(len(texts))):
            raise Fault("model","返回向量数量或顺序不正确。")
        vectors=[]
        for row in rows:
            values=row["embedding"]
            if not isinstance(values,list) or not 2<=len(values)<=8192:
                raise Fault("model","向量维数超出范围。")
            norm=math.hypot(*values)
            if not math.isfinite(norm) or norm<=0:
                raise Fault("model","服务返回的向量无效。")
            vectors.append([x/norm for x in values])
        return vectors
    except (OSError,http.client.HTTPException,KeyError,ValueError,TypeError,OverflowError) as exc:
        raise Fault("model","请核对本机模型、端口及向量接口。") from exc
    finally:
        conn.close()


PROBE="FishToxicology · local document search · reference"


def build(ctx):
    port,model=settings(ctx.args)
    pin=Pin(ctx.service,ctx.key,"personal",ctx.args["generation"])
    db=pin.get("database")
    files={pin.file(member(ctx.root,item["path"])):item["id"] for item in pin.data["items"]}
    probe=embeddings(port,model,[PROBE])[0]
    n=len(probe)
    root=safe(ctx.private/"personal")
    with tempfile.TemporaryDirectory(dir=root,prefix="preparing-") as td:
        path=Path(td)/"library.sqlite3"
        with closing(rdonly(db)) as src,closing(sqlite3.connect(path)) as out:
            count=src.execute("SELECT count(*) FROM passages").fetchone()[0]
            if not count:
                raise Fault("document","没有可建立语义索引的文字。")
            check_room(root,db.stat().st_size+count*(n*4+512),floor=128*MIB)
            src.backup(out)
            out.execute("PRAGMA trusted_schema=OFF")
            out.executescript("""
                DROP TABLE IF EXISTS _personal_vectors;
                DROP TABLE IF EXISTS _personal_model;
                CREATE TABLE _personal_vectors(passage_id INTEGER PRIMARY KEY,vector BLOB NOT NULL);
                CREATE TABLE _personal_model(name TEXT,dimensions INTEGER,probe BLOB);
            """)
            out.execute("INSERT INTO _personal_model VALUES(?,?,?)",(model,n,struct.pack("<%df"%n,*probe)))
            it=src.execute("SELECT passage_id,text FROM passages ORDER BY passage_id")
            done=0
            while rows:=it.fetchmany(12):
                ctx.report("在本机建立语义索引",done=done,total=count,unit="rows")
                vectors=embeddings(port,model,[r[1] for r in rows])
                for row,vector in zip(rows,vectors,strict=True):
                    if len(vector)!=n:
                        raise Fault("model","建库期间维度发生变化。")
                    out.execute("INSERT INTO _personal_vectors VALUES(?,?)",(row[0],struct.pack("<%df"%n,*vector)))
                    done+=1
            out.commit()
            if out.execute("PRAGMA quick_check").fetchone()[0]!="ok" or done!=count:
                raise Fault("bad_index")
        pin.ensure()
        change=publish_db(ctx,root,files,path,pin.data["items"],semantic=dict(port=port,model=model,dimensions=n))
    return dict(message=f"已用本机模型为 {count:,} 个片段建立索引。"),[change]


def ranked(db,term,args):
    port,model=settings(args)
    if not term or not db.execute("SELECT 1 FROM sqlite_master WHERE name='_personal_model'").fetchone():
        raise Fault("model","请先建立语义索引，再输入查询。")
    name,n,ref=db.execute("SELECT * FROM _personal_model").fetchone()
    if name!=model:
        raise Fault("model","模型与已建索引不一致。")
    probe,query=embeddings(port,model,[PROBE,term])
    if len(probe)!=n or len(query)!=n or sum(a*b for a,b in zip(probe,struct.unpack("<%df"%n,ref)))<.999:
        raise Fault("model","向量维度或模型参考值已改变，请重建语义索引。")
    def scores():
        for row in db.execute("SELECT passage_id,vector FROM _personal_vectors"):
            yield sum(a*b for a,b in zip(query,struct.unpack("<%df"%n,row[1]))),row[0]
    hits=[]
    for score,key in heapq.nlargest(25,scores()):
        record=db.execute("""SELECT d.*,p.ordinal,p.location,p.text FROM passages p
                        JOIN documents d USING(document_id) WHERE p.passage_id=?""",(key,)).fetchone()
        hits.append(dict(dict(record),similarity=round(score,5)))
    return hits

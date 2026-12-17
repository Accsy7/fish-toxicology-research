"""Read only fully installed, versioned PubChem snapshots without changing frozen reader registrations."""
import csv
import hashlib
import html
import io
import json
import os
import re
import sys
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from base_release_tools import safe

STEM = re.compile(r'Compound_(\d{9,10})_(\d{9,10})')
ROUTE = '/api/pubchem-current/'
FIELDS = ['cid', 'name', 'formula', 'smiles', 'inchikey', 'inchi', 'molecular_weight', 'exact_mass', 'has_carbon']
TYPES = {'raw': ('raw', '.sdf.gz'), 'projection': ('properties', '.parquet'),
         'locator': ('locators', '.parquet'), 'gzidx': ('locators', '.gzidx')}


def state_file(home):
    return safe(Path(home) / 'user/config/pubchem-current-reader.json')


def stamp(path):
    s = safe(path).stat()
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns]


def member(root, stem, kind):
    folder, suffix = TYPES[kind]
    return safe(root / folder / (stem + suffix))


def validate_coverage(manifest,snapshot,found):
    from components.current_pubchem_sdf import _identity
    stems=[r['name'].removesuffix('.sdf.gz') for r in manifest['entries']]
    if (manifest.get('snapshot_id')!=snapshot or _identity(manifest['entries'])!=snapshot
            or len(stems)!=len(set(stems)) or set(stems)!=set(found)
            or any(set(items)!=set(TYPES) for items in found.values())):
        raise ValueError('原件及查询索引未覆盖本次上游清单的全部分片。')
    bands=sorted(tuple(map(int,STEM.fullmatch(stem).groups())) for stem in stems)
    if any(a>b or (i and a<=bands[i-1][1]) for i,(a,b) in enumerate(bands)):
        raise ValueError('PubChem 分片的 CID 范围重叠或无效。')


def activate(home, target, rows):
    """Install one pointer only after all snapshot members were successfully built."""
    root = safe(Path(target).absolute() / 'current-pubchem-sdf')
    found = {}
    snapshot = None
    for row in rows:
        if not row.get('id','').startswith('sdf-current/') or row.get('status')!='verified':
            continue
        _, stem, kind = row['id'].split('/')
        if not STEM.fullmatch(stem) or kind not in TYPES:
            raise ValueError('分子分片的登记名称不合法。')
        path = safe(Path(row['path']).absolute())
        version = path.parent.parent.name
        if not re.fullmatch('[a-f0-9]{64}', version) or snapshot not in (None,version):
            raise ValueError('检测到混用的 PubChem 版本。')
        snapshot = version
        if path!=member(root/version,stem,kind) or not re.fullmatch('[a-f0-9]{64}',row['sha256']):
            raise ValueError('分子分片的登记位置或摘要无效。')
        sig = stamp(path)
        items = found.setdefault(stem,{})
        if kind in items or sig[2]!=row['bytes']:
            raise ValueError('分子分片出现重复登记或大小变化。')
        items[kind]={'identity':sig,'sha256':row['sha256']}
    if snapshot is None:
        raise ValueError('没有可用于查询的新版 PubChem 分片。')
    root = root/snapshot
    manifest_raw = safe(root/'snapshot.json').read_bytes()
    manifest = json.loads(manifest_raw)
    validate_coverage(manifest,snapshot,found)
    value={'schema':1,'snapshot':snapshot,'root':str(root),'shards':found,
           'manifest_sha256':hashlib.sha256(manifest_raw).hexdigest()}
    cfg=state_file(home)
    cfg.parent.mkdir(parents=True,exist_ok=True)
    tmp=cfg.with_name('.pubchem-reader-'+uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('x',encoding='utf8') as f:
            json.dump(value,f,separators=(',',':'))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,cfg)
    finally:
        tmp.unlink(missing_ok=True)
    return len(found)


def read_entry(conf,cid,raw):
    snapshot=conf['snapshot']
    root=safe(Path(conf['root']))
    if (conf.get('schema')!=1 or not re.fullmatch('[a-f0-9]{64}',snapshot) or root.name!=snapshot
            or root.parent.name!='current-pubchem-sdf'):
        raise ValueError('当前查询登记文件无效。')
    for stem,items in conf['shards'].items():
        a,b=map(int,STEM.fullmatch(stem).groups())
        if a<=cid<=b:
            break
    else:
        return None
    used=('raw','locator','gzidx') if raw else ('projection',)
    paths={k:member(root,stem,k) for k in used}
    if any(stamp(p)!=items[k]['identity'] for k,p in paths.items()):
        raise ValueError('资料文件在安装核验后发生变化，请重新核验该分片。')
    import duckdb
    with duckdb.connect(config={'threads':1,'autoinstall_known_extensions':False,
                                'autoload_known_extensions':False}) as db:
        table=paths['locator' if raw else 'projection']
        fields='"offset",length' if raw else ','.join(FIELDS)
        rec=db.execute('SELECT '+fields+' FROM read_parquet(?) WHERE cid=? LIMIT 2',[str(table),cid]).fetchall()
    if not rec:
        return None
    if len(rec)!=1:
        raise ValueError('分片包含重复 CID。')
    if raw:
        vendor=Path(__file__).resolve().parent/'addons/originals/vendor'
        if str(vendor) not in sys.path:
            sys.path.append(str(vendor))
        import indexed_gzip
        if not Path(indexed_gzip.__file__).resolve().is_relative_to(vendor/'indexed_gzip'):
            raise ValueError('当前 SDF 定位器未使用发行包登记的 indexed_gzip 依赖。')
        offset,length=rec[0]
        if offset<0 or not 0<length<=64*1024**2:
            raise ValueError('原件记录位置无效。')
        class PythonFile(io.BufferedReader):
            def fileno(self):
                raise io.UnsupportedOperation('Use the Python file object on Windows')
        with PythonFile(io.FileIO(paths['raw'],'r')) as compressed, paths['gzidx'].open('rb') as index:
            with indexed_gzip.IndexedGzipFile(fileobj=compressed,buffer_size=1024**2) as stream:
                stream.import_index(fileobj=index)
                stream.seek(offset)
                result=stream.read(length)
        expected=re.search(br'^>[^\r\n]*<PUBCHEM_COMPOUND_CID>[^\r\n]*\r?\n([0-9]+)\r?\n',result,re.M)
        if len(result)!=length or not expected or int(expected[1])!=cid or not result.rstrip().endswith(b'$$$$'):
            raise ValueError('定位索引与原件 CID 不一致。')
    else:
        result=dict(zip(FIELDS,rec[0]))
        result.update(snapshot=snapshot,shard=stem+'.sdf.gz',source_sha256=items['raw']['sha256'])
    if any(stamp(p)!=items[k]['identity'] for k,p in paths.items()):
        raise ValueError('资料文件在读取时发生变化。')
    return result


def html_page(content,cid=''):
    return ('<!DOCTYPE html><html lang="zh"><meta charset="UTF-8"><title>PubChem 分子查询</title>'
            '<style>body{font:16px system-ui;margin:6vh auto;padding:1rem;max-width:54rem;color:#233d4d}'
            'td,th{padding:.3em .7em;text-align:left;overflow-wrap:anywhere}a{color:#086e88}</style>'
            '<p><a href="/?section=download&amp;view=1&amp;tab=data">返回资料库</a></p>'
            '<h1>PubChem 分子查询</h1><form><label>PubChem CID '
            '<input name="cid" required inputmode="numeric" pattern="[0-9]+" value="'+cid+'"></label> '
            '<button>查询</button></form>'+content+'</html>').encode()


def serve(h,home):
    url=urlsplit(h.path)
    suffix=url.path.removeprefix(ROUTE)
    if h.command not in ('HEAD','GET') or suffix not in ('','record.sdf','record.csv'):
        h.send_error(404)
        return True
    try:
        conf=json.loads(state_file(home).read_bytes())
        args=parse_qs(url.query,keep_blank_values=True)
        vals=args.get('cid',[])
        if set(args)-{'cid'} or (vals and (len(vals)!=1 or not re.fullmatch('[1-9][0-9]{0,9}',vals[0]))):
            raise ValueError('请输入一个有效的 PubChem CID。')
        ctype='text/html; charset=utf-8'
        filename=None
        if not vals and not suffix:
            data=html_page(f'<p>已安装 {len(conf["shards"])} 个分片，可按 CID 查看本地记录及原件。</p>')
        else:
            if not vals:
                raise ValueError('缺少 PubChem CID。')
            cid=vals[0]
            record=read_entry(conf,int(cid),suffix=='record.sdf')
            if record is None:
                h.send(404,html_page('<p>本轮资料中未找到该 CID。</p>',cid),ctype)
                return True
            if suffix=='record.sdf':
                ctype='chemical/x-mdl-sdfile'
                data=record
                filename=cid+'.sdf'
            elif suffix=='record.csv':
                buf=io.StringIO(newline='')
                writer=csv.DictWriter(buf,fieldnames=list(record))
                writer.writeheader()
                writer.writerow(record)
                data=buf.getvalue().encode('utf-8-sig')
                ctype='text/csv; charset=utf-8'
                filename=cid+'.csv'
            else:
                cells=''.join('<tr><th>'+html.escape(k)+'</th><td>'+
                              html.escape('' if v is None else str(v))+'</td></tr>' for k,v in record.items())
                data=html_page('<table>'+cells+'</table><p><a href="record.sdf?cid='+cid+
                               '">打开 SDF 原件</a> · <a href="record.csv?cid='+cid+'">导出当前记录</a></p>',cid)
        if filename:
            h.send(200,data,ctype,download=filename)
        else:
            h.send(200,data,ctype)
    except (FileNotFoundError, KeyError, ValueError, OSError, ImportError, RuntimeError) as e:
        message='尚无完整登记的本地 PubChem 分子资料。' if isinstance(e,FileNotFoundError) else str(e)
        h.send(503,html_page('<p>'+html.escape(message)+'</p>'),'text/html; charset=utf-8')
    return True

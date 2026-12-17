"""Relay current-version reads to the existing authenticated local preparation service."""
import re
from urllib.parse import urlsplit

SDF='/api/pubchem-current/'
SYN='/api/synonyms/v1/'
BIOASSAY='/api/pubchem-bioassay/'
ECOTOX='/api/ecotox-current/'
PATHWAYS='/api/pathways-current/'


def forward(h,home,service):
    path=urlsplit(h.path).path
    if path.startswith(SDF):
        if path[len(SDF):] not in ('','record.sdf','record.csv') or h.command!='GET':
            raise ValueError('不支持的分子查询请求。')
    elif path.startswith(BIOASSAY):
        if path[len(BIOASSAY):] not in ('','records.csv') or h.command!='GET':
            raise ValueError('不支持的 BioAssay 查询请求。')
    elif path.startswith((ECOTOX,PATHWAYS)):
        prefix=ECOTOX if path.startswith(ECOTOX) else PATHWAYS
        if path[len(prefix):] not in ('','records.csv') or h.command!='GET':
            raise ValueError('不支持的本地资料查询请求。')
    elif path.startswith(SYN):
        if path[len(SYN):] not in ('lookup','lookup.csv','query','export','status'):return False
        # External material reads belong to the preparation process. The browser
        # runtime can only consult its own local pointer before forwarding.
        from local_library_discovery import optional
        if not optional(home/'user/config/discovered-synonyms.json').get('binding'):return False
        if h.command not in ('GET','POST'):raise ValueError('不支持的同义词请求。')
    else:return False
    for key in ('Content-Length','Transfer-Encoding','Host','Origin'):
        if len(h.headers.get_all(key,[]))>1:raise ValueError('重复的请求头。')
    if h.headers.get('Transfer-Encoding'):raise ValueError('不接受分块上传请求。')
    body=b''
    if h.command=='POST':
        if h.headers.get('Origin')!=service['origin']:raise PermissionError('请求来源不匹配。')
        size=int(h.headers.get('Content-Length','0'))
        if not 0<size<=65536:raise ValueError('请求长度无效。')
        body=h.rfile.read(size)
        if len(body)!=size:raise ValueError('请求不完整。')
    from hotload_routes import relay_service
    return relay_service(h,service,(h.command,h.path,body,dict(h.headers)))


class Reply:
    def __init__(self,handler):
        self.handler=handler
        self.path=handler.path
        self.command=handler.command
        self.rfile=handler.rfile
        self.headers=handler.headers

    def send(self,status,data,mime,download=None):
        h=self.handler
        h.send_response(status)
        h.send_header('Content-Type',mime)
        h.send_header('Content-Length',str(len(data)))
        h.send_header('Cache-Control','no-store')
        h.send_header('X-Content-Type-Options','nosniff')
        if download:
            if download not in ('synonym-records.csv','bioassay-records.csv','ecotox-records.csv','pathway-records.csv') and not re.fullmatch(r'[0-9]+\.(sdf|csv)',download):
                raise ValueError('下载文件名无效。')
            h.send_header('Content-Disposition','attachment; filename="'+download+'"')
        h.end_headers()
        h.wfile.write(data)
        h.close_connection=True

    def send_error(self,status):
        self.handler.send_error(status)

    def stream_csv(self,chunks,download):
        if download not in ('bioassay-records.csv','ecotox-records.csv','pathway-records.csv'):
            raise ValueError('导出文件名无效。')
        h=self.handler
        iterator=iter(chunks)
        try:
            first=next(iterator)
            if not isinstance(first,bytes) or not first:
                raise ValueError('CSV 导出缺少表头。')
            h.protocol_version='HTTP/1.1'
            h.send_response(200)
            h.send_header('Content-Type','text/csv; charset=utf-8')
            h.send_header('Content-Disposition','attachment; filename="'+download+'"')
            h.send_header('Transfer-Encoding','chunked')
            h.send_header('Cache-Control','no-store')
            h.send_header('X-Content-Type-Options','nosniff')
            h.send_header('Connection','close')
            h.end_headers()
            def send_chunk(data):
                if not isinstance(data,bytes):
                    raise TypeError('CSV chunk must be bytes')
                if data:
                    h.wfile.write(('%X\r\n'%len(data)).encode('ascii')+data+b'\r\n')
                    h.wfile.flush()
            try:
                send_chunk(first)
                for chunk in iterator:
                    send_chunk(chunk)
                h.wfile.write(b'0\r\n\r\n')
                h.wfile.flush()
            except Exception:
                # The HTTP headers are on the wire; a missing zero chunk
                # propagates the incomplete export to the public relay.
                h.close_connection=True
            finally:
                h.close_connection=True
        finally:
            close=getattr(iterator,'close',None)
            if close:close()


def dispatch(h,home):
    path=urlsplit(h.path).path
    for prefix,key in ((SDF,'pubchem'),(BIOASSAY,'bioassay'),(ECOTOX,'ecotox'),(PATHWAYS,'pathways')):
        if path.startswith(prefix):
            from local_library_discovery import component_active
            if not component_active(home,key):
                raise ValueError('该组件尚未接入所选资料库，请先检查并补齐。')
            break
    if path.startswith(SDF):
        import current_sdf_reader
        return current_sdf_reader.serve(Reply(h),home)
    if path.startswith(BIOASSAY):
        from components import current_bioassay
        return current_bioassay.serve(Reply(h),home)
    if path.startswith(ECOTOX):
        import public_ecotox
        return public_ecotox.serve(Reply(h),home)
    if path.startswith(PATHWAYS):
        import current_pathways
        return current_pathways.serve(Reply(h),home)
    if path.startswith(SYN):
        import current_synonyms
        return current_synonyms.serve(Reply(h),home)
    return False

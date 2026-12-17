"""One bounded, read-only request against an explicit existing synonym index."""
from pathlib import Path
import argparse, csv, hashlib, importlib.util, io, json, os, sys

HERE = Path(__file__).absolute().parent

def load_reader(binding):
    spec = importlib.util.spec_from_file_location('bound_synonym_reader', HERE/'synonym_reader.py')
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    doc, index, ledger = reader.binding(binding)
    return reader, doc, index, ledger

def readonly_guard(reader, package, index, binding):
    roots = [reader.checked(package), reader.checked(index), reader.checked(HERE), reader.checked(Path(binding).parent)]
    def audit(event, args):
        if event == 'open':
            value, mode, flags = args
            if isinstance(value, int):return
            path = reader.checked(os.fsdecode(value))
            writing = isinstance(mode, str) and any(c in mode for c in 'wax+')
            writing |= isinstance(flags, int) and bool(flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND))
            if writing:raise PermissionError('Synonym source and software are read-only')
            if not any(path == root or path.is_relative_to(root) for root in roots):
                raise PermissionError('Read outside explicit synonym inputs')
        elif event in ('os.remove','os.rmdir','os.mkdir','os.rename','os.replace','os.link','os.symlink','os.chmod','os.utime'):
            raise PermissionError('Synonym reader cannot mutate files')
        elif event in ('socket.connect','socket.getaddrinfo'):
            raise PermissionError('Synonym reader is offline')
    sys.addaudithook(audit)

def run(reader, binding, action, payload):
    allowed = {'term','limit','offset','normalization'}
    if not isinstance(payload, dict) or set(payload)-allowed:raise ValueError('Use term, limit, offset and normalization only')
    result = reader.query(payload.get('term'), payload.get('limit',50), payload.get('offset',0),
                          payload.get('normalization','legacy_python_lower'), binding)
    if action == 'export':
        fields = ['cid','synonym','lookup_key','normalization','relation','source_original_sha256',
                  'derived_file','parquet_row_0based','derived_file_sha256','chemical_identity_merge_performed']
        stream = io.StringIO(newline=''); writer = csv.DictWriter(stream, fieldnames=fields, lineterminator='\n')
        writer.writeheader()
        for match in result['matches']:
            locator = match['derived_locator']
            row = {key:match[key] for key in ('cid','synonym','lookup_key','relation','source_original_sha256','chemical_identity_merge_performed')}
            row.update(normalization=result['normalization'], derived_file=locator['relative_path'],
                       parquet_row_0based=locator['parquet_row_0based'], derived_file_sha256=locator['file_sha256'])
            writer.writerow(row)
        result['csv'] = stream.getvalue(); result['export_scope'] = 'requested_page'
    return result

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--binding',required=True);parser.add_argument('--package',required=True)
    args=parser.parse_args(); reader, doc, index, ledger=load_reader(args.binding)
    # Import the pinned bundled dependency before enabling the declared-input guard.
    import duckdb
    request=json.loads(sys.stdin.buffer.read(65537))
    if request.get('action') not in ('query','export'):raise ValueError('Unsupported synonym action')
    readonly_guard(reader,args.package,index,args.binding)
    value=run(reader,args.binding,request['action'],request.get('payload',{}))
    body=json.dumps(dict(ok=True,value=value),ensure_ascii=False).encode('utf8')
    if len(body)>8*1024**2:raise ValueError('Result page exceeds 8 MiB; request a smaller limit')
    sys.stdout.buffer.write(body)

if __name__=='__main__':
    try:main()
    except Exception as error:
        sys.stdout.write(json.dumps(dict(ok=False,error=str(error),type=type(error).__name__,not_a_negative_result=True),ensure_ascii=False))
        raise SystemExit(2)

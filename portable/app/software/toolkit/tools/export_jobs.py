"""Local, disk-backed exports. Catalog input remains read-only."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import queue
import sqlite3
import threading
import time
import uuid
import zipfile
import os,stat,sys,types
from contextlib import contextmanager
from pathlib import Path


class ExportCancelled(Exception):
    pass


CSV_FIELDS = ['collection', 'record_id', 'name', 'value', 'unit', 'species', 'support_type', 'record_json']


def csv_record(kind, row):
    return dict(collection=kind,
        record_id=safe_cell(row.get('record_id') or row.get('source_id') or row.get('gene_id') or row.get('protein_id') or row.get('pathway_id')),
        name=safe_cell(row.get('name') or row.get('preferred_name') or row.get('property_name')),
        value=safe_cell(row.get('value') if row.get('value') is not None else row.get('value_text')),
        unit=safe_cell(row.get('unit')), species=safe_cell(row.get('species') or row.get('scientific_name')),
        support_type=row.get('support_type'), record_json=json.dumps(row, ensure_ascii=False))


def safe_cell(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.startswith(('=', '+', '-', '@')):
        return "'" + value
    return value



# One lock even if hosts import this candidate under different module names.
_quota_module=types.ModuleType('_ordinary_export_process_quota_v1')
_quota_module.lock=threading.RLock()
PROCESS_QUOTA_LOCK=sys.modules.setdefault('_ordinary_export_process_quota_v1',_quota_module).lock
class ExportQuotaError(OSError):pass
def native(path):
    path=Path(path).absolute();text=str(path)
    return Path('\\\\?\\'+text) if os.name=='nt' and not text.startswith('\\\\?\\') else path
def allocated(size):return max(4096,((size+4095)//4096)*4096)
class BoundedFile(io.BufferedIOBase):
    """Unbuffered on-disk writes, checked before every byte/ZIP seek growth."""
    def __init__(self,owner,raw):super().__init__();self.owner=owner;self.raw=raw
    def writable(self):return True
    def readable(self):return False
    def seekable(self):return True
    def tell(self):return self.raw.tell()
    def seek(self,*args):return self.raw.seek(*args)
    def flush(self):
        if not self.raw.closed:self.raw.flush()
    def write(self,data):
        if not isinstance(data,(bytes,bytearray,memoryview)):raise TypeError('Binary bytes required')
        with PROCESS_QUOTA_LOCK:
            old=os.fstat(self.raw.fileno()).st_size
            new=max(old,self.raw.tell()+len(data))
            self.owner._quota(allocated(new)-allocated(old))
            n=self.raw.write(data);self.raw.flush()
            if n!=len(data):raise OSError('Incomplete bounded write')
            return n
    def truncate(self,size=None):
        with PROCESS_QUOTA_LOCK:
            size=self.tell() if size is None else size
            old=os.fstat(self.raw.fileno()).st_size
            self.owner._quota(max(0,allocated(size)-allocated(old)))
            return self.raw.truncate(size)
    def close(self):
        if not self.closed:
            try:super().close()
            finally:self.raw.close()


class ExportJobs:
    """One local export worker; repeated requests reuse their existing job."""

    def __init__(self, api, output_root, catalog_path, reserve=None):
        self.api = api
        self.root = native(output_root)
        if reserve is not None and not callable(reserve):raise TypeError('reserve must be callable or None')
        self.reserve=reserve
        self._mkdir(self.root,parents=True)
        self.catalog_path = Path(catalog_path).resolve()
        # A restarted reader can expose a different physical library under
        # the same virtual catalog path. Keep earlier downloads by job ID.
        self.session = uuid.uuid4().hex
        self.lock = threading.RLock()
        self.jobs = {}
        self.cancelled = set()
        self.pending = queue.Queue()
        self.support = {}
        for manifest in self.root.glob('*/job.json'):
            try:
                job = json.loads(manifest.read_text(encoding='utf-8'))
                self._job_folder(job)
                if manifest.parent.name!=job['id']:raise ValueError('Stored job location differs')
                if job['status'] in ('queued', 'running'):
                    job.update(status='error', error='服务已重启，请重新生成。已写入的临时文件保留在本机。')
                self.jobs[job['id']] = job
                self._save(job)
            except (OSError, ValueError, KeyError):
                continue
        threading.Thread(target=self._worker, daemon=True, name='catalog-export').start()


    def _path(self,path):
        path=native(path)
        if not path.is_relative_to(self.root) or '..' in path.parts:raise PermissionError('Outside explicit export cache')
        for p in reversed((path,*path.parents)):
            try:info=p.lstat()
            except FileNotFoundError:continue
            if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&1024:raise PermissionError('Linked export path refused')
            if stat.S_ISREG(info.st_mode) and info.st_nlink!=1:raise PermissionError('Hard-linked export member refused')
        return path
    def _quota(self,incoming=0):
        if type(incoming)is not int or incoming<0:raise ValueError('Nonnegative byte reserve required')
        if self.reserve is None:return None  # Legacy behavior only; ordinary host always injects reserve.
        value=self.reserve(incoming)
        if not isinstance(value,dict):raise ExportQuotaError('Invalid aggregate budget snapshot')
        used=value.get('used_upper_bytes');limit=value.get('limit_bytes')
        if type(used)is not int or type(limit)is not int or not 0<=used<=limit:raise ExportQuotaError('Invalid used/limit budget snapshot')
        rounded=((incoming+4095)//4096)*4096
        factor=value.get('peak_headroom_factor')
        reserved=value.get('reserved_bytes')
        if factor is not None:
            if type(factor)is not int or factor<2:raise ExportQuotaError('Explicit headroom must be >=2')
            expected=rounded*factor
            if reserved is None:reserved=expected
            elif reserved<expected:raise ExportQuotaError('Reported reserve differs from headroom')
        if rounded and (type(reserved)is not int or reserved<rounded*2):raise ExportQuotaError('Callback must report actual reserved_bytes or explicit headroom')
        if not rounded:reserved=0 if reserved is None else reserved
        if type(reserved)is not int or reserved<0 or used+reserved>limit:raise ExportQuotaError('Aggregate export budget exceeded before write')
        self.last_quota=dict(value)
        return value
    def _mkdir(self,path,parents=False):
        with PROCESS_QUOTA_LOCK:
            path=self._path(path);missing=[];p=path
            while not p.exists():missing.append(p);p=p.parent
            self._quota(len(missing)*4096)
            path.mkdir(parents=parents,exist_ok=True)
    @contextmanager
    def _binary(self,path):
        with PROCESS_QUOTA_LOCK:
            path=self._path(path);self._quota(4096)
            raw=path.open('xb',buffering=0)
        stream=BoundedFile(self,raw)
        try:yield stream
        finally:stream.close()
    @contextmanager
    def _text(self,path,encoding='utf-8',newline=None):
        with self._binary(path) as binary:
            text=io.TextIOWrapper(binary,encoding=encoding,newline=newline,write_through=True)
            try:yield text
            finally:text.close()
    def _job_folder(self,job):
        identifier=job.get('id');fmt=job.get('format')
        if not isinstance(identifier,str) or len(identifier)!=32 or any(c not in '0123456789abcdef' for c in identifier):raise ValueError('Invalid stored job ID')
        if fmt not in ('csv','sql','xlsx') or job.get('filename')!='catalog-selection.'+fmt:raise ValueError('Invalid stored job filename/format')
        return self._path(self.root/identifier)
    def _replace(self,temporary,target,preserve_existing=False):
        with PROCESS_QUOTA_LOCK:
            temporary=self._path(temporary);target=self._path(target);self._quota(4096)
            if target.exists() and not preserve_existing:raise FileExistsError('Existing export retained; overwrite refused')
            # job.json is owned mutable job state; retain its original atomic update semantics.
            temporary.replace(target)
    def _save(self,job):
        with PROCESS_QUOTA_LOCK:
            folder=self._job_folder(job);self._mkdir(folder)
            target=folder/'job.json';temporary=folder/('job.json.tmp-'+uuid.uuid4().hex)
            with self._text(temporary) as stream:stream.write(json.dumps(job,ensure_ascii=False,indent=2))
            self._replace(temporary,target,preserve_existing=True)


    def _save_best_effort(self, job):
        try:
            self._save(job)
        except OSError as error:
            job['persistence_error'] = str(error)

    def create(self, args, format, *, direct=False):
        if format not in ('csv', 'xlsx', 'sql'):
            raise ValueError('Unsupported export format')
        args = dict(args or {})
        for key in ('limit', 'offset', 'scope', 'page', 'page_size'):
            args.pop(key, None)
        # Preserve explicit row limits on direct download URLs. The full
        # background export action deliberately requests every matching row.
        take = str(args.get('take','all')) if direct else 'all'
        if take in ('all','unlimited','0',''):
            take = 'all'
        elif not take.isascii() or not take.isdecimal() or len(take)>18 or int(take)<1:
            raise ValueError('Record count must be positive, or all')
        args['take'] = take
        signature = hashlib.sha256(json.dumps([self.session, str(self.catalog_path), format, args], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        with self.lock:
            for old in self.jobs.values():
                if old.get('signature') == signature and old['status'] in ('queued', 'running', 'complete'):
                    if old['status'] != 'complete' or (self.root / old['id'] / old['filename']).is_file():
                        return dict(old)
            job = dict(id=uuid.uuid4().hex, signature=signature, format=format, args=args,
                       filename='catalog-selection.' + format, status='queued', records=0,
                       bytes=None, error='', created_at=time.time())
            self.jobs[job['id']] = job
            self._save(job)
            self.pending.put(job['id'])
            return dict(job)

    def get(self, job_id):
        with self.lock:
            if job_id not in self.jobs:
                raise KeyError('Unknown export job')
            return dict(self.jobs[job_id])

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs[job_id]
            if job['status'] in ('queued', 'running'):
                self.cancelled.add(job_id)
                job['cancel_requested'] = True
                if job['status'] == 'queued':
                    job['status'] = 'cancelled'
                self._save(job)
            return dict(job)

    def file(self, job_id):
        if job_id.startswith('support-'):
            if not self.support:
                self.metadata()
            if job_id not in self.support:
                raise KeyError('Unknown supporting file')
            return self.support[job_id]
        job = self.get(job_id)
        if job['status'] != 'complete':
            raise ValueError('The export is not ready to download')
        path = self._path(self.root / job_id / job['filename'])
        if not path.is_relative_to(self.root) or not path.is_file():
            raise ValueError('The export file is unavailable')
        return path

    def _check_cancel(self, job):
        if job['id'] in self.cancelled:
            raise ExportCancelled()

    def _rows(self, job):
        for part in self.api.iter_batches(job['args']):
            self._check_cancel(job)
            for row in part['batch']['matches']:
                self._check_cancel(job)
                yield part['kind'], row
                job['records'] += 1
            with self.lock:
                self._save(job)

    def _worker(self):
        while True:
            job_id = self.pending.get()
            job = self.jobs[job_id]
            try:
                self._check_cancel(job)
                with self.lock:
                    job.update(status='running', started_at=time.time())
                    self._save(job)
                partial = self.root / job_id / (job['filename'] + '.partial')
                getattr(self, '_write_' + job['format'])(job, partial)
                self._check_cancel(job)
                self._verify(job, partial)
                self._check_cancel(job)
                final = partial.with_suffix('')
                self._replace(partial,final)
                with self.lock:
                    job.update(status='complete', bytes=final.stat().st_size, finished_at=time.time(),
                               download_url='/api/workspace/export-file?id=' + job_id)
                    self._save(job)
            except ExportCancelled:
                with self.lock:
                    job.update(status='cancelled', finished_at=time.time())
                    self._save_best_effort(job)
            except Exception as error:
                with self.lock:
                    job.update(status='error', error=str(error), finished_at=time.time())
                    self._save_best_effort(job)
            finally:
                self.pending.task_done()

    def _write_csv(self, job, path):
        with self._text(path,encoding='utf-8-sig',newline='') as output:
            writer = csv.DictWriter(output, CSV_FIELDS)
            writer.writeheader()
            for kind, row in self._rows(job):
                writer.writerow(csv_record(kind, row))

    def _write_sql(self, job, path):
        with self._text(path,encoding='utf-8',newline='\n') as output:
            output.write('BEGIN;\nCREATE TABLE IF NOT EXISTS catalog_records(collection TEXT, record_json TEXT);\n')
            for kind, row in self._rows(job):
                payload = json.dumps(row, ensure_ascii=False).replace("'", "''")
                output.write("INSERT INTO catalog_records VALUES ('" + kind.replace("'", "''") + "','" + payload + "');\n")
            output.write('COMMIT;\n')

    def _write_xlsx(self, job, path):
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
        from openpyxl.worksheet._writer import WorksheetWriter
        owner=self
        class LocalWorksheetWriter(WorksheetWriter):
            def get_stream(self):
                from openpyxl.worksheet._writer import xmlfile,SHEET_MAIN_NS
                with owner._binary(Path(self.out)) as stream:
                    with xmlfile(stream) as xf:
                        with xf.element('worksheet',xmlns=SHEET_MAIN_NS):
                            try:
                                while True:
                                    element=(yield)
                                    if element is True:yield xf
                                    elif element is not None:xf.write(element)
                            except GeneratorExit:pass
            def cleanup(self):
                # This runtime protects files from deletion. Keep this job-owned
                # worksheet staging file with its export; do not relax that guard.
                return None
        workbook = Workbook(write_only=True)
        fields = ['record_id', 'source_id', 'name', 'chemical_name', 'property_name', 'value', 'value_text', 'unit', 'species', 'scientific_name', 'support_type', 'source_url', 'record_json']
        # A versioned page can supply native, named source fields. The legacy
        # catalog writer retains its established layout when no schema is set.
        if getattr(self,'page_fields',None):
            fields=list(self.page_fields)+['record_json']
        sheets = {}
        temporary = path.parent / 'worksheet-parts'
        self._mkdir(temporary)

        def append(kind, headers, values):
            state = sheets.setdefault(kind, [None, 0, 0])
            if state[0] is None or state[1] >= 1048575:
                state[2] += 1
                sheet = workbook.create_sheet((kind[:24] + '_' + str(state[2]))[:31])
                # Keep worksheet staging on the same local data disk, without changing global temp settings.
                sheet._writer = LocalWorksheetWriter(sheet, out=str(temporary / (sheet.title + '.xml')))
                sheet.append(headers)
                state[0], state[1] = sheet, 0
            cells = []
            for value in values:
                if isinstance(value, str):
                    cell = WriteOnlyCell(state[0], value=value)
                    cell.data_type = 's'
                    cells.append(cell)
                else:
                    cells.append(value)
            state[0].append(cells)
            state[1] += 1

        try:
            for kind, row in self._rows(job):
                values = []
                for field in fields:
                    value = json.dumps(row, ensure_ascii=False) if field == 'record_json' else row.get(field)
                    if isinstance(value, (dict, list)):
                        value = json.dumps(value, ensure_ascii=False)
                    if isinstance(value, str) and len(value) > 32000:
                        key = row.get('record_id') or row.get('source_id') or row.get('gene_id') or row.get('protein_id')
                        for start in range(0, len(value), 32000):
                            append('long_fields', ['record_id', 'field', 'part', 'text'], [key, field, start // 32000 + 1, value[start:start + 32000]])
                        value = 'See long_fields: ' + str(key) + ' / ' + field
                    values.append(value)
                append(kind, fields, values)
            if not sheets:
                append('records', fields, [])
            with self._binary(path) as archive_stream:workbook.save(archive_stream)
        except Exception:
            for sheet in workbook.worksheets:
                try:
                    sheet.close()
                except Exception:
                    pass
            raise

    def _verify(self, job, path):
        if not path.is_file() or not path.stat().st_size:
            raise ValueError('Export produced no file')
        if job['format'] == 'xlsx':
            with zipfile.ZipFile(path) as archive:
                bad = archive.testzip()
                if bad:
                    raise ValueError('XLSX CRC verification failed: ' + bad)
            from openpyxl import load_workbook
            with path.open('rb') as stream:
                workbook = load_workbook(stream, read_only=True)
                try:
                    for sheet in workbook:
                        next(sheet.iter_rows(values_only=True), None)
                finally:
                    workbook.close()
        elif job['format'] == 'csv':
            with path.open(encoding='utf-8-sig', newline='') as stream:
                reader = csv.DictReader(stream)
                first = next(reader, None)
                if first:
                    json.loads(first['record_json'])
        else:
            # Restore a small real sample; the complete output retains its transaction footer.
            connection = sqlite3.connect(':memory:')
            try:
                with path.open(encoding='utf-8') as stream:
                    for number, line in enumerate(stream):
                        connection.execute(line)
                        if number >= 5:
                            break
                for (payload,) in connection.execute('SELECT record_json FROM catalog_records LIMIT 3'):
                    json.loads(payload)
                with path.open('rb') as stream:
                    stream.seek(max(0, path.stat().st_size - 32))
                    if not stream.read().rstrip().endswith(b'COMMIT;'):
                        raise ValueError('SQL export is incomplete')
            finally:
                connection.close()
        job['verification'] = 'file_readback_passed'

    def metadata(self):
        """Create small support artifacts once; their bytes and downloads share the same files."""
        with self.lock:
            if not self.support:
                from catalog_queries import Catalog, ro
                directory = self.root / 'supporting'
                self._mkdir(directory)
                dictionary = io.StringIO(newline='')
                writer = csv.writer(dictionary)
                writer.writerow(['store', 'table', 'field', 'type', 'required', 'primary_key'])
                schema = io.StringIO()
                with Catalog(self.catalog_path) as catalog:
                    stores = {key: value for key, value in catalog.paths.items() if value.suffix == '.sqlite3'}
                for name, path in stores.items():
                    connection = ro(path)
                    try:
                        for table, sql, kind in connection.execute('SELECT name,sql,type FROM sqlite_master WHERE sql IS NOT NULL ORDER BY type,name'):
                            if kind == 'table':
                                for field in connection.execute('PRAGMA table_info("' + table.replace('"', '""') + '")'):
                                    writer.writerow([name, table, field[1], field[2], field[3], field[5]])
                            if name == 'fish_database':
                                schema.write('-- ' + name + '\n' + sql + ';\n\n')
                    finally:
                        connection.close()
                contents = {
                    'dictionary': ('data-dictionary.csv', ('\ufeff' + dictionary.getvalue()).encode()),
                    'schema': ('schema.sql', ('\ufeff' + schema.getvalue()).encode()),
                    'manifest': ('catalog-files.json', json.dumps(self.api.files(), ensure_ascii=False, indent=2).encode()),
                }
                for key, (filename, body) in contents.items():
                    path = directory / filename
                    with PROCESS_QUOTA_LOCK:
                        if path.exists():
                            self._path(path)
                            if path.read_bytes()!=body:
                                revision=directory/('revision-'+hashlib.sha256(body).hexdigest())
                                self._mkdir(revision)
                                path=revision/filename
                        if path.exists():
                            self._path(path)
                            if path.read_bytes()!=body:raise FileExistsError('Supporting revision content differs; existing file retained')
                        else:
                            with self._binary(path) as stream:stream.write(body)
                        self.support['support-' + key] = path
            return {key.removeprefix('support-'): dict(filename=path.name, bytes=path.stat().st_size,
                    path='/api/workspace/export-file?id=' + key) for key, path in self.support.items()}

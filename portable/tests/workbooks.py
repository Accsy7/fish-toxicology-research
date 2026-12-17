"""Produce tiny fixtures through the desktop package's real export worker."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time

from openpyxl import load_workbook


sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app/software/toolkit/tools'))
from export_jobs import ExportJobs


class Species:
    def __init__(self, identifier):
        self.identifier=identifier

    def iter_batches(self, request):
        assert request['kind']=='species' and request['term']=='Oryzias melastigma'
        rows=[dict(scientific_name=request['term'],taxon_id=self.identifier,name="Fish's name")]
        rows.extend(dict(scientific_name='Other',taxon_id=i) for i in range(9))
        take=request.get('take','all')
        yield dict(kind='species',batch={'matches':rows if take=='all' else rows[:int(take)]})


def reserve(size):
    return dict(used_upper_bytes=0,limit_bytes=1024**3,peak_headroom_factor=2)


def export(jobs,form,direct=True):
    args={'kind':'species','term':'Oryzias melastigma','take':'5'}
    job=jobs.create(args,form,direct=direct)
    deadline=time.monotonic()+25
    while job['status'] in ('running','queued'):
        if time.monotonic()>deadline:
            raise TimeoutError('export')
        time.sleep(.05)
        job=jobs.get(job['id'])
    if job['status']!='complete':
        raise ValueError(job.get('error'))
    assert job['records']==(5 if direct else 10)
    assert job['verification']=='file_readback_passed'
    return jobs.file(job['id'])


def generate(destination):
    with tempfile.TemporaryDirectory(dir=destination) as work:
        root=Path(work)
        previous=None
        for name,identifier in (('fixture',734),('wrong',71)):
            jobs=ExportJobs(Species(identifier),root/'exports',root/'same-catalog',reserve=reserve)
            xlsx=export(jobs,'xlsx')
            assert xlsx!=previous and export(jobs,'xlsx')==xlsx
            previous=xlsx
            with xlsx.open('rb') as source:
                book=load_workbook(source,read_only=True)
                try:
                    rows=list(book.active.values)
                    assert len(rows)==6
                    assert json.loads(rows[1][-1])['taxon_id']==identifier
                finally:
                    book.close()
            shutil.copyfile(xlsx,destination/(name+'.xlsx'))
            shutil.copyfile(export(jobs,'sql'),destination/(name+'.sql'))
            if name=='fixture':
                assert export(jobs,'xlsx',direct=False)!=xlsx
            try:
                jobs.create({'take':'-1'},'xlsx',direct=True)
            except ValueError:
                pass
            else:
                raise AssertionError('invalid take accepted')
        print('PASS: real writer, limited and full rows, session-scoped reuse, matching and wrong files')


if __name__=='__main__':
    generate(Path.cwd())

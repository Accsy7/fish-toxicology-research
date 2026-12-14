"""Use the portable synonym index and read-only worker without a Windows package."""
import argparse
import csv
import io
import json
from pathlib import Path
import sys
import tempfile

APP = Path(__file__).resolve().parent/'app'
sys.path.insert(0,str(APP))
import current_synonyms as synonyms


def query(index, term, limit, offset, export=False):
    binding = synonyms.files.safe(index/'synonym-binding.json')
    return synonyms.invoke(binding,'export' if export else 'query',
                           {'term':term,'limit':limit,'offset':offset,'normalization':'index_duckdb_lower'},
                           interpreter=sys.executable)


def build(source, output, expected=None):
    source = synonyms.files.safe(source)
    output = synonyms.files.safe(output)
    if output.exists():
        raise FileExistsError('Index destination already exists. Use query or select a new path.')
    sha = synonyms.digest(source)
    if expected is not None and sha!=expected.lower():
        raise ValueError('Input SHA-256 mismatch. Nothing was built.')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='.index-') as work:
        stage = Path(work)/'index'
        result = synonyms.build(source,sha,stage,public_source=None)
        term = synonyms.first_term(stage/'synonym-binding.json')
        if not query(stage,term,1,0)['matches'] or synonyms.digest(source)!=sha:
            raise ValueError('Failed to read back the index or input changed during the build.')
        if output.exists():
            raise FileExistsError('Destination appeared during the build.')
        stage.rename(output)
    return {'files':result['files'],'rows':result['source_rows'],'source_sha256':sha,
            'expected_digest_supplied':expected is not None}


def save_csv(path, data):
    # Source names may begin with characters interpreted as spreadsheet formulas.
    # Keep the raw value in the JSON response and escape only spreadsheet output.
    path = synonyms.files.safe(path)
    with path.open('x',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream)
        for row in csv.reader(io.StringIO(data)):
            writer.writerow(["'"+s if s.lstrip().startswith(('=','+','-','@')) else s for s in row])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(required=True,dest='command')
    create=commands.add_parser('build',help='Build from a local gzip containing CID, tab, name (no header)')
    create.add_argument('source',type=Path)
    create.add_argument('output',type=Path)
    create.add_argument('--sha256',help='Expected SHA-256 of the gzip')
    lookup=commands.add_parser('query',help='Read a page from a local index')
    lookup.add_argument('index',type=Path)
    lookup.add_argument('term')
    lookup.add_argument('--limit',type=int,default=50)
    lookup.add_argument('--offset',type=int,default=0)
    lookup.add_argument('--csv',type=Path,help='Write this page to a new CSV')
    args=parser.parse_args()
    if args.command=='build':
        value=build(args.source,args.output,args.sha256)
    else:
        value=query(args.index,args.term,args.limit,args.offset,bool(args.csv))
        if args.csv:
            save_csv(args.csv,value.pop('csv'))
    print(json.dumps(value,ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        main()
    except (OSError,RuntimeError,ValueError,KeyError,ImportError) as error:
        raise SystemExit(str(error)) from None

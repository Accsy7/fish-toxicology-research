"""Make current PubChem property and random-access indexes in one inflation pass."""
import csv
import json
import re
import sys
from pathlib import Path

FIELDS = ('cid', 'name', 'formula', 'smiles', 'inchikey', 'inchi', 'molecular_weight', 'exact_mass', 'has_carbon')
TAGS = (b'PUBCHEM_COMPOUND_CID', b'PUBCHEM_IUPAC_NAME', b'PUBCHEM_MOLECULAR_FORMULA',
        b'PUBCHEM_SMILES', b'PUBCHEM_IUPAC_INCHIKEY', b'PUBCHEM_IUPAC_INCHI', b'PUBCHEM_MOLECULAR_WEIGHT',
        b'PUBCHEM_EXACT_MASS')
EXTRACT = re.compile(rb'^>[^\r\n<]*<(' + b'|'.join(TAGS) + rb')>[^\r\n]*\r?\n([^\r\n]+)', re.M)
CARBON = re.compile(r'C(?=[0-9A-Z\[]|$)')
RECORD = re.compile(rb'(?m)^\$\$\$\$\r?\n')


def build(app, source, stage):
    kit = app / 'addons/originals'
    sys.path[:0] = [str(kit/'vendor'), str(kit/'native/sdf')]
    import duckdb
    import indexed_gzip
    from sdf_source_adapter import PythonOnlyFile

    stem = source.name.removesuffix('.sdf.gz')
    lo, hi = map(int, stem.split('_')[1:])
    size = source.stat().st_size
    stage.mkdir(parents=True, exist_ok=True)
    scratch = stage/'fields.csv'
    count = offset = previous = 0
    first_cid = 0
    tail = b''
    with (source.open('rb') as raw, scratch.open('w', encoding='utf8', newline='') as csv_file,
          indexed_gzip.IndexedGzipFile(fileobj=PythonOnlyFile(raw, size), spacing=16*1024**2,
              readbuf_size=8*1024**2, skip_crc_check=False) as stream):
        writer = csv.writer(csv_file)
        writer.writerow((*FIELDS, 'offset', 'length'))
        while chunk := stream.read(4*1024**2):
            buf = tail + chunk
            begin = 0
            for marker in RECORD.finditer(buf):
                record = buf[begin:marker.start()]
                # The title line is also the CID, but use the official SDF tag.
                end_mol = record.find(b'M  END')
                props = dict(EXTRACT.findall(record, max(0,end_mol)))
                cid = int(props[TAGS[0]])
                if not lo <= cid <= hi or cid <= previous:
                    raise ValueError('SDF 中 CID 的范围或次序与官方分片不符。')
                fields = [props[k].decode('utf8').strip() if k in props else None for k in TAGS[1:]]
                length = marker.end() - begin
                writer.writerow((cid, *fields, bool(CARBON.search(fields[1] or '')), offset, length))
                offset += length
                count += 1
                first_cid = first_cid or cid
                previous = cid
                begin = marker.end()
            tail = buf[begin:]
            if len(tail)>32*1024**2 or offset>128*1024**3:
                raise ValueError('SDF 记录或分片解压大小异常。')
        if tail or not count:
            raise ValueError('SDF 原始记录结尾或数量异常。')
        with (stage/'offsets.gzidx').open('wb') as sink:
            stream.export_index(fileobj=sink)
    types = ('BIGINT','VARCHAR','VARCHAR','VARCHAR','VARCHAR','VARCHAR','DOUBLE','DOUBLE','BOOLEAN','BIGINT','BIGINT')
    with duckdb.connect(str(stage/'fields.duckdb'), config={'threads':2, 'autoinstall_known_extensions':False,
                'autoload_known_extensions':False}) as db:
        db.execute("SET memory_limit='512MB'")
        db.read_csv(str(scratch), columns=dict(zip((*FIELDS,'offset','length'),types)), header=True,
                    delimiter=',', quotechar='"', escapechar='"', parallel=False).create('molecules')
        db.sql('SELECT '+','.join(FIELDS)+' FROM molecules ORDER BY cid').write_parquet(
            str(stage/'properties.parquet'), compression='zstd', row_group_size=65536)
        db.sql('SELECT cid,"offset",length FROM molecules ORDER BY cid').write_parquet(
            str(stage/'offsets.parquet'), compression='zstd', row_group_size=65536)
        for filename in ('properties.parquet','offsets.parquet'):
            observed=db.execute('SELECT count(*),min(cid),max(cid) FROM read_parquet(?)',
                                [str(stage/filename)]).fetchone()
            if observed != (count, first_cid, previous):
                raise ValueError('Parquet 回读行数或边界 CID 不一致。')
    return {'records':count, 'uncompressed_bytes':offset,'first_cid':first_cid,'last_cid':previous}


if __name__ == '__main__':
    app, source, stage = map(Path,sys.argv[1:])
    result=build(app,source,stage)
    (stage/'build.json').write_text(json.dumps(result), encoding='utf8')

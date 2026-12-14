"""Portable DuckDB projection of the current PubChem BioAssay Extras exports."""
import gzip
import json
import sys
from pathlib import Path

ACTIVITY_FIELDS=('AID','SID','SID Group','CID','Activity Outcome','Activity Name','Activity Qualifier',
                 'Activity Value','Activity Unit','Protein Accession','Gene ID','Target TaxID','PMID')
ASSAY_FIELDS=('AID','BioAssay Name','Deposit Date','Modify Date','Source Name','Source ID',
              'Substance Type','Outcome Type','Project Category','BioAssay Group','BioAssay Types',
              'Protein Accessions','UniProts IDs','Gene IDs','Target TaxIDs','Taxonomy IDs','Cell IDs',
              'Number of Tested SIDs','Number of Active SIDs','Number of Tested CIDs','Number of Active CIDs')
BUCKETS=64


def table(conn,name,file,columns):
    with gzip.open(file,'rt',encoding='utf-8-sig',newline='') as stream:
        names=tuple(stream.readline(16384).rstrip('\r\n').split('\t'))
    if names!=columns:
        raise ValueError('PubChem 官方字段有变，请更新读取器：'+file.name)
    conn.read_csv(str(file),header=True,columns={c:'VARCHAR' for c in columns},delimiter='\t',
                  quotechar='',escapechar='',parallel=False,strict_mode=True).create_view(name)


def build(raw,stage):
    import duckdb
    with duckdb.connect(config={'threads':2,'autoinstall_known_extensions':False,
                                'autoload_known_extensions':False}) as db:
        db.execute("SET memory_limit='768MB'")
        db.execute("SET preserve_insertion_order=true")
        db.execute('SET temp_directory=?',[str(stage/'work')])
        table(db,'source_assays',raw/'bioassays.tsv.gz',ASSAY_FIELDS)
        table(db,'source_revoked',raw/'RevokedAids.gz',('BioAssay AID',))
        table(db,'source_activities',raw/'bioactivities.tsv.gz',ACTIVITY_FIELDS)
        # Keep original columns and revoked records; interpret the assay name and
        # types with the existing project's assay classification expressions.
        db.sql('''SELECT "BioAssay AID" AS AID FROM source_revoked''').write_parquet(
            str(stage/'revoked.parquet'),compression='zstd')
        db.sql('''SELECT *,
            CASE WHEN regexp_matches(coalesce("BioAssay Name",'')||' '||coalesce("BioAssay Types",''),
                   '(?i)(in silico|computational prediction|QSAR|predicted activit|predicted toxic|docking score)')
                 THEN 'model_prediction'
                 WHEN regexp_matches(coalesce("BioAssay Types",''),
                   '(?i)(In vitro|In vivo|Cell-based|Biochemical|Organism-based|RNAi)') THEN 'experimental'
                 ELSE 'pending_verification' END AS support_type FROM source_assays''').write_parquet(
            str(stage/'assays.parquet'),compression='zstd')
        totals={}
        for name in ('revoked','assays'):
            rows,distinct=db.execute('SELECT count(*),count(DISTINCT AID) FROM read_parquet(?)',
                                      [str(stage/(name+'.parquet'))]).fetchone()
            if not rows or rows!=distinct:
                raise ValueError('PubChem 目录含空或重复 AID：'+name)
            totals[name]=rows
        # Streaming COPY reads the gzip only once. AID follows source order;
        # CID partition pruning avoids scanning the complete activity table.
        db.execute('''COPY (SELECT *, row_number() OVER ()+1 AS source_row,
                      coalesce(try_cast(CID AS BIGINT)%64,-1)::SMALLINT AS cid_bucket
                      FROM source_activities) TO ?
                      (FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY(cid_bucket),
                       ROW_GROUP_SIZE 65536)''',[str(stage/'activities')])
        parts=[str(p) for p in (stage/'activities').glob('cid_bucket=*/*.parquet')]
        if not parts:raise ValueError('当前活性表没有生成任何分区。')
        rows,first,last=db.execute('SELECT count(*),min(source_row),max(source_row) FROM read_parquet(?)',
                                   [parts]).fetchone()
        if not rows or first!=2 or last!=rows+1:
            raise ValueError('当前活性行数、源文件行号覆盖不一致。')
        totals['activities']=rows
        totals['partitions']=len(parts)
        (stage/'rows.json').write_text(json.dumps(totals),encoding='utf8')
    return totals


if __name__=='__main__':
    app,raw,stage=map(Path,sys.argv[1:])
    sys.path.insert(0,str(app))
    build(raw,stage)

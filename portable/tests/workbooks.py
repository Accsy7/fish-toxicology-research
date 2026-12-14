"""Generate tiny inline-string workbooks in the runner's temporary directory."""
import json
from openpyxl import Workbook

for name,identifier in [('fixture',734),('wrong',71)]:
    book=Workbook(write_only=True)
    sheet=book.create_sheet('species_1')
    sheet.append(['record_json'])
    sheet.append([json.dumps({'taxon_id':identifier,'scientific_name':'Oryzias melastigma'})])
    book.save(name+'.xlsx')

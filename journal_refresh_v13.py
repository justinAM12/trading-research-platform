"""Trading Research Platform v1.3 — safe, append-only journal refresh.

Reads the existing Trades sheet with artifact_tool, preserves setup-vs-ticket
cardinality, and refuses to silently rewrite historic journal records.

Dry-run by default. Apply creates timestamped backups then atomically replaces
processed journal/context/details CSVs. Historical research outputs are NOT
recomputed, overwritten, or represented as current when new rows are added.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from typing import Optional

CORE_FIELDS = [
    'excel_row','date','pair','side','raw_setup','primary_setup','entry_family',
    'llpb_refinement','four_hour','spike','daily_spike','wsc','idf','iwf','dbe',
    'trade_role','trade_management','realised_r','premise_outcome','r_flag',
    'atr_or_fib','included_in_main_analysis','exclusion_reason','broker_ticket_ids',
]
CONTEXT_FIELDS = [
    'excel_row','source_date','source_pair','source_setup','source_side',
    'trigger_closed_through','onside_after_5hc','atr_reset','trend_direction',
    'with_trend','round_number','context_status',
]
DETAIL_FIELDS = [
    'excel_row','date','pair','raw_setup','side','entry_price','initial_sl',
    'initial_tp','exit_price','planned_r','realised_r','trade_management','notes',
]
PROTECTED = ('date','pair','side','raw_setup','trade_management','realised_r',
             'premise_outcome','r_flag','atr_or_fib')
EXPECTED_HEADERS = ('Date','Pair','Side (L/S)','Result (R Taken) [AUTO]','R flag')
TICKET_HEADERS = {'brokerticketids','brokerticketnumbers','ftmoticketids',
                  'ftmoticketnumbers','brokerexecutionids','ticketids',
                  'ticketnumbers','tradeticketids','mt4ticketids','brokerexecutionnumber',
                  'brokerexecutionnumbers','brokertradenumber','ftmoticket','ftmotickets'}


class RefreshError(ValueError):
    pass


def text(value: object) -> str:
    return '' if value is None else str(value).strip()


def yes(value: object) -> bool:
    return text(value).upper() in ('Y','YES','TRUE','1')


def number(value: object) -> str:
    if value is None or text(value) == '': return ''
    try:
        x = float(value)
    except (TypeError,ValueError):return text(value)
    if not math.isfinite(x): return ''
    return repr(x)


def serialize_date(value: object) -> str:
    if isinstance(value, datetime):return value.strftime('%Y-%m-%d 00:00:00')
    if isinstance(value, date):return value.strftime('%Y-%m-%d 00:00:00')
    if isinstance(value,(float,int)) and math.isfinite(value):
        try:return (datetime(1899,12,30)+timedelta(days=value)).strftime('%Y-%m-%d 00:00:00')
        except OverflowError:pass
    s=text(value)
    for fmt in ('%Y-%m-%d %H:%M:%S','%Y-%m-%d','%d/%m/%Y','%m/%d/%Y'):
        try:return datetime.strptime(s,fmt).strftime('%Y-%m-%d 00:00:00')
        except ValueError:pass
    raise RefreshError(f'Unrecognised Excel trade date: {s!r}')


def setup_features(raw: str) -> dict[str,str]:
    s=text(raw).upper()
    if 'LLPBC' in s:
        primary=family='LLPBC';llpb=False
    else:
        found=re.search(r'(?<!\w)([123])T',s)
        primary=f'{found.group(1)}T' if found else 'UNKNOWN'
        llpb='LLPB' in s
        family=(primary+'LLPB' if llpb and primary!='UNKNOWN' else primary)
    def boolstr(v:bool):return str(bool(v))
    return dict(primary_setup=primary,entry_family=family,llpb_refinement=boolstr(llpb),
        four_hour=boolstr('4HC' in s),
        spike=boolstr(bool(re.search(r'(?<![A-Z])(?:SC|SP|HSC|HSP)(?![A-Z])',s))),
        daily_spike=boolstr(bool(re.search(r'(?<![A-Z])(?:DSP|DSC|DSS)(?![A-Z])',s))),
        wsc=boolstr('WSC' in s),idf=boolstr('IDF' in s),
        iwf=boolstr('IWF' in s),dbe=boolstr('DBE' in s))


def canonical_ticket_ids(value: object) -> str:
    if value is None or text(value)=='':return ''
    s=text(value)
    if isinstance(value,float) and value.is_integer():s=str(int(value))
    parts=[p.strip() for p in re.split(r'[;,\n]+',s) if p.strip()]
    clean=[]
    for x in parts:
        if x.endswith('.0') and x[:-2].isdigit():x=x[:-2]
        if not re.fullmatch(r'[A-Za-z0-9_-]+(?::[A-Za-z0-9_-]+)?',x):
            raise RefreshError(f'Invalid broker ticket ID {x!r}; use digits or account:ticket, separated by semicolons.')
        if x not in clean: clean.append(x)
    return ';'.join(clean)


def xlsx_cells(path:Path,max_rows:int)->list[tuple[int,list]]:
    """Portable, read-only XLSX parser; handles cached formula values and shared strings.

    We intentionally do not evaluate formulas. A missing cached result is missing data,
    and an incomplete core trade is never counted as a completed result.
    """
    ns={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
        'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
        'p':'http://schemas.openxmlformats.org/package/2006/relationships'}
    try:
        with zipfile.ZipFile(path) as z:
            workbook=ET.fromstring(z.read('xl/workbook.xml'))
            matches=[x for x in workbook.findall('.//m:sheet',ns) if x.attrib.get('name')=='Trades']
            if not matches:raise RefreshError('Excel workbook has no Trades sheet.')
            rid=matches[0].attrib.get('{'+ns['r']+'}id')
            rels=ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
            targets={r.attrib['Id']:r.attrib['Target'] for r in rels.findall('p:Relationship',ns)}
            target=targets.get(rid)
            if not target:raise RefreshError('Cannot locate Trades sheet data.')
            if target.startswith('/'):
                sheet_path=target.lstrip('/')
            else:
                sheet_path=target if target.startswith('xl/') else 'xl/'+target
            try:
                raw_strings=ET.fromstring(z.read('xl/sharedStrings.xml'))
                shared=[''.join((t.text or '') for t in el.findall('.//m:t',ns))
                        for el in raw_strings.findall('m:si',ns)]
            except KeyError:shared=[]
            out=[]
            with z.open(sheet_path) as f:
                for event,node in ET.iterparse(f,events=('end',)):
                    if node.tag!='{'+ns['m']+'}row':continue
                    row_id=int(node.attrib.get('r','0'))
                    if not 1<=row_id<=max_rows:
                        node.clear();continue
                    vals=[None]*30
                    for c in node.findall('m:c',ns):
                        addr=c.attrib.get('r','')
                        ref=re.match(r'^([A-Z]+)',addr)
                        if not ref:continue
                        col=0
                        for letter in ref.group(1):col=col*26+ord(letter)-64
                        col-=1
                        if not 0<=col<30:continue
                        kind=c.attrib.get('t','')
                        v=c.find('m:v',ns)
                        raw=v.text if v is not None else None
                        if kind=='s':
                            try:value=shared[int(raw)]
                            except (ValueError,TypeError,IndexError):value=None
                        elif kind=='inlineStr':
                            value=''.join((x.text or '') for x in c.findall('.//m:t',ns))
                        elif raw is None:value=None
                        elif kind=='b':value=raw=='1'
                        elif kind in {'str','e','d'}:value=raw
                        else:
                            try:value=float(raw)
                            except (TypeError,ValueError):value=raw
                        vals[col]=value
                    out.append((row_id,vals))
                    node.clear()
            return out
    except zipfile.BadZipFile as exc:raise RefreshError('The Excel file is not a valid XLSX archive.') from exc
    except KeyError as exc:raise RefreshError('The Excel workbook is missing required XML files.') from exc
    except ET.ParseError as exc:raise RefreshError('The Excel workbook contains malformed XML.') from exc


def parse_excel_trades(path:Path,max_rows:int=1500)->tuple[list[dict],list[dict],list[dict]]:
    cells=xlsx_cells(path,max_rows)
    header=next((r for row_num,r in cells if row_num==1),None)
    if header is None:raise RefreshError('Excel Trades sheet contains no header row')
    hdr=[text(c) for c in header]
    for name in EXPECTED_HEADERS:
        if name not in hdr:raise RefreshError(f'Unexpected workbook header: {name!r} missing from Trades sheet.')
    if hdr[:4]!=['Date','Pair','Level Type / Setup (e.g., 1TLLPBC, 1T, 2T, 3T)','Side (L/S)']:
        raise RefreshError('Unexpected first four columns in Trades; refusing to guess field positions.')
    tickets=[i for i,name in enumerate(hdr) if re.sub('[^a-z0-9]','',name.lower()) in TICKET_HEADERS]
    if len(tickets)>1:raise RefreshError('Multiple broker-ticket columns detected in Trades sheet.')
    ticket_col=tickets[0] if tickets else None
    journal=[];contexts=[];details=[]
    for excel_row,r in cells:
        if excel_row==1:continue
        if all(text(x)=='' for x in r[:8]):continue
        numeric_date=isinstance(r[0],(int,float,date,datetime)) or bool(re.match(r'^\d{4}-\d{2}-\d{2}',text(r[0])))
        if not numeric_date:
            if text(r[1]) and text(r[2]) and text(r[3]).upper() in {'L','S'}:
                raise RefreshError(f'Row {excel_row} looks like a trade but date is invalid.')
            continue  # notes and commentary below trading records
        if text(r[3]).upper() not in {'L','S'} and not text(r[2]) and not text(r[4]) and not text(r[12]):
            continue  # dated note (not a trade)
        if text(r[0])=='' or text(r[1])=='':
            raise RefreshError(f'Partly populated trade at Excel row {excel_row}: missing date or pair')
        day=serialize_date(r[0]);p=text(r[1]).upper();side=text(r[3]).upper()
        if side not in {'L','S'}:raise RefreshError(f'Row {excel_row} has invalid L/S side: {side!r}')
        raw=text(r[2]);f=setup_features(raw)
        management=text(r[20]).upper()
        role=({'PYR':'PYRAMID','PYRAMID':'PYRAMID',
               'RE':'REENTRY','REENTRY':'REENTRY','RE-ENTRY':'REENTRY'}.get(management,'ORIGINAL_OR_UNMARKED'))
        if role=='ORIGINAL_OR_UNMARKED' and re.search(r'\b(PYR|PYRAMID|RE.?ENTRY)\b',management):
            raise RefreshError(f'Row {excel_row} has ambiguous trade-role text {management!r}. Use PYR or RE for additional positions.')
        flag=text(r[16]).upper()
        if flag not in {'Y','N'}:
            raise RefreshError(f'Row {excel_row} has invalid R flag {flag!r}. Use Y or N.')
        realised=number(r[12]);ready=(flag=='Y' and role=='ORIGINAL_OR_UNMARKED' and realised!='')
        reason=('' if ready else ('ADDITIONAL_POSITION' if flag=='Y' and role!='ORIGINAL_OR_UNMARKED' else
                'PENDING_REALISATION' if flag=='Y' and realised=='' else 'NOT_CORE'))
        ids=canonical_ticket_ids(r[ticket_col]) if ticket_col is not None else ''
        row=dict(excel_row=str(excel_row),date=day,pair=p,side=side,raw_setup=raw,**f,
                 trade_role=role,trade_management=management,realised_r=realised,
                 premise_outcome=text(r[14]),r_flag=flag,atr_or_fib=text(r[15]),
                 included_in_main_analysis=str(ready),exclusion_reason=reason,broker_ticket_ids=ids)
        journal.append(row)
        contexts.append(dict(excel_row=str(excel_row),source_date=day[:10],source_pair=p,source_setup=raw,
                             source_side=side,trigger_closed_through=text(r[8]),onside_after_5hc=text(r[9]),
                             atr_reset=text(r[10]),trend_direction=text(r[17]),with_trend=text(r[18]),
                             round_number=text(r[19]),context_status='MATCHED'))
        details.append(dict(excel_row=str(excel_row),date=day[:10],pair=p,raw_setup=raw,side=side,
                            entry_price=number(r[4]),initial_sl=number(r[5]),initial_tp=number(r[6]),
                            exit_price=number(r[7]),planned_r=number(r[11]),realised_r=realised,
                            trade_management=management,notes=text(r[21])))
    ids=[x['excel_row'] for x in journal]
    if len(ids)!=len(set(ids)):raise RefreshError('Duplicate Excel row identifiers.')
    if len(journal)>=max_rows-10:raise RefreshError('Reached row scan limit; raise --max-rows and retry.')
    return journal,contexts,details


def read_csv(path:Path)->list[dict[str,str]]:
    if not path.exists():return []
    with path.open('r',encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))


def parsed_csv(path:Path)->tuple[list[dict],list[dict],list[dict]]:
    records=read_csv(path)
    if not records:raise RefreshError('Processed CSV is empty')
    req=set(CORE_FIELDS)-{'broker_ticket_ids'}
    if not req.issubset(records[0]):raise RefreshError('CSV is not an all_imported_trades.csv export.')
    return records,[],[]


def check_identity(old:dict,new:dict)->list[str]:
    diffs=[]
    for field in PROTECTED:
        a=text(old.get(field));b=text(new.get(field))
        if field=='date':
            a=a[:10];b=b[:10]
        if field=='realised_r':
            if not a and not b:continue
            try:
                if abs(float(a)-float(b)) < 1e-7:continue
            except (TypeError, ValueError):pass
        elif a==b:continue
        diffs.append(field)
    return diffs


def archive_inventory(project:Path)->list[dict]:
    """Inventory research artefacts; these snapshots NEVER auto-rewrite on refresh."""
    specs=[
        ('Historical FTMO H1/D1 import','data/processed/market/market_inventory.csv'),
        ('Trade-to-execution audit','data/processed/experiment_11/journal_execution_candidates.csv'),
        ('Setup-to-ticket audit','data/processed/experiment_11c/candidate_review.csv'),
        ('ADR20 reconstruction (Experiment 12)','data/processed/experiment_12/adr20_preentry_features.csv'),
        ('Approach/ATR diagnostics (Experiment 13)','data/processed/experiment_13/trade_level_approach_and_adr.csv'),
        ('Journal factor research (Experiment 14)','data/processed/experiment_14/recorded_conditions.csv'),
        ('Alternative factor archive','data/processed/recorded_conditions.csv'),
        ('Reproducible v1 export','data/processed/experiment_15/manifest.json'),
        ('Older EURUSD ADR extension pilot','legacy_scripts/EURUSD_ATR_extension_breach_study.csv'),
        ('Older EURUSD pre-entry study','legacy_scripts/EURUSD_preentry_features.csv'),
        ('Older multipair approach study','legacy_scripts/Multipair_preentry_features.csv'),
    ]
    return [dict(study=name,path=rel,available=(project/rel).exists(),
                 status='SNAPSHOT__NOT_AUTO_REFRESHED' if (project/rel).exists() else 'NOT_FOUND_AT_EXPECTED_PATH')
            for name,rel in specs]


def audit_tickets(rows:list[dict],ticket_files:list[Path])->dict:
    linked={}; duplicates=[]
    for r in rows:
        for tid in canonical_ticket_ids(r.get('broker_ticket_ids','')).split(';'):
            if not tid:continue
            if tid in linked and linked[tid]!=r['excel_row']:
                duplicates.append({'ticket':tid,'first_row':linked[tid],'second_row':r['excel_row']})
            else:linked[tid]=r['excel_row']
    history={};conflicts=[]
    for path in ticket_files:
        if not path.exists():raise RefreshError(f'Broker history not found: {path}')
        with path.open(encoding='utf-8-sig',newline='') as f:
            reader=csv.DictReader(f)
            if not {'Ticket','Symbol','Type','Open'}.issubset(reader.fieldnames or []):
                raise RefreshError(f'Unexpected FTMO broker CSV columns in {path.name}.')
            for r in reader:
                ticket=text(r.get('Ticket'))
                if not ticket:continue
                x=dict(symbol=re.sub(r'[^A-Z0-9]','',text(r.get('Symbol')).upper()),
                       direction=('L' if text(r.get('Type')).lower() in ('buy','long') else
                                  'S' if text(r.get('Type')).lower() in ('sell','short') else '?'),
                       opened=text(r.get('Open'))[:10])
                if ticket in history and history[ticket]!=x:conflicts.append(ticket)
                history[ticket]=x
    possible_mismatches=[]
    byrow={r['excel_row']:r for r in rows}
    found=0
    for ticket, rowid in linked.items():
        if ticket not in history:continue
        found+=1
        r=byrow[rowid];e=history[ticket]
        if (re.sub(r'[^A-Z0-9]','',r['pair'].upper())!=e['symbol'] or r['side']!=e['direction']):
            possible_mismatches.append({'ticket':ticket,'journal_row':rowid,
                'journal_pair':r['pair'],'broker_pair':e['symbol'],
                'journal_side':r['side'],'broker_side':e['direction']})
    return dict(ticket_ids_linked=len(linked),ticket_ids_found_in_supplied_exports=found,
                unmatched_ticket_ids=sorted(set(linked)-set(history)),
                duplicate_ticket_ownership=duplicates,broker_history_conflicts=sorted(set(conflicts)),
                broker_pair_direction_disagreements=possible_mismatches,
                broker_export_files=[str(x.name) for x in ticket_files])


@dataclass
class Preview:
    status: str
    report: dict
    journal: list[dict]
    context: list[dict]
    details: list[dict]


def preview_update(project:Path,source:Path,broker_files:Optional[list[Path]]=None,
                   max_rows:int=1500)->Preview:
    project=Path(project).resolve();source=Path(source).resolve()
    if not source.exists():raise RefreshError(f'Journal source not found: {source}')
    base=project/'data'/'processed'
    new,ctxnew,detailsnew=(parse_excel_trades(source,max_rows) if source.suffix.lower()=='.xlsx' else
                          parsed_csv(source) if source.suffix.lower()=='.csv' else
                          (_ for _ in ()).throw(RefreshError('Use .xlsx or processed .csv')))
    existing=read_csv(base/'all_imported_trades.csv')
    oldcontext=read_csv(base/'journal_context_14.csv')
    olddetails=read_csv(base/'journal_entry_details_11c.csv')
    oldby={r['excel_row']:r for r in existing}; newby={r['excel_row']:r for r in new}
    if len(oldby)!=len(existing) or len(newby)!=len(new):
        raise RefreshError('Duplicate journal identifiers. Do not proceed.')
    missing=sorted(set(oldby)-set(newby),key=lambda x:int(x) if x.isdigit() else x)
    changes=[]
    for rid in sorted(set(oldby)&set(newby),key=lambda x:int(x) if x.isdigit() else x):
        fields=check_identity(oldby[rid],newby[rid])
        if fields:changes.append({'excel_row':rid,'changed_fields':fields})
        oldids=canonical_ticket_ids(oldby[rid].get('broker_ticket_ids',''))
        newids=canonical_ticket_ids(newby[rid].get('broker_ticket_ids',''))
        if oldids and newids and oldids!=newids:
            changes.append({'excel_row':rid,'changed_fields':['broker_ticket_ids_conflict']})
    added=[r for r in new if r['excel_row'] not in oldby]
    ticket_updates=[r['excel_row'] for r in new if r['excel_row'] in oldby and
                    not canonical_ticket_ids(oldby[r['excel_row']].get('broker_ticket_ids','')) and
                    canonical_ticket_ids(r.get('broker_ticket_ids',''))]
    if existing and added and any(not r['excel_row'].isdigit() or int(r['excel_row'])<=max(int(x) for x in oldby if x.isdigit()) for r in added):
        changes.append({'excel_row':'multiple','changed_fields':['non_append_new_row_ids']})
    staged=[]
    for r in existing:
        merged=dict(r)
        fresh=newby.get(r['excel_row'])
        if fresh and fresh.get('broker_ticket_ids'):
            merged['broker_ticket_ids']=fresh['broker_ticket_ids']
        else: merged.setdefault('broker_ticket_ids','')
        staged.append(merged)
    staged.extend(added)
    ctxby={r['excel_row']:r for r in oldcontext}
    detailby={r['excel_row']:r for r in olddetails}
    new_context_by={r['excel_row']:r for r in ctxnew}
    new_detail_by={r['excel_row']:r for r in detailsnew}
    stagedctx=list(oldcontext)
    stageddetails=list(olddetails)
    for r in added:
        k=r['excel_row']
        if k in new_context_by and k not in ctxby:stagedctx.append(new_context_by[k])
        elif k not in ctxby:
            stagedctx.append(dict(excel_row=k,source_date=r['date'][:10],
                source_pair=r['pair'],source_setup=r['raw_setup'],source_side=r['side'],
                context_status='NOT_AVAILABLE_FROM_PROCESSED_CSV'))
        if k in new_detail_by and k not in detailby:stageddetails.append(new_detail_by[k])
    ticket=audit_tickets(staged,broker_files or [])
    errors=[]
    if missing:errors.append(f'SOURCE_IS_MISSING_{len(missing)}_HISTORICAL_ROWS')
    if changes:errors.append(f'HISTORICAL_ROWS_CHANGED_{len(changes)}')
    if ticket['duplicate_ticket_ownership']:errors.append('BROKER_TICKET_ASSIGNED_TO_MULTIPLE_JOURNAL_ROWS')
    if ticket['broker_history_conflicts']:errors.append('CONFLICTING_BROKER_EXECUTION_EXPORTS')
    if ticket['broker_pair_direction_disagreements']:errors.append('BROKER_TICKET_PAIR_DIRECTION_MISMATCH')
    core=lambda rows: [r for r in rows if yes(r.get('included_in_main_analysis')) and
                             text(r.get('r_flag')).upper()=='Y' and
                             text(r.get('trade_role'))=='ORIGINAL_OR_UNMARKED' and text(r.get('realised_r'))!='']
    stat=lambda rows:{'records':len(rows),'core_original_setups':len(core(rows)),
                      'total_core_realised_r':round(sum(float(r['realised_r']) for r in core(rows)),6)}
    report=dict(version='1.3',source_file=source.name,source_sha256=sha256(source.read_bytes()).hexdigest(),
                reviewed_existing_rows=len(set(oldby)&set(newby)),new_journal_rows=len(added),
                existing_rows_with_new_ticket_ids=ticket_updates,
                new_excel_row_ids=[r['excel_row'] for r in added],
                pending_original_setup_rows=[r['excel_row'] for r in staged if r.get('exclusion_reason')=='PENDING_REALISATION'],
                missing_historical_rows=missing,
                historical_edits=changes,old=stat(existing),after=stat(staged),
                ticket_audit=ticket,errors=errors,
                inputs_sha256={filename:sha256((base/filename).read_bytes()).hexdigest() if (base/filename).exists() else None
                               for filename in ('all_imported_trades.csv','journal_context_14.csv','journal_entry_details_11c.csv')},
                archived_studies=archive_inventory(project),
                warning='Historical ATR, market-matching, and experimental reports are frozen snapshots, NOT recalculated by this journal refresh. Core statistics refresh automatically; rerun research experiments separately when needed.',
                safety='Existing Excel and broker exports are NEVER edited. Only append-only refreshes are allowed.')
    return Preview('BLOCKED' if errors else 'READY',report,staged,stagedctx,stageddetails)


def csv_bytes(rows:list[dict],required:list[str])->bytes:
    columns=list(dict.fromkeys(required+[k for r in rows for k in r]))
    out=io.StringIO(newline='')
    writer=csv.DictWriter(out,fieldnames=columns,extrasaction='ignore',lineterminator='\n')
    writer.writeheader();writer.writerows(rows)
    return ('\ufeff'+out.getvalue()).encode('utf-8')


def apply_update(project:Path,preview:Preview)->Path:
    if preview.status!='READY':raise RefreshError('Blocked update cannot be applied.')
    root=Path(project).resolve();base=root/'data'/'processed';base.mkdir(parents=True,exist_ok=True)
    for filename, previous_hash in preview.report.get('inputs_sha256',{}).items():
        current=base/filename
        new_hash=sha256(current.read_bytes()).hexdigest() if current.exists() else None
        if new_hash != previous_hash:
            raise RefreshError(f'{filename} changed since preview; preview again before applying.')
    now=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup=root/'data'/'backups'/f'journal_refresh_{now}'
    backup.mkdir(parents=True,exist_ok=False)
    named=[('all_imported_trades.csv',preview.journal,CORE_FIELDS),
           ('journal_context_14.csv',preview.context,CONTEXT_FIELDS),
           ('journal_entry_details_11c.csv',preview.details,DETAIL_FIELDS)]
    # Back up all three before writing anything. Keep original history in separate backups.
    for filename,_,_ in named:
        original=base/filename
        if original.exists():shutil.copy2(original,backup/filename)
    report=dict(preview.report,applied_utc=datetime.now(timezone.utc).isoformat(),
                backup_folder=str(backup.relative_to(root)))
    (backup/'refresh_manifest.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    staged=[]
    replaced=[]
    manifest_dest=base/'journal_update_manifest.json'
    if manifest_dest.exists():shutil.copy2(manifest_dest,backup/manifest_dest.name)
    try:
        for filename,rows,columns in named:
            data=csv_bytes(rows,columns)
            fd,path=tempfile.mkstemp(prefix='refresh_',suffix='.csv',dir=str(base))
            os.close(fd);p=Path(path);p.write_bytes(data)
            staged.append((p,base/filename))
        for p,dest in staged:
            os.replace(p,dest)
            replaced.append(dest)
        fd,path=tempfile.mkstemp(prefix='refresh_',suffix='.json',dir=str(base))
        os.close(fd);p=Path(path)
        staged.append((p,manifest_dest))
        p.write_text(json.dumps(report,indent=2),encoding='utf-8')
        os.replace(p,manifest_dest)
        replaced.append(manifest_dest)
    except Exception as exc:
        # Filesystem replacement is atomic per file, not across several files.
        # Restore all replaced files from the complete backup when any step fails.
        for dest in reversed(replaced):
            prior=backup/dest.name
            if prior.exists():shutil.copy2(prior,dest)
            elif dest.exists():dest.unlink()
        raise RefreshError(f'Update failed; replaced files were restored from backup: {exc}') from exc
    finally:
        for p,_ in staged:
            if p.exists():p.unlink()

    return backup


def main()->None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True,help='Latest Trading_Journal_with_Summary.xlsx, or processed journal CSV')
    parser.add_argument('--project',default='.',help='trading_research_platform root')
    parser.add_argument('--broker-file',action='append',default=[],help='Optional exported FTMO CSV (repeat for multiple)')
    parser.add_argument('--apply',action='store_true',help='Apply only if safety audit passes; otherwise preview only')
    parser.add_argument('--max-rows',type=int,default=1500)
    args=parser.parse_args()
    try:
        p=preview_update(Path(args.project),Path(args.source),[Path(x) for x in args.broker_file],args.max_rows)
        print(json.dumps({'status':p.status,**p.report},indent=2))
        if args.apply:
            if p.status!='READY':raise RefreshError('Update blocked. Resolve issues shown above. Nothing changed.')
            backup=apply_update(Path(args.project),p)
            print(f'Applied successfully. Backups: {backup}')
        else:
            print('PREVIEW ONLY. Nothing changed. Rerun with --apply to save if status READY.')
    except RefreshError as exc:
        raise SystemExit(f'ERROR: {exc}')


if __name__=='__main__':main()

"""Resume one selected, marked library. No copying the old installation."""
import hashlib
import importlib
import json
import re
import shutil
import time
from pathlib import Path
from zipfile import BadZipFile

import local_library_discovery as discover
from data_preparation import Cancelled, TaskError, _safe

FOLDERS = {'synonyms':'current-pubchem-synonyms', 'pubchem':'current-pubchem-sdf',
           'bioassay':'current-bioassay', 'ecotox':'current-ecotox', 'pathways':'current-pathways'}


def inspect(adapter, request):
    roots = discover.libraries(adapter.home)
    choice = request.get('target')
    if choice is not None and not isinstance(choice, str):
        raise TaskError(400, 'invalid_target', '资料库目录格式错误。')
    target = next((p for p in roots if p == Path(choice)), None) if choice else (
        next(iter(roots)) if len(roots) == 1 else None)
    blockers = []
    if not target:
        blockers.append('选择要补齐的资料库。' if roots else
                        '未找到原资料库。请指定旧软件或已有的资料目录。')
    choices = []
    for path in sorted(roots, key=lambda p:str(p).casefold()):
        if len(json.dumps(choices+[str(path)])) > 12000:
            blockers.append('仅显示部分目录。可通过接入其他位置指定资料库。')
            break
        choices.append(str(path))
    if target:
        blockers.clear()
    return {'adapter':'whole-library', 'action':'obtain',
            'source':{'kind':'existing-library', 'scope':'repair', 'allow_network':True},
            'directories':{'target':str(target or adapter.home)}, 'versions':{},
            'revisions':adapter.context()['revisions'], 'ready':bool(target),
            'space':{}, 'binding_effect':'component-specific',
            'preview':{'groups':[], 'choices':choices}, 'blockers':blockers}


def prior_plans(owners, target):
    """Prefer recent receipts for this root only. Damaged history cannot cancel other work."""
    reports = {}
    for owner in owners:
        try:
            for path in _safe(owner/'runtime/whole-library-reports').glob('*.json'):
                try:
                    reports[path] = _safe(path,False).stat().st_mtime_ns
                except discover.ERRORS:
                    continue
        except discover.ERRORS:
            continue
    plans = {}
    for path in sorted(reports, key=reports.get, reverse=True):
        try:
            doc = discover.load(path)
            if Path(doc.get('target','')) != target:
                continue
            context = doc.get('installation_context',{})
            for key, plan in context.get('public_source_plans',{}).items():
                if key in FOLDERS and isinstance(plan,dict) and not plan.get('preflight_error'):
                    plans.setdefault(key,plan)
        except discover.ERRORS:
            continue
    return plans


def generations(target, key):
    parent = _safe(target/FOLDERS[key])
    if not parent.is_dir():
        return []
    pattern = '[a-f0-9]{32}' if key=='synonyms' else '[a-f0-9]{64}'
    return sorted(p.name for p in parent.iterdir() if re.fullmatch(pattern,p.name) and _safe(p).is_dir())


def require_room(target, extra=0):
    free = shutil.disk_usage(target).free
    needed = 15*1024**3 + extra
    if free < needed:
        raise ValueError(f'当前可用 {free/1024**3:.1f} GiB，本项需要至少 {needed/1024**3:.1f} GiB（含 15 GiB 保留空间）。')


def verified_base(home, target, owners, cancel):
    import portable_material_bindings as bindings

    rows = {r[1]:{'bytes':r[4],'sha256':r[5]}
            for r in bindings.manifest('reader-files') if 'base' in r[3]}
    if len(rows)!=400:
        raise ValueError('本版查询清单应有 400 个基础文件。')
    verify = discover.Verification(home, None, cancel)
    mapping, reason = discover.validated_base(owners, [target], rows, verify)
    if not mapping:
        return None
    state = discover.optional(home/'runtime/library-discovery.json')
    return reason, state.get('base_id') != discover.mapping_id(mapping)


def repair_base(home, target, owners, cancel, emit):
    import public_current_base as base
    bound = verified_base(home, target, owners, cancel)
    if bound:
        return bound
    # Process complete media first. Multiple partial folders can contribute in turn.
    folders = dict.fromkeys([target, target.parent, *owners, Path.home()/'Downloads'])
    errors = []

    def candidates():
        partial = []
        for folder in folders:
            cancel()
            try:
                check = base.preflight(folder, target=target)
                if check['ready']:
                    # Names and sizes are only a hint. If a digest fails, keep looking.
                    yield folder
                elif check.get('known_files'):
                    partial.append((check.get('can_import',False),check['known_files'],folder))
            except discover.ERRORS + (BadZipFile,) as exc:
                errors.append(str(exc))
        for _, _, folder in sorted(partial, key=lambda s:s[:2], reverse=True):
            yield folder

    for folder in candidates():
        cancel()
        try:
            require_room(target)
            result = base.restore_for_query(target, folder, cancel, emit, allow_network=True)[0]
            if result.get('binding_saved'):
                return result['reason'], bool(result.get('restart_required'))
            errors.append(result['reason'])
        except Cancelled:
            raise
        except discover.ERRORS + (BadZipFile, RuntimeError) as exc:
            errors.append(str(exc))
    reason = errors[-1] if errors else base.preflight(None,target=target)['reason']
    raise ValueError('基础库尚未接入。'+reason)


def existing_synonyms(module, root, home, cancel, emit):
    """Inspect the selected root, even when another installation has an active pointer."""
    bp = _safe(root/'query/synonym-binding.json')
    raw = _safe(root/module.net.SYNONYM_NAME)
    if not bp.is_file():
        if (root/'query').exists():
            raise ValueError('同义词索引不完整，原目录已保留。请先移出损坏的 query 目录再重建。')
        if not raw.is_file():
            return None
        result = module.install(home,root.parents[1],cancel,emit,
                                plan={'md5':root.name,'local_retest':True})
        if result.get('status')!='verified':
            raise ValueError(result.get('reason','同义词索引未通过校验。'))
        return result['reason']
    verify = discover.Verification(home,None,cancel)
    pin = discover.check_synonyms(bp,{},verify)
    if raw.is_file():
        sha, md5 = module.net._digests(raw,cancel)
        if md5!=root.name or sha!=pin['source_sha256']:
            raise ValueError('同义词索引对应的原件已变化。原文件已保留。')
    # A real claim from this index is a better probe than a hard-coded example.
    term = module.first_term(bp)
    result = module.invoke(bp,'query',{'term':term,'limit':1,'normalization':'index_duckdb_lower'})
    if not result.get('matches') or discover.C.sha(bp)!=pin['binding_sha256']:
        raise ValueError('索引未能找回自身记录，未接入查询。')
    cancel()
    discover.save(home/'user/config/discovered-synonyms.json',pin)
    discover.save(verify.cache,{**verify.previous,**verify.checked})
    return '已核对分桶和清单，并用索引中的真实记录验证查询。'


def sdf_plan(module, root, prior, cancel, emit):
    manifest = _safe(root/'snapshot.json')
    if manifest.is_file():
        plan = discover.load(manifest)
    elif prior.get('snapshot_id')==root.name and prior.get('entries'):
        plan = prior
    else:
        seed = discover.optional(Path(module.__file__).with_name('pubchem-sdf-current-checksums.json'))
        if seed.get('snapshot_id')==root.name:
            plan = seed
        else:
            try:
                plan = module.inspect(cancel, emit)
            except Cancelled:
                raise
            except Exception as exc:
                raise ValueError('缺少原分片清单，无法核实同一版本，已保留断点。'+str(exc)) from exc
    if (not plan.get('entries') or plan.get('snapshot_id')!=root.name
            or module._identity(plan['entries'])!=root.name):
        raise ValueError('分片清单与原目录版本不一致，原有文件和断点已保留。')
    return plan


def repair_component(key, target, home, prior, cancel, emit):
    from whole_library import PUBLIC_COMPONENTS
    module = importlib.import_module(PUBLIC_COMPONENTS[key][1])
    known = generations(target,key)
    if len(known)>1:
        raise ValueError('同一组件下发现多个历史版本，已保留各版文件。请指定所需版本。')
    if known and key=='synonyms':
        answer = existing_synonyms(module, _safe(target/FOLDERS[key]/known[0]), home, cancel, emit)
        if answer is not None:
            return answer
    root = _safe(target/FOLDERS[key]/known[0]) if known else None
    if key=='ecotox' and root and _safe(root/'receipt.json').is_file():
        receipt = discover.load(root/'receipt.json')
        release = receipt['release']
        if (module.NAME.fullmatch(release['name']) and receipt['format']==module.FORMAT
                and receipt['generation']==known[0]==hashlib.sha256(json.dumps(release,sort_keys=True).encode()).hexdigest()
                and module.digest(_safe(root/release['name'],False),cancel)==receipt['archive_sha256']
                and module.digest(_safe(root/'fish-results.sqlite3',False),cancel)==receipt['db_sha256']):
            module.activate(home,root)
            return '已校验原始归档和已有鱼类查询库，并直接接入。'
        raise ValueError('ECOTOX 已有文件与原回执不一致。')
    if key=='pathways' and root and _safe(root/'generation.json').is_file():
        doc = discover.load(root/'generation.json')
        plan = doc['plan']
        expected = {'reactome/raw/ReactomePathways.txt','reactome/raw/ReactomePathwaysRelation.txt',
                    'goa/raw/source.gaf.gz','goa/module.json','reactome/component.sqlite3','goa/data.sqlite3'}
        if (set(doc['files'])!=expected or
                hashlib.sha256(json.dumps(plan['inputs'],sort_keys=True,separators=(',',':')).encode()).hexdigest()!=known[0]):
            raise ValueError('通路文件或版本清单不完整。')
    elif key=='bioassay' and root and (_safe(root/'query-v1/receipt.json').is_file() or prior.get('entries')):
        receipt = _safe(root/'query-v1/receipt.json')
        plan = discover.load(receipt)['snapshot'] if receipt.is_file() else prior
        entries = plan['entries']
        if ({e['name'] for e in entries}!=set(module.net.BIO_NAMES) or len(entries)!=len(module.net.BIO_NAMES)
                or module.net._identity(entries)!=known[0] or any(not re.fullmatch('[a-f0-9]{32}',e['md5']) for e in entries)):
            raise ValueError('生物活性原件清单与旧版本不符。')
    elif key=='ecotox' and root and prior.get('validator'):
        plan = prior
    elif key=='pubchem' and root:
        plan = sdf_plan(module, root, prior, cancel, emit)
    else:
        plan = module.inspect(cancel)
    version = (plan['md5'] if key=='synonyms' else hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
               if key=='ecotox' else plan['snapshot_id'])
    if known and version not in known:
        raise ValueError('官方版本已改变，无法按原版本续传；原有文件已保留。')
    if not known and prior:
        for field in ('md5','listing_id','snapshot_id','validator'):
            if prior.get(field) and plan.get(field)!=prior[field]:
                raise ValueError('来源与旧任务记录的版本不一致，已保留旧资料。')
    if not known:
        require_room(target)
    if key=='pubchem':
        import current_sdf_reader
        rows = module.run(target,cancel,emit,snapshot=plan)
        cancel()
        current_sdf_reader.activate(home,target,rows)
        return '已按原清单核对分片和索引，并接入分子查询。'
    result = (module.install(home,target,cancel,emit,release=plan) if key=='ecotox'
              else module.install(home,target,cancel,emit,plan=plan))
    if result.get('status')!='verified':
        raise ValueError(result.get('reason','组件尚未通过校验'))
    return result['reason']


def run(adapter, spec, cancel, emit):
    from whole_library import own_target, public_documents, PUBLIC_COMPONENTS, summary
    home = adapter.home
    target = _safe(spec['directories']['target'],False)
    owners = discover.libraries(home).get(target)
    if not owners:
        raise ValueError('旧资料库已移动，请重新检查。')
    rows = []
    job = spec['job_id']
    detail = _safe(adapter.history/(job+'.json'))
    events = _safe(adapter.history/(job+'.events.jsonl'))
    restart = False

    def record(key,label,group,status,reason,**extra):
        rows.append(dict(id=key,label=label,group=group,status=status,reason=str(reason)[:1200],**extra))
        discover.save(detail,{'job_id':job,'target':str(target),'items':rows,'groups':summary(rows),
                              'scope':'repair','whole_library_ready':False,'b_machine_acceptance':False})
        event = dict(time=int(time.time()), label=label,status=status,reason=str(reason)[:360])
        with events.open('a',encoding='utf8') as stream:
            stream.write(json.dumps(event,ensure_ascii=False)+'\n')

    def attempt(key,label,group,work):
        cancel()
        emit({'phase':'检查并补齐','object':label,'meter':None})
        try:
            reason = work()
        except Cancelled:
            raise
        except Exception as exc:
            record(key,label,group,'blocked',str(exc) or type(exc).__name__)
        else:
            if reason is not None:
                record(key,label,group,'verified',reason)

    def base_work():
        nonlocal restart
        reason, restart = repair_base(home,target,owners,cancel,emit)
        return reason

    def documents():
        expected = public_documents()
        if len(expected)!=66:
            raise ValueError('本版文献清单应含 66 项。')
        seen = set()
        for row in adapter.sources(target,None,False,True,cancel,emit,expected):
            cancel()
            if row['id'] in seen:
                raise ValueError('文献登记重复。')
            seen.add(row['id'])
            fields = {k:row[k] for k in ('path','sha256','source_page','method') if k in row}
            record(row['id'],row['label'],'sources',row['status'],row['reason'],**fields)
        if seen!={row['id'] for row in expected}:
            raise ValueError('文献清单未核对完。')

    with own_target(target,existing_only=True):
        cancel()
        plans = prior_plans(owners,target)
        discover.remember_choice(home,target)
        attempt('base','基础库','base',base_work)
        attempt('documents','文献与报告','sources',documents)
        skipped = []
        for key in ('synonyms','pathways','ecotox','bioassay','pubchem'):
            if key!='synonyms' and key not in plans and not (target/FOLDERS[key]).exists():
                skipped.append(PUBLIC_COMPONENTS[key][0])
                continue
            attempt(key,PUBLIC_COMPONENTS[key][0],'inputs',
                    lambda:repair_component(key,target,home,plans.get(key,{}),cancel,emit))
        cancel()

    failures = [r for r in rows if r['status']!='verified']
    issues = [r['label']+' · '+r['reason'][:220] for r in failures if r['group']!='sources']
    docs = [r for r in failures if r['group']=='sources']
    if docs:
        issues.append(f"文献与报告 · {len(docs)} 项未通过。{docs[0]['label']} · {docs[0]['reason'][:160]}")
    # The task service bounds the summary. Never truncate the detailed receipt.
    groups = summary(rows)
    for group in groups:
        group['reasons'] = [r[:150] for r in group['reasons'][:2]]
    return {'status':'blocked' if failures else 'complete',
            'business_status':'partial' if failures else 'checked',
            'scope':'repair','issues':issues,'skipped':skipped,
            'component_status':{r['id']:r['status'] for r in rows if r['group']!='sources'},
            'reason':f'本次检查 {len(rows)} 项，已核验 {len(rows)-len(failures)} 项，仍缺 {len(failures)} 项。'
                     '整库查询与导出另行验收。',
            'whole_library_ready':False,'b_machine_acceptance':False,
            'receipt':str(detail),'groups':groups,'restart_required':restart}

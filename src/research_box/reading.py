"""Owner checkpoints and net changes between the acknowledged and displayed E."""
import re
from types import SimpleNamespace

from .catalogue import attachments, document, numbered_reports, registered_inputs
from .history import ReadCache, at_revision, load
from .storage import READ_MARKS as FILE, atomic, data_dir, dump, locked, snapshot_access
from .validation import Rejected, ensure, parse_json

ERROR = "已阅记录异常，请核对数据目录中的 " + FILE + " 和账本版本。原件已保留。"


def valid(key, rev):
    return isinstance(key, str) and re.fullmatch(r"E(?!000$)(?:[0-9]{3}|[1-9][0-9]{3,})", key) and type(rev) is int and rev > 0


def local_json(name, default, error):
    path = data_dir()/name
    try:
        if path.is_symlink() or path.resolve()!=path:
            raise ValueError
        info = path.lstat()
        if info.st_nlink!=1 or getattr(info,"st_file_attributes",0)&0x400 or not path.is_file():
            raise ValueError
        with snapshot_access(path):
            raw = path.read_bytes()
        return parse_json(raw.decode("utf-8-sig"))
    except FileNotFoundError:
        return default
    except (OSError,ValueError,RecursionError,RuntimeError):
        raise Rejected("STORE_CONFLICT",error) from None


def read_marks():
    marks = local_json(FILE, {}, ERROR)
    ensure(isinstance(marks,dict) and all(valid(key,rev) for key,rev in marks.items()), "STORE_CONFLICT", ERROR)
    return marks


def preferences(box, marks=None):
    if marks is None:
        marks = read_marks()
    ensure(all(pair in box.revisions for pair in marks.items()), "STORE_CONFLICT", ERROR)
    return marks


def html_mode(req):
    name = "html-charts.local.json"
    error = "HTML 运行设置异常，已退回手动运行。请核对 "+name
    ensure(req=={} or isinstance(req,dict) and set(req)=={"auto"} and type(req["auto"]) is bool,
           "INVALID_FIELD","请选择 HTML 图表运行方式")
    with locked():
        saved = local_json(name, {"auto":False}, error)
        ensure(isinstance(saved,dict) and set(saved)=={"auto"} and type(saved["auto"]) is bool,
               "STORE_CONFLICT",error)
        if req:
            try:
                atomic(data_dir()/name,dump(req))
            except OSError:
                raise Rejected("STORE_CONFLICT","设置未保存，请检查数据目录") from None
        return req or saved


def confirm(req, snapshot=None):
    ensure(isinstance(req,dict) and set(req)=={"project","items"} and isinstance(req["items"],list)
           and req["items"],"INVALID_FIELD","请提交所见实验及版本")
    with locked():
        box = snapshot() if snapshot else load(collect_previous=False)[0]
        ensure(isinstance(req["project"],str) and req["project"] in box.projects,"INVALID_FIELD","请指定当前项目")
        marks = preferences(box)
        results = []
        seen = set()
        changed = False
        for item in req["items"]:
            ensure(isinstance(item,dict) and set(item)=={"id","rev"} and valid(item["id"],item["rev"])
                   and item["id"] not in seen,"INVALID_FIELD","实验编号或版本不正确，或存在重复项")
            key,rev = item["id"],item["rev"]
            seen.add(key)
            row = box.records.get(key)
            if row:
                ensure(row["project"]==req["project"] and (key,rev) in box.revisions,
                       "INVALID_FIELD","项目或版本不匹配")
            if not row or row.get("deleted"):
                results.append(dict(id=key,skipped=True))
                continue
            if rev>marks.get(key,0):
                marks[key]=rev
                changed=True
            results.append(dict(id=key,read_rev=marks[key],rev=row["rev"],unread=marks[key]<row["rev"]))
        if changed:
            try:
                atomic(data_dir()/FILE,dump(marks))
            except OSError:
                raise Rejected("STORE_CONFLICT","保存已阅记录失败，请检查本机目录后重试") from None
        return dict(items=results, skipped=sum(bool(r.get("skipped")) for r in results))


def fields(section):
    result = {"开始时间":section.get("occurred_at",""),"更正":section.get("corrections",[])}
    if "/" in section["key"]:
        result["运行标题"] = section["label"].partition(" ")[2]
    for line in section["body"].splitlines():
        name,sep,text = line.removeprefix("- ").partition("：")
        if sep and name not in ("目的","交接","做法","结果","用途"):
            result[name]=text
    if "inputs" in section:
        result["使用"]=registered_inputs(section)
    return result


def compare_files(add,before,after):
    old = {f["path"]:f for f in before.get("figures",[])}
    new = {f["path"]:f for f in after.get("figures",[])}
    for path in dict.fromkeys([*new,*old]):
        a,b = old.get(path),new.get(path)
        if a and b and a["digest"]==b["digest"]:
            continue
        label = "替换" if a and b else "新增" if b else "移除"
        original = ("file" if a.get("type") else "image") if a else None
        add("media",label+" · "+path,path=path,original=original)


def compare_section(result,key,old,new,a,b):
    def add(kind,label,**extra):
        result.append(dict(key=key,kind=kind,label=label,**extra))

    def prose(before,after,**extra):
        if before!=after:
            add("markdown","正文",before=before,after=after,**extra)

    old_fields,new_fields=fields(a),fields(b)
    for name in dict.fromkeys([*new_fields,*old_fields]):
        if old_fields.get(name)!=new_fields.get(name):
            add("field",name,before=old_fields.get(name),after=new_fields.get(name))
    prose(document(old,a),document(new,b))
    compare_files(add,a,b)
    old_items,new_items=attachments(a),attachments(b)
    reports=dict(numbered_reports(b))
    previous=dict(numbered_reports(a))
    for item,entry in enumerate(new_items,1):
        if item>len(old_items):
            add("new_report" if item in reports else "new_attachment","新增 · "+entry["name"],item=item)
            continue
        prior=old_items[item-1]
        if prior.get("archived") != entry.get("archived"):
            label = "已归档" if entry.get("archived") else "已恢复"
            add("archive", label+" · "+entry["name"], item=item)
        if prior != entry and dict(prior, archived=False) != dict(entry, archived=False):
            def meta(value):
                return {k:v for k,v in value.items() if k not in ("file","archived")}
            add("attachment","附件更新 · "+entry["name"],item=item,before=meta(prior),after=meta(entry),
                original="attachment" if prior.get("file") else None)
        if item in reports:
            before=previous.get(item,{})
            after=reports[item]
            prose(before.get("markdown",""),after.get("markdown",""),item=item)
            compare_files(lambda *args,**kw:add(*args,item=item,**kw),before,after)


def changes(req, snapshot=None):
    ensure(isinstance(req,dict) and set(req)=={"project","id","rev","read_rev"} and valid(req["id"],req["rev"])
           and valid(req["id"],req["read_rev"]),"INVALID_FIELD","请提供当前实验和已阅版本")
    key,base=req["id"],req["read_rev"]
    snapshot = snapshot or ReadCache().current
    conflict = "实验或已阅位置有变化，请刷新后查看"
    # Both files are replaced atomically. Monotonic marks bracketing the ledger
    # snapshot avoid validating a newer acknowledgement against an older ledger.
    for _ in range(3):
        marks = read_marks()
        box = snapshot()
        if marks == read_marks():
            break
    else:
        raise Rejected("REV_CONFLICT", conflict)
    row=box.records.get(key)
    ensure(row and row["project"]==req["project"],"INVALID_FIELD","实验与项目不匹配")
    ensure(not row.get("deleted") and row["rev"]==req["rev"] and preferences(box,marks).get(key)==base
           and base<row["rev"],"REV_CONFLICT",conflict)
    old=at_revision(box,SimpleNamespace(id=key,rev=base)).records[key]
    result=[]
    previous={s["key"]:s for s in old["sections"] if not s.get("deleted")}
    for section in row["sections"]:
        if section.get("deleted"):
            continue
        ref=section["key"]
        before=previous.pop(ref,None)
        if before:
            compare_section(result,ref,old,row,before,section)
        elif section.get("moves"):
            result.append(dict(key=ref,kind="in",label="移入 · 来自 "+section["moves"][-1]["previous_id"]))
        else:
            result.append(dict(key=ref,kind="new_run",label="新增运行"))
    for ref,removed in previous.items():
        dest=box.moved.get(ref)
        result.append(dict(key=ref,kind="out" if dest else "deleted",
                           label=ref+(" 移出至 "+dest if dest else " 已删除"),
                           before=document(old,removed),fields=fields(removed)))
    return dict(changes=result)

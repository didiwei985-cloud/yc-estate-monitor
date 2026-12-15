import argparse
import os
from contextlib import closing
import json
from pathlib import Path
import socket
import sqlite3
import sys
from urllib.parse import urlsplit

from .crawler.graph_status import reconcile_graph_signings
from .crawler.matrix_audit import reconcile_matrix
from .crawler.yongcheng import FOCUS, SOURCE, SourceError, YongchengHousingSourceAdapter, parse_catalog, parse_page, parse_rooms, text
from .db import DATA, Store
from .focus_scope import prune_outside_focus
from .jobs import JobBusy, import_initial, lock, run_new


def output(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def browser_probe(url, screenshot):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise RuntimeError("请先通过 make setup 安装 Playwright") from error
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome")
        except Exception:
            browser = playwright.chromium.launch()
        with browser:
            page = browser.new_page(locale="zh-CN")
            response = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            result = {"status": response.status if response else None, "title": page.title(),
                      "catalog_rows": page.locator(".resultlist table tr").count(),
                      "forms": page.locator("form").count()}
            if screenshot:
                page.screenshot(path=screenshot, full_page=True)
            return result


def matching_project(adapter, keyword):
    matches = adapter.discover_projects(keyword)
    if len(matches) != 1:
        raise SourceError(f"检索到 {len(matches)} 条备案记录，请提供完整唯一名称")
    return matches[0]


def diagnostic(args):
    parts = urlsplit(SOURCE)
    result = {"url": SOURCE}
    try:
        result["dns"] = sorted({row[4][0] for row in socket.getaddrinfo(parts.hostname,parts.port,type=socket.SOCK_STREAM)})
        with socket.create_connection((parts.hostname,parts.port),timeout=5):
            result["tcp_8081"] = True
    except OSError as error:
        result["connection_error"] = type(error).__name__
    with YongchengHousingSourceAdapter() as adapter:
        try:
            page = adapter.fetch(SOURCE)
            catalog = parse_catalog(page)
            result.update(http=200,title=text(page.title),records=catalog.total,pages=catalog.pages,
                          viewstate=bool(page.select_one('[name="__VIEWSTATE"]')),
                          eventvalidation=bool(page.select_one('[name="__EVENTVALIDATION"]')),
                          content_type=adapter.public_headers.get("content-type"),server=adapter.public_headers.get("server"),
                          encoding=adapter.public_headers.get("encoding"),
                          response_ms=adapter.last_ms)
        except SourceError as error:
            result["source_error"] = str(error)
    if args.browser and not result.get("source_error"):
        try:
            result["browser"] = browser_probe(SOURCE,args.screenshot)
        except Exception as error:
            result["browser_error"] = type(error).__name__
    output(result)
    return int("source_error" in result or "browser_error" in result)


def local_pages(path, page_type):
    if path.suffix.lower()==".har":
        archive = json.loads(path.read_text())
        for entry in archive.get("log",{}).get("entries",[]):
            req = entry.get("request",{})
            resp = entry.get("response",{})
            url = urlsplit(req.get("url",""))
            prohibited = {"cookie","set-cookie","authorization","proxy-authorization","x-api-key"}
            sensitive_keys = {"sid", "sessionid", "token", "authorization", "password", "apikey"}
            headers = req.get("headers",[]) + resp.get("headers",[])
            records = req.get("queryString",[]) + req.get("postData",{}).get("params",[])
            if req.get("cookies") or resp.get("cookies") or any(h.get("name","").lower() in prohibited for h in headers) or any(
                re_sensitive.get("name","").lower().replace("_","") in sensitive_keys for re_sensitive in records
            ):
                raise ValueError("HAR 仍包含敏感会话字段，请先脱敏")
            content = resp.get("content",{})
            from urllib.parse import parse_qs
            if url.hostname != urlsplit(SOURCE).hostname or url.port != 8081 or not url.path.lower().endswith(page_type):
                continue
            if sensitive_keys.intersection(key.lower().replace("_","") for key in parse_qs(url.query)):
                raise ValueError("HAR 请求地址仍包含会话字段，请先脱敏")
            body = content.get("text")
            if body:
                if content.get("encoding")=="base64":
                    import base64
                    yield parse_page(base64.b64decode(body))
                else:
                    yield parse_page(body.encode())
        return
    yield parse_page(path.read_bytes())


def capture(args):
    kind = "projectinfolist.aspx" if args.type=="catalog" else "roomlist.aspx"
    if args.path:
        pages = list(local_pages(Path(args.path),kind))
    else:
        with YongchengHousingSourceAdapter() as adapter:
            pages = [adapter.fetch(SOURCE)]
    if not pages:
        raise ValueError("没有符合页面类型的记录")
    from html import escape
    tables = []
    for page in pages:
        table = page.select_one(".resultlist table" if args.type=="catalog" else "#divRoomList table.data_table")
        if not table:
            raise ValueError("未识别有效的数据表")
        if args.type=="catalog":
            parsed = parse_catalog(page)
            safe_page = '<div class="resultlist"><table><tr><th>序号</th><th>项目名称</th><th>开发企业</th><th>项目地址</th></tr>'
            for n, project in enumerate(parsed.projects,1):
                safe_page += (f'<tr><td>{n}</td><td><a href="{escape(project["url"],quote=True)}">{escape(project["name"])}</a></td>'
                              f'<td>{escape(project["developer"])}</td><td>{escape(project["address"])}</td></tr>')
            tables.append(safe_page+'</table></div>'+''.join(
                f'<span id="PageNavigator1_Lbl{key}">{value}</span>' for key, value in
                (("RecordCount",parsed.total),("PageIndex",parsed.index),("PageCount",parsed.pages))))
        else:
            rows = parse_rooms(page,{"id":args.building,"project_id":args.project,"url":SOURCE,"floors":None})
            cells = ["房号","单元","用途","总面积(平方米)","套内面积(平方米)","销售状态"]
            safe_page = '<div id="divRoomList"><table class="data_table"><tr>'+''.join(f'<th>{cell}</th>' for cell in cells)+'</tr>'
            for room in rows:
                safe_page += (f'<tr><td><a href="{escape(room["url"],quote=True)}">{escape(room["number"])}</a></td>'+
                              ''.join('<td>'+escape(str(room[key]) if room[key] is not None else '')+'</td>'
                                      for key in ("unit","usage","area","interior","raw"))+'</tr>')
            tables.append(safe_page+"</table></div>")
    if len(tables)>1:
        raise ValueError("找到多个公开页面，请只保留需要核对的一个响应")
    target = Path(args.output)
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open("x",encoding="utf-8") as handle:
        handle.write('<!doctype html><meta charset="utf-8"><title>公开表格脱敏记录</title>'+tables[0])
    print(target.resolve())


def restore(store, location, mode):
    location = Path(location).resolve()
    if location == store.path.resolve():
        raise ValueError("备份来源与目标数据库相同")
    with lock(store), closing(sqlite3.connect(location.as_uri()+"?mode=ro",uri=True)) as source:
        if source.execute("PRAGMA integrity_check").fetchone()[0]!="ok":
            raise ValueError("备份完整性校验失败")
        marker = source.execute("SELECT value FROM system_settings WHERE key='database_mode'").fetchone()
        if not marker or json.loads(marker[0])!=mode:
            raise ValueError("备份数据模式与目标不一致")
        backup = store.backup()
        with closing(store.open()) as dest:
            source.backup(dest)
        if mode == "live":
            prune_outside_focus(store)
        print(f"恢复完成。恢复前备份 {backup}")


def main():
    parser = argparse.ArgumentParser(description="永城房产观察本地工具")
    commands=parser.add_subparsers(dest="command",required=True)
    diagnose=commands.add_parser("diagnose")
    diagnose.add_argument("--browser",action="store_true")
    diagnose.add_argument("--screenshot")
    discover=commands.add_parser("discover")
    discover.add_argument("query",nargs="?",default=FOCUS)
    project=commands.add_parser("project")
    project.add_argument("query")
    building=commands.add_parser("building")
    building.add_argument("query")
    building.add_argument("--building")
    fixture=commands.add_parser("fixture")
    fixture.add_argument("--path")
    fixture.add_argument("--type",choices=("catalog","rooms"),default="catalog")
    fixture.add_argument("--building",default="0")
    fixture.add_argument("--project",default="0")
    fixture.add_argument("--output",required=True)
    crawl=commands.add_parser("crawl")
    crawl.add_argument("kind",nargs="?",default="focus",choices=("focus","project","building","room"))
    crawl.add_argument("target",nargs="?",default="")
    backup=commands.add_parser("backup")
    backup.add_argument("--mode",default="live",choices=("live","demo"))
    recover=commands.add_parser("restore")
    recover.add_argument("file")
    recover.add_argument("--mode",default="live",choices=("live","demo"))
    commands.add_parser("limit-to-hanfeng")
    reconcile=commands.add_parser("reconcile-graph-signings")
    reconcile.add_argument("file")
    matrix=commands.add_parser("reconcile-matrix")
    matrix.add_argument("file")
    matrix.add_argument("--apply",action="store_true")
    initial=commands.add_parser("import-initial")
    initial.add_argument("file")
    args=parser.parse_args()
    remote = args.command in {"diagnose", "discover", "project", "building", "crawl"}
    if remote or (args.command == "fixture" and not args.path):
        if os.getenv("ESTATE_ALLOW_LIVE") != "1":
            parser.error("联网功能默认关闭。如需访问公示网站，请显式设置 ESTATE_ALLOW_LIVE=1。")
    try:
        if args.command=="diagnose":
            return diagnostic(args)
        if args.command in {"discover","project","building"}:
            with YongchengHousingSourceAdapter() as adapter:
                if args.command=="discover":
                    output(adapter.discover_projects(args.query))
                else:
                    found=matching_project(adapter,args.query)
                    buildings,permits,expected=adapter.fetch_project(found)
                    if args.command=="project":
                        output({"project":found,"buildings":buildings,"permits":permits,"expected":expected})
                    else:
                        items=[item for item in buildings if not args.building or item["id"]==args.building]
                        output([{"building":item,"rooms":adapter.fetch_rooms(item)} for item in items])
            return 0
        if args.command=="fixture":
            capture(args)
            return 0
        mode=getattr(args,"mode","live")
        store=Store(DATA/"database"/f"{mode}.sqlite")
        store.setting("database_mode",mode)
        if args.command=="crawl":
            if store.one("SELECT 1 FROM crawl_jobs WHERE id='first-live-observation' AND state='running'"):
                raise JobBusy("首次基线正在采集")
            identifier=run_new(store,args.kind,args.target)
            job=store.one("SELECT * FROM crawl_jobs WHERE id=?",(identifier,))
            output(job)
            return int(job["state"] not in {"success","partial"})
        if args.command=="backup":
            print(store.backup())
        if args.command=="restore":
            if (DATA/"run"/"api.pid").exists():
                raise RuntimeError("请先停止本地应用")
            restore(store,args.file,mode)
        if args.command=="limit-to-hanfeng":
            with lock(store):
                if store.one("SELECT id FROM projects WHERE focus=0 LIMIT 1"):
                    archive = store.backup()
                    output({"archive":str(archive),"removed_projects":prune_outside_focus(store)})
                else:
                    output({"removed_projects":0})
        if args.command=="reconcile-graph-signings":
            with lock(store):
                output(reconcile_graph_signings(store,args.file))
        if args.command=="reconcile-matrix":
            if args.apply:
                with lock(store):
                    output(reconcile_matrix(store,args.file,apply=True))
            else:
                result=reconcile_matrix(store,args.file)
                output(result)
                return int(bool(result["errors"]))
        if args.command=="import-initial":
            job=import_initial(store,args.file)
            output(store.one("SELECT * FROM crawl_jobs WHERE id=?",(job,)))
        return 0
    except (SourceError,JobBusy,ValueError,RuntimeError,OSError,sqlite3.Error) as error:
        print(str(error),file=sys.stderr)
        return 1


if __name__=="__main__":
    sys.exit(main())

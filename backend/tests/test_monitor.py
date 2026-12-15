from datetime import date
import io
import json
from pathlib import Path
import zipfile

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from app import analytics
from app.cli import restore
from app.crawler.collect import collect
from app.crawler.yongcheng import (FOCUS, ORIGIN, SOURCE, AccessRestricted, SourceError,
                                   YongchengHousingSourceAdapter, form_payload, parse_catalog, parse_page,
                                   parse_project, parse_room_details, parse_rooms)
from app.db import Store
from app.jobs import JobBusy, add_job, lock, run_job

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
AT = "2026-11-29T11:03:00+00:00"
BUILDING = {"id":"5","project_id":"23","name":"测试楼","floors":10,"permits":[],"url":f"{ORIGIN}/HPMS/RoomList.aspx?code=5"}


def html(name):
    return parse_page((FIXTURES / name).read_bytes())


def project():
    return parse_catalog(html("catalog.html")).projects[0]


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path/"database"/"live.sqlite")


def insert(store, job="job-1", at=AT, transforms=None):
    rooms = parse_rooms(html("rooms.html"),BUILDING)
    rooms = transforms(rooms) if transforms else rooms
    store.execute("INSERT INTO crawl_jobs(id,kind,target,state,started) VALUES(?,'focus','','running',?)",(job,at))
    store.observation({"project":project(),"buildings":[{"building":BUILDING,"rooms":rooms}],"permits":[]},at,job)


def test_encoding_and_catalog():
    content = (FIXTURES/"catalog.html").read_text().encode("gb18030")
    root = parse_page(content)
    assert parse_catalog(root).projects[0]["name"].startswith(FOCUS)
    assert parse_catalog(root).projects[0]["url"] == f"{ORIGIN}/HPMS/ProjectDetailsInfo.aspx?code=23"
    assert set(form_payload(root)) == {"__VIEWSTATE","__EVENTVALIDATION","txtXMMC"}


def test_project_structure():
    root = parse_page(f'''<input id="hdProjectCode" value="23"><span id="Project_XMMC">{project()["name"]}</span>
    <script>const url='RoomList.aspx?code='</script><span id="lblHZYSZTS">2</span>
    <input id="presellInfo" value="9,,模拟预售证"><div class="three">预售许可证号 模拟预售证</div>
    <input name="radiobuild" id="b5" bid="5"><span for="b5">汉风文旅产业园测试楼(成交均价：100)</span>'''
          .encode() + b''.join(f'<select id="{key}"><option value="0">all</option></select>'.encode()
                              for key in ("ROOMYT","ROOMSTATE","ROOMHX","ROOMJZMJ","ROOMTNMJ")))
    buildings, permits, expected = parse_project(root,project())
    assert expected == 2
    assert buildings[0]["floors"] == 10
    assert buildings[0]["permits"] == permits
    assert "成交均价" not in buildings[0]["name"]


def test_parse_public_rooms_and_unknown():
    items = parse_rooms(html("rooms.html"),BUILDING)
    first, second, third, fourth = items
    assert (first["number"],first["floor"],first["area"],first["unit"]) == ("901",9,141.75,"1")
    assert (second["status"],second["interior"],second["unit"]) == ("FILED",None,None)
    assert third["floor"] is None and third["restriction"]=="RESTRICTED"
    assert fourth["status"] == "UNKNOWN" and fourth["raw"] == "观察到的新状态"
    with pytest.raises(SourceError):
        parse_rooms(parse_page(b"<html>empty</html>"),BUILDING)
    root=html("rooms.html")
    root.select_one("#divRoomList table").append(root.select("tr")[1].__copy__())
    with pytest.raises(SourceError,match="重复"):
        parse_rooms(root,BUILDING)


def test_details_preserve_separate_restrictions():
    room=parse_rooms(html("rooms.html"),BUILDING)[0]
    body='<span id="ROOM_ROOMNO">901</span><span id="XSZT">可售</span><span id="SFDY">是</span><span id="SFCF">否</span>'
    result=parse_room_details(parse_page(body.encode()),room)
    assert result["status"]=="AVAILABLE"
    assert result["mortgage"]=="MORTGAGED" and result["restriction"]=="CLEAR"
    with pytest.raises(SourceError,match="不一致"):
        parse_room_details(parse_page(body.replace("可售","已售").encode()),room)


def test_catalog_pagination():
    first=html("catalog.html")
    first.select_one("#PageNavigator1_LblRecordCount").string.replace_with("2")
    first.select_one("#PageNavigator1_LblPageCount").string.replace_with("2")
    link=first.new_tag("a",id="PageNavigator1_LnkBtnNext",href="javascript:__doPostBack('ButtonNext','')")
    first.append(link)
    second=html("catalog.html")
    second.select_one("#PageNavigator1_LblRecordCount").string.replace_with("2")
    second.select_one("#PageNavigator1_LblPageCount").string.replace_with("2")
    second.select_one("#PageNavigator1_LblPageIndex").string.replace_with("2")
    second.select_one(".resultlist a")["href"]="ProjectDetailsInfo.aspx?code=24"
    adapter=YongchengHousingSourceAdapter()
    pages=iter([first,first,second])
    calls=[]
    def fake_fetch(url,data=None):
        calls.append((url,data));return next(pages)
    adapter.fetch=fake_fetch
    assert [item["id"] for item in adapter.discover_projects(FOCUS)]==["23","24"]
    assert calls[-1][1]["__EVENTTARGET"]=="ButtonNext"
    adapter.client.close()


def test_repeated_baseline_and_changes(store):
    insert(store)
    assert len(analytics.room_list(store))==4
    assert not analytics.changed(store)
    store.execute("INSERT INTO watchlists(kind,target_id,at) VALUES('room','11',?)",(AT,))
    insert(store,"same","2026-11-29T11:09:00+00:00")
    assert len(analytics.room_list(store))==4
    assert not analytics.changed(store,days=36500)
    mutate=lambda rs:[dict(r,status="SIGNED",raw="签约") if r["id"]=="11" else r for r in rs]
    insert(store,"signed","2026-11-29T11:10:00+00:00",mutate)
    insert(store,"signed-repeat","2026-11-29T11:11:00+00:00",mutate)
    assert [(r["previous"],r["current"]) for r in analytics.changed(store,days=36500)]==[("AVAILABLE","SIGNED")]
    assert len(store.rows("SELECT * FROM notifications"))==1
    insert(store,"released","2026-11-29T11:12:00+00:00")
    assert analytics.changed(store,days=36500)[0]["current"]=="AVAILABLE"


def test_missing_retains_current_snapshot(store):
    insert(store)
    insert(store,"missing",transforms=lambda rooms:rooms[1:])
    insert(store,"missing-again",transforms=lambda rooms:rooms[1:])
    assert len(analytics.room_list(store))==4
    assert len(store.rows("SELECT * FROM building_snapshots"))==1
    assert [(x["kind"],x["confirmed"]) for x in analytics.changed(store,days=36500)]==[("MISSING",0)]
    assert next(r for r in analytics.room_list(store) if r["id"]=="11")["status"]=="AVAILABLE"
    with pytest.raises(ValueError):
        insert(store,"empty",transforms=lambda _:[])


def test_mortgage_release_is_independent(store):
    insert(store,transforms=lambda rooms:[dict(r,mortgage="MORTGAGED",details_verified=True) if r["id"]=="11" else r for r in rooms])
    insert(store,"mortgage-unchanged")
    assert not analytics.changed(store,days=36500)
    insert(store,"mortgage-cleared",transforms=lambda rooms:[dict(r,mortgage="CLEAR",details_verified=True) if r["id"]=="11" else r for r in rooms])
    assert [(row["kind"],row["current"]) for row in analytics.changed(store,days=36500)]==[("MORTGAGE","CLEAR")]


def test_busy_and_abnormal_source(store,monkeypatch):
    insert(store)
    with lock(store):
        with pytest.raises(JobBusy):
            add_job(store,"focus","")
    identifier=add_job(store,"focus","")
    def fail(*_):
        raise AccessRestricted("HTTP 429")
    monkeypatch.setattr(YongchengHousingSourceAdapter,"discover_projects",fail)
    run_job(store,identifier)
    assert store.one("SELECT state FROM crawl_jobs WHERE id=?",(identifier,))["state"]=="blocked"
    assert len(analytics.room_list(store))==4


def test_partial_project_does_not_emit_observation():
    class Source:
        checkpoint=staticmethod(lambda: None)
        discover_projects=staticmethod(lambda *args:[project()])
        fetch_project=staticmethod(lambda _ :([BUILDING],[],20))
        fetch_rooms=staticmethod(lambda _:[{"id":"1","status":"SOLD","usage":"住宅"}])
    result=[]
    summary=collect(Source(),lambda k,v:result.append(k))
    assert summary=={"expected":1,"successful":0,"failed":1}
    assert "observation" not in result


def test_scoring_and_statistics(store):
    insert(store)
    rooms=analytics.room_list(store)
    r=next(r for r in rooms if r["id"]=="11")
    assert analytics.score(r,analytics.PREFERENCES)=={"score":50,"completeness":50,"unverified":["边户","朝向","价格"]}
    stats=analytics.statistics(rooms)
    assert stats["total"]==3 and stats["signed"]==1 and stats["rate"]==33.33
    quote=analytics.budget(140,6800,.95,.3,0,30)
    assert quote["total"]==904400 and quote["interest"]==0 and quote["payment"]==1758.56


def test_backup_restore_and_isolation(store,tmp_path):
    store.setting("database_mode","live")
    insert(store)
    backup=store.backup()
    assert backup.is_file()
    store.execute("INSERT INTO watchlists(kind,target_id,at) VALUES('room','11',?)",(AT,))
    restore(store,backup,"live")
    assert store.rows("SELECT * FROM watchlists")==[]
    demo=Store(tmp_path/"database"/"demo.sqlite")
    demo.setting("database_mode","demo")
    with pytest.raises(ValueError,match="模式"):
        restore(store,demo.backup(),"live")


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("ESTATE_SCHEDULER","0")
    from app import db
    monkeypatch.setattr(db,"DATA",tmp_path)
    from app.main import app
    monkeypatch.setenv("ESTATE_ALLOW_LIVE","1")
    class FixtureClient(TestClient):
        def request(self, method, url, **kwargs):
            # Keep existing query strings, especially explicit demo requests.
            if "mode=" not in url:
                url += ("&" if "?" in url else "?") + "mode=live"
            return super().request(method, url, **kwargs)
    with FixtureClient(app) as client:
        insert(app.state.stores["live"])
        yield client


def test_api_models_history_exports_and_watch(client):
    live=client.get("/api/v1/rooms?limit=2&q=9层").json()
    assert (len(live["items"]),live["total"])==(2,3)
    assert client.get("/api/v1/buildings/5/matrix?day=2026-11-29").json()["snapshot"]
    assert client.get("/api/v1/buildings/5/matrix?day=2026-11-01").json()["items"]==[]
    assert client.get("/api/v1/rooms/11?mode=demo").status_code==404
    assert client.get("/api/v1/rooms/11").json()["number"]=="901"
    assert client.post("/api/v1/watchlists",json={"target_id":"11"}).is_success
    assert len(client.get("/api/v1/watchlists").json()["rooms"])==1
    assert client.post("/api/v1/rooms/11/prices",json={"source":"测试","unit_price":6800}).is_success
    assert len(client.get("/api/v1/rooms/11/prices").json())==1
    assert client.post("/api/v1/rooms/compare",json={"ids":["11","12"]}).is_success
    assert len(client.post("/api/v1/analytics/match-rooms").json()["items"])==1
    xlsx=client.get("/api/v1/export/rooms?format=xlsx")
    assert zipfile.is_zipfile(io.BytesIO(xlsx.content))
    assert load_workbook(io.BytesIO(xlsx.content)).sheetnames==["记录","数据说明"]
    selection=client.post("/api/v1/export/selection",json={"items":[{
        "district":"A区","building":"测试楼栋","number":"1单元-1301","unit":"1","floor":13,
        "sale_area":135.5,"public_area":131.25,"position_basis":"已确认","status":"已备案",
    }]})
    workbook=load_workbook(io.BytesIO(selection.content))
    headers,room=list(workbook["记录"].values)
    room=dict(zip(headers,room))
    assert (room["房号"],room["筛选面积（㎡）"],room["公示建筑面积（㎡）"])==("1单元-1301",135.5,131.25)
    assert ("导出范围","智能选房当前筛选结果，包含全部分页") in list(workbook["数据说明"].values)
    assert client.post("/api/v1/export/report",json={"compare_ids":["11","12"]}).content.startswith(b"%PDF")
    assert client.post("/api/v1/notifications/test").is_success
    assert client.get("/api/v1/notifications").json()["total"]==1


def test_origin_guard_and_validators(client):
    assert client.get("/health",headers={"host":"remote.test"}).status_code==400
    assert client.post("/api/v1/notifications/test",headers={"origin":"http://remote.test"}).status_code==403
    assert client.post("/api/v1/analytics/budget",json={"area":0,"price":1}).status_code==422
    assert client.post("/api/v1/crawl/jobs?mode=demo",json={"kind":"focus"}).status_code==409


def test_private_tailscale_access_requires_exact_host_and_identity(client, monkeypatch):
    host = "mac.example.ts.net"
    login = "owner@example.com"
    monkeypatch.setenv("ESTATE_TAILSCALE_HOST", host)
    monkeypatch.setenv("ESTATE_TAILSCALE_LOGIN", login)
    assert client.get("/health").status_code == 200
    assert client.get("/health", headers={"host":host}).status_code == 403
    assert client.get("/health", headers={"host":host,"Tailscale-User-Login":"other@example.com"}).status_code == 403
    headers = {"host":host,"Tailscale-User-Login":login}
    assert client.get("/health", headers=headers).status_code == 200
    assert client.get("/health", headers={**headers,"host":"another.ts.net"}).status_code == 400
    assert client.get("/health", headers={**headers,"Tailscale-Funnel-Request":"?1"}).status_code == 403
    assert client.post("/api/v1/analytics/budget", json={"area":100,"price":1000},
                       headers={**headers,"origin":f"https://{host}"}).status_code == 200
    assert client.post("/api/v1/analytics/budget", json={"area":100,"price":1000},
                       headers={**headers,"origin":"https://other.test"}).status_code == 403


def test_lan_requests_require_configured_credentials(client,monkeypatch):
    import base64
    monkeypatch.setenv("ESTATE_LAN","1")
    monkeypatch.setenv("ESTATE_LAN_PASSWORD","test-fixture-credential")
    assert client.get("/health",headers={"host":"lan.test"}).status_code==401
    encoded=base64.b64encode(b"estate:test-fixture-credential").decode()
    assert client.get("/health",headers={"host":"lan.test","authorization":"Basic "+encoded}).is_success


def test_notification_subscription_and_daily_deduplication(store,monkeypatch):
    from app import jobs
    from datetime import datetime
    start=jobs.datetime
    class Today(start):
        @classmethod
        def now(cls,tz=None):
            return cls(2026,11,30,8,15,tzinfo=tz)
    monkeypatch.setattr(jobs,"datetime",Today)
    insert(store)
    store.setting("notification_events",[])
    jobs.daily_digest(store)
    assert store.rows("SELECT * FROM notifications")==[]
    store.setting("notification_events",["daily"])
    jobs.daily_digest(store)
    jobs.daily_digest(store)
    assert len(store.rows("SELECT * FROM notifications"))==1


def test_prefixed_room_number_exposes_unit_and_floor():
    root = html("rooms.html")
    row = root.select("tr")[1]
    row.find("a").string.replace_with("２单元－１３０１")
    row.find_all("td", recursive=False)[1].clear()
    room = parse_rooms(root, {**BUILDING, "floors": 13})[0]
    assert (room["number"], room["unit"], room["floor"], room["floor_basis"]) == ("２单元－１３０１", "2", 13, "number")
    assert parse_rooms(root, BUILDING)[0]["floor"] is None


def test_legacy_prefixed_positions_in_matrix_history_and_search(client):
    store = client.app.state.stores["live"]
    raw = "2单元-902"
    at = "2026-11-29T11:10:00+00:00"
    insert(store, "legacy", at, lambda rows: [
        {**row, "number": raw, "floor": None, "floor_basis": None, "unit": None}
        if row["id"] == "12" else row for row in rows
    ])
    for endpoint in ("/api/v1/buildings/5/matrix", "/api/v1/buildings/5/matrix?day=2026-11-29"):
        items = client.get(endpoint).json()["items"]
        room = next(item for item in items if item["id"] == "12")
        assert (room["number"], room["unit"], room["floor"]) == (raw, "2", 9)
    for query in ("floor=9&unit=2", "q=2单元 9层"):
        matches = client.get("/api/v1/rooms?" + query).json()["items"]
        assert [room["id"] for room in matches] == ["12"]
    assert client.get("/api/v1/rooms/12/history").json()[0]["floor"] == 9
    assert store.one("SELECT floor,unit FROM rooms WHERE id='12'") == {"floor": None, "unit": None}
    assert client.get("/api/v1/rooms/12").json()["raw"] == "备案"


def test_sold_list_label_can_be_verified_as_signed_without_a_sale_event(store):
    from app.crawler.yongcheng import parse_room_details
    def sold(rows):
        return [{**room,"status":"SOLD","raw":"已售"} if room["id"]=="11" else room for room in rows]
    def signed(rows):
        rooms = sold(rows)
        detail = parse_page('<span id="ROOM_ROOMNO">901</span><span id="XSZT">已签约</span>'.encode())
        rooms[0] = parse_room_details(detail, rooms[0])
        return rooms

    insert(store,"sold-alias-baseline",transforms=sold)
    insert(store,"sold-alias-verified","2026-11-29T11:05:00+00:00",signed)
    insert(store,"sold-alias-list-only","2026-11-29T11:06:00+00:00",sold)
    result = analytics.room_list(store, ids=["11"])[0]
    assert (result["status"],result["raw"],result["detail_sale_raw"]) == ("SIGNED","已售","已签约")
    assert result["details_at"] == "2026-11-29T11:05:00+00:00"
    assert not analytics.changed(store,days=36500)


def test_graph_reconciliation_preserves_list_snapshot_and_carries_confirmed_state(store,tmp_path):
    from hashlib import sha256
    from app.crawler.graph_status import reconcile_graph_signings
    def sold(rows):
        return [{**room,"status":"SOLD","raw":"已售"} if room["id"] in {"11","12"} else room for room in rows]

    insert(store,"graph-baseline",transforms=sold)
    previous = store.one("SELECT payload,hash FROM room_snapshots WHERE room_id='11'")
    item = {
        "building":"5","url":project()["url"],"at":"2026-11-29T11:04:00+00:00",
        "checked":[{"id":"11","number":"901","icon":"lfzt_yqy.gif"},
                   {"id":"12","number":"902","icon":"lfzt_yba.gif"},
                   {"id":"12","number":"wrong","icon":"lfzt_yqy.gif"}],
    }
    journal = tmp_path/"graph.jsonl"
    journal.write_text(json.dumps(item))
    assert reconcile_graph_signings(store,journal) == {"buildings":1,"accepted":1,"skipped":1}
    assert reconcile_graph_signings(store,journal)["accepted"] == 0
    current = store.one("SELECT payload,evidence,last_verified FROM rooms WHERE id='11'")
    assert current["last_verified"] == AT
    assert current["evidence"] == sha256(current["payload"].encode()).hexdigest()
    assert store.one("SELECT payload,hash FROM room_snapshots WHERE room_id='11'") == previous
    assert store.one("SELECT status FROM rooms WHERE id='12'")["status"] == "SOLD"
    insert(store,"graph-list-only","2026-11-29T11:06:00+00:00",sold)
    room = analytics.room_list(store,ids=["11"])[0]
    assert (room["status"],room["raw"],room["graph_status"]["label"]) == ("SIGNED","已售","已签约")
    assert room["graph_status"]["at"] == item["at"]
    assert not analytics.changed(store,days=36500)


def test_focus_collection_checks_new_list_sold_and_reuses_confirmed_evidence():
    class Source:
        checkpoint = staticmethod(lambda: None)
        discover_projects = staticmethod(lambda *_: [project()])
        fetch_project = staticmethod(lambda _: ([BUILDING], [], 2))
        fetch_rooms = staticmethod(lambda _: [
            {"id":identifier,"status":"SOLD","raw":"已售","usage":"住宅"}
            for identifier in ("11","12")
        ])

        def __init__(self):
            self.checked = []

        def fetch_room_detail(self, room):
            self.checked.append(room["id"])
            return {**room,"status":"SIGNED","detail_sale_raw":"已签约"}

    source = Source()
    events = []
    info = collect(source,lambda *event: events.append(event),verified_signings={"11"})
    assert info == {"expected":1,"successful":1,"failed":0}
    assert source.checked == ["12"]
    observed = next(payload["buildings"][0]["rooms"] for kind,payload in events if kind=="observation")
    assert [room["status"] for room in observed] == ["SOLD","SIGNED"]


def test_matrix_audit_validates_public_values_and_keeps_verified_mezzanine_on_list_refresh(store,tmp_path):
    from app.crawler.matrix_audit import reconcile_matrix
    from app.crawler.yongcheng import ROOM_HEADERS, room_from_public_list

    href = "RoomInfo.aspx?code=11"
    cells = ["901", "", "商业", "89.16", "85.40", "可售"]
    listed = room_from_public_list(BUILDING,cells,href)
    insert(store,transforms=lambda _: [listed])
    evidence = {
        "building":"5","project":"23","url":project()["url"],"list_url":BUILDING["url"],
        "at":"2026-11-29T11:04:00+00:00",
        "list":[[ROOM_HEADERS,None],[cells,href]],
        "graph":[[href,"901","/images/lfzt_ks.gif","夹层",0,0]],
    }
    journal = tmp_path/"matrix.jsonl"
    journal.write_text(json.dumps(evidence))
    assert not reconcile_matrix(store,journal)["errors"]
    assert analytics.room_list(store,ids=["11"])[0]["floor"] == 9
    evidence["graph"][0][1] = "902"
    journal.write_text(json.dumps(evidence))
    with pytest.raises(SourceError,match="已回滚"):
        reconcile_matrix(store,journal,apply=True)
    evidence["graph"][0][1] = "901"
    journal.write_text(json.dumps(evidence))
    assert reconcile_matrix(store,journal,apply=True)["positions_changed"] == 1
    insert(store,"matrix-list-refresh","2026-11-29T11:05:00+00:00",lambda _: [listed])
    verified = analytics.room_list(store,ids=["11"])[0]
    assert verified["floor"] is None and verified["floor_basis"] == "graph"
    assert verified["graph_position"]["floor_label"] == "夹层"
    assert not analytics.room_list(store,floor=9)
    evidence["at"] = "2026-11-29T11:06:00+00:00"
    evidence["graph"][0][2] = "/images/lfzt_yqy.gif"
    cells[-1] = "已售"
    journal.write_text(json.dumps(evidence))
    assert reconcile_matrix(store,journal,apply=True)["list_records_refreshed"] == 1
    event = store.one("SELECT previous,current FROM room_status_changes WHERE kind='SALE'")
    assert event == {"previous":"AVAILABLE","current":"SIGNED"}
    assert reconcile_matrix(store,journal,apply=True)["list_records_refreshed"] == 0

    class Source:
        checkpoint = staticmethod(lambda: None)
        discover_projects = staticmethod(lambda *_: [project()])
        fetch_project = staticmethod(lambda _: ([BUILDING], [], 1))
        fetch_rooms = staticmethod(lambda _: [listed])

        def fetch_room_graph(self, building):
            assert building["id"] == "5"
            return parse_page(b'''<div class="six"><table class="table_xkb"><tr><td>-1\xe5\xb1\x82</td><td>
                <table><tr><td></td><td><div class="lfzt"><a href="RoomInfo.aspx?code=11">901</a></div>
                <img src="/images/lfzt_ks.gif"></td></tr></table></td></tr></table></div>''')

    events = []
    collect(Source(),lambda *event: events.append(event),known_positions={})
    room = next(payload for kind,payload in events if kind=="observation")["buildings"][0]["rooms"][0]
    assert room["floor"] == -1
    assert room["graph_position"]["column_order"] == 1


def test_only_hanfeng_jobs_and_public_area_profiles(client):
    assert client.post("/api/v1/crawl/jobs",json={"kind":"city"}).status_code == 422
    assert client.post("/api/v1/crawl/jobs",json={"kind":"project","target":"其他楼盘"}).status_code == 422
    profiles = client.get("/api/v1/buildings/area-profiles").json()
    assert {r["usage"] for r in profiles} == {"住宅","其他"}
    assert {(r["area"],r["rooms"],r["available"]) for r in profiles if r["usage"]=="住宅"} == {
        (130.0,1,0),(141.75,1,1),(158.82,1,0),
    }
    inventory = client.get("/api/v1/analytics/selection-inventory").json()["items"]
    assert {room["area"] for room in inventory} == {130.0,141.75,158.82}
    assert len(inventory) == 3 and all(room["usage"] == "住宅" for room in inventory)
    assert any(room["status"] != "AVAILABLE" for room in inventory)


def test_focus_cleanup_keeps_hanfeng_and_its_links(store):
    from app.focus_scope import prune_outside_focus
    insert(store)
    store.execute("INSERT INTO crawl_jobs(id,kind,target,state,started) VALUES('city-full','city','','success',?)",(AT,))
    elsewhere = {**project(),"id":"204","focus":False,"name":"其他楼盘"}
    building = {**BUILDING,"id":"205","project_id":"204"}
    rooms = [{**row,"id":"out-"+row["id"]} for row in parse_rooms(html("rooms.html"),building)]
    store.observation({"project":elsewhere,"buildings":[{"building":building,"rooms":rooms}],"permits":[]},AT,"city-full")
    store.execute("INSERT INTO watchlists(kind,target_id,at) VALUES('room','out-11',?)",(AT,))
    assert prune_outside_focus(store)==1
    assert prune_outside_focus(store)==0
    assert len(analytics.room_list(store))==4
    assert store.rows("PRAGMA foreign_key_check")==[]


def test_public_defaults_are_offline_and_isolated(monkeypatch, tmp_path):
    from app import db
    from app.main import app
    monkeypatch.setattr(db, "DATA", tmp_path)
    with TestClient(app) as browser:
        status = browser.get("/api/v1/system/status").json()
        assert status["mode"] == "demo" and status["allow_live"] is False
        assert browser.get("/api/v1/rooms?mode=live").status_code == 403
        assert browser.post("/api/v1/crawl/jobs", json={"kind": "focus"}).status_code == 409
        assert browser.post("/api/v1/crawl/jobs?mode=live", json={"kind": "focus"}).status_code == 403
        assert len(browser.get("/api/v1/buildings").json()) == 8
        assert len(browser.get("/api/v1/analytics/selection-inventory").json()["items"]) == 320
        assert not app.state.stores["live"].rows("SELECT id FROM projects")


def test_adapter_requires_explicit_live_opt_in():
    with YongchengHousingSourceAdapter() as adapter:
        with pytest.raises(SourceError, match="联网采集默认关闭"):
            adapter.fetch(SOURCE)
        assert adapter.requests == 0

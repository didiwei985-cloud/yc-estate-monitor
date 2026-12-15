from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import os
import re
import time
from typing import Callable
from urllib.parse import parse_qs, quote, urljoin, urlsplit

from bs4 import BeautifulSoup
import httpx

from ..room_position import room_position

ORIGIN = "http://wangqian.ycfgj.com:8081"
SOURCE = f"{ORIGIN}/HPMS/ProjectInfoList.ASPX"
FOCUS = "汉风文旅产业园"
ALIASES = ("汉风文旅产业园", "汉风小镇文旅产业园", "汉风九里", "汉风小镇", "汉风")
STATUS = {
    "可售": "AVAILABLE", "已预定": "SUBSCRIBED", "已预订": "SUBSCRIBED", "已认购": "SUBSCRIBED",
    "已签约": "SIGNED", "签约": "SIGNED", "已网签": "SIGNED",
    "备案": "FILED", "已备案": "FILED", "已售": "SOLD",
    "回迁": "RELOCATION", "自用": "SELF_USE",
}
RESTRICTIONS = {"限制销售": "RESTRICTED", "限制房产": "RESTRICTED", "查封": "SEALED"}
ROOM_HEADERS = ["房号", "单元", "用途", "总面积(平方米)", "套内面积(平方米)", "销售状态"]


class SourceError(RuntimeError):
    pass


class AccessRestricted(SourceError):
    pass


class Stopped(SourceError):
    pass


def text(node):
    return node.get_text(" ", strip=True) if node else ""


def number(value: str) -> float | None:
    try:
        decimal = Decimal(value.replace(",", "").strip())
        return float(decimal) if decimal.is_finite() and 0 < decimal < 10**12 else None
    except InvalidOperation:
        return None


def count(node) -> int | None:
    value = text(node)
    return int(value) if value.isdecimal() else None


def parse_page(content: bytes, encoding: str | None = None):
    for codec in (encoding, "utf-8-sig", "gb18030"):
        if codec:
            try:
                return BeautifulSoup(content.decode(codec), "html.parser")
            except (UnicodeError, LookupError):
                continue
    raise SourceError("无法确认页面中文编码")


def public_link(base, href, page):
    url = urljoin(base, href)
    parts = urlsplit(url)
    if f"{parts.scheme}://{parts.netloc}" != ORIGIN or parts.path.lower() != f"/hpms/{page.lower()}.aspx":
        raise SourceError("页面链接结构变化")
    code = parse_qs(parts.query).get("code", [""])[0]
    if not re.fullmatch(r"[0-9]+", code):
        raise SourceError("来源记录缺少数字标识")
    return f"{ORIGIN}/HPMS/{page}.aspx?code={code}", code


@dataclass
class CatalogPage:
    projects: list[dict]
    total: int
    index: int
    pages: int


def parse_catalog(page):
    table = page.select_one(".resultlist table")
    total = count(page.select_one("#PageNavigator1_LblRecordCount"))
    index = count(page.select_one("#PageNavigator1_LblPageIndex"))
    pages = count(page.select_one("#PageNavigator1_LblPageCount"))
    if total == 0:
        return CatalogPage([], 0, index or 1, pages or 1)
    if not table or None in (total, index, pages):
        raise SourceError("商品房目录表或分页信息缺失")
    header = [text(cell) for cell in table.select("th")]
    if header != ["序号", "项目名称", "开发企业", "项目地址"]:
        raise SourceError("商品房目录列已变化")
    projects = []
    for row in table.select("tr"):
        cells = row.find_all("td", recursive=False)
        if not cells:
            continue
        link = cells[1].find("a", href=True) if len(cells) == 4 else None
        if not link or not text(link):
            raise SourceError("商品房目录包含不完整记录")
        url, code = public_link(SOURCE, link["href"], "ProjectDetailsInfo")
        projects.append(dict(id=code, name=text(link), developer=text(cells[2]), address=text(cells[3]), url=url,
                             focus=text(link).startswith(FOCUS)))
    if not projects:
        raise SourceError("目录声明有记录但未解析到项目")
    return CatalogPage(projects, total, index, pages)


def form_payload(page):
    form = page.select_one("form#form1")
    if not form or not form.select_one('[name="__VIEWSTATE"]') or not form.select_one('[name="txtXMMC"]'):
        raise SourceError("目录查询表单结构变化")
    return {node["name"]: node.get("value", "") for node in form.select("input[name]")
            if node.get("type", "").lower() in {"hidden", "text"}}


def parse_project(page, project):
    code = page.select_one("#hdProjectCode")
    name = text(page.select_one("#Project_XMMC"))
    script = " ".join(node.get_text() for node in page.find_all("script"))
    if not code or code.get("value") != project["id"] or name != project["name"] or "RoomList.aspx?code=" not in script:
        raise SourceError("项目标识、备案名称或房源列表入口发生变化")
    presets = {}
    for selector, key in (("ROOMYT", "rsr"), ("ROOMSTATE", "rse"), ("ROOMHX", "rhx"),
                          ("ROOMJZMJ", "jzmj"), ("ROOMTNMJ", "tnmj")):
        select = page.select_one(f"select#{selector}")
        selected = select.select_one("option[selected]") or select.find("option") if select else None
        if selected is None:
            raise SourceError("房源列表默认筛选项缺失")
        presets[key] = selected.get("value", "")
    permits = []
    permit_input = page.select_one("#presellInfo")
    if permit_input:
        for item in permit_input.get("value", "").split(";;"):
            parts = item.split(",,", 1)
            if len(parts) == 2 and parts[0].isdecimal() and parts[1].strip():
                permits.append(dict(id=parts[0], number=parts[1].strip(),
                                    url=f"{ORIGIN}/HPMS/presellCertInfo.aspx?code={parts[0]}"))
    buildings = []
    for radio in page.select('input[name="radiobuild"]'):
        identifier = radio.get("bid", "")
        label = page.find("span", attrs={"for": radio.get("id")})
        if not identifier.isdecimal() or not text(label):
            raise SourceError("未能核实楼栋 ID 或名称")
        name = re.split(r"[(（]成交均价[：:]", text(label))[0].strip()
        levels = re.search(r"[（(](\d+)层(?:\s*[+＋]\s*夹层)?[）)]", project["name"])
        previous = radio.find_previous(class_="three")
        permit_label = text(previous).removeprefix("预售许可证号").strip()
        base = f"{ORIGIN}/HPMS/RoomList.aspx"
        url = str(httpx.URL(base, params={"code": identifier, **presets}))
        buildings.append(dict(id=identifier, project_id=project["id"], name=name, url=url,
                              floors=int(levels[1]) if levels and name in project["name"] else None,
                              permits=[permit for permit in permits if permit["number"] == permit_label]))
    if not buildings or len({b["id"] for b in buildings}) != len(buildings):
        raise SourceError("楼栋列表为空或出现重复 ID")
    return buildings, permits, count(page.select_one("#lblHZYSZTS"))


def parse_rooms(page, building):
    table = page.select_one("#divRoomList table.data_table")
    if not table or [text(cell) for cell in table.select("th")] != ROOM_HEADERS:
        raise SourceError("销控列表为空或列结构发生变化")
    rooms = []
    seen = set()
    for row in table.select("tr"):
        cells = row.find_all("td", recursive=False)
        if not cells:
            continue
        link = cells[0].find("a", href=True) if len(cells) == 6 else None
        if not link or not text(link) or not text(cells[2]):
            raise SourceError("房源行结构发生变化")
        room = room_from_public_list(building, [text(cell) for cell in cells], link["href"], cells[5].get("bgcolor"))
        if room["id"] in seen:
            raise SourceError("房源列表出现重复来源 ID")
        seen.add(room["id"])
        rooms.append(room)
    if not rooms or page.select('[id*="LnkBtnNext"][href]'):
        raise SourceError("销控房源为空或出现尚未支持的分页")
    return rooms


def room_from_public_list(building, cells, href, color=None):
    door, source_unit, usage, area, interior, raw = cells
    url, code = public_link(building["url"], href, "RoomInfo")
    unit, floor = room_position(door, source_unit, building["floors"])
    return dict(id=code, building_id=building["id"], project_id=building["project_id"], number=door,
                unit=unit, floor=floor, floor_basis="number" if floor else None, usage=usage,
                area=number(area), interior=number(interior), status=STATUS.get(raw, "UNKNOWN"),
                restriction=RESTRICTIONS.get(raw), mortgage=None, raw=raw, raw_color=color,
                url=url + "&PCODE=" + building["project_id"])


def parse_room_details(page, room):
    if text(page.select_one("#ROOM_ROOMNO")) != room["number"]:
        raise SourceError("房源明细房号与销控表不一致")
    raw = text(page.select_one("#XSZT"))
    detail_status = STATUS.get(raw)
    detail_restriction = RESTRICTIONS.get(raw)
    if not raw:
        raise SourceError("房源明细销售状态未公开")
    verified_signing = room["raw"] == "已售" and detail_status == "SIGNED"
    if raw != room["raw"]:
        same_status = detail_status is not None and detail_status == room["status"]
        same_restriction = detail_restriction is not None and detail_restriction == room["restriction"]
        if not (same_status or same_restriction or verified_signing):
            raise SourceError("房源明细销售状态与销控表不一致")
    mortgage = text(page.select_one("#SFDY"))
    sealed = text(page.select_one("#SFCF"))
    if verified_signing:
        room = {**room, "status": detail_status, "detail_sale_raw": raw}
    return {**room, "details_verified": True, "layout": text(page.select_one("#ROOM_FWHX")) or None,
            "public_price": number(text(page.select_one("#ROOM_PRICE"))),
            "mortgage": {"是": "MORTGAGED", "否": "CLEAR"}.get(mortgage),
            "restriction": "SEALED" if sealed == "是" else room["restriction"] or ("CLEAR" if sealed == "否" else None)}


def parse_permit(page, permit):
    information = {}
    for row in page.select("tr"):
        cells = row.find_all("td", recursive=False)
        for index in range(0, len(cells) - 1, 2):
            label = text(cells[index]).strip("：:")
            value = text(cells[index + 1])
            if value and label:
                information[label] = value
    if not any(permit["number"].replace(" ", "") in value.replace(" ", "") for value in information.values()):
        raise SourceError("许可详情编号未能核对")
    return {**permit,
            "issued": next((value for key, value in information.items() if key in {"发证日期", "发证时间", "批准日期"}), None),
            "scope": next((value for key, value in information.items() if key in {"预售范围", "批准销售范围", "批准预售范围"}), None)}


class YongchengHousingSourceAdapter:
    def __init__(self, checkpoint: Callable[[], None] = lambda: None, *, timeout=20):
        self.client = httpx.Client(timeout=timeout, follow_redirects=False, trust_env=False)
        self.checkpoint = checkpoint
        self.last_request = None
        self.requests = 0
        self.last_ms = None
        self.public_headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.client.close()

    def fetch(self, url, data=None):
        if not url.startswith(f"{ORIGIN}/HPMS/") or urlsplit(url).fragment:
            raise SourceError("请求目标超出已确认公开页面")
        return self._request(url, "GET" if data is None else "POST", data=data)

    def _request(self, url, method, **kwargs):
        if os.getenv("ESTATE_ALLOW_LIVE") != "1":
            raise SourceError("联网采集默认关闭")
        for attempt in range(4):
            self.checkpoint()
            if self.last_request is not None:
                time.sleep(max(0, 3 - (time.monotonic() - self.last_request)))
            self.checkpoint()
            self.last_request = time.monotonic()
            self.requests += 1
            try:
                reply = self.client.request(method, url, **kwargs)
                self.last_ms = round((time.monotonic() - self.last_request) * 1000)
                self.public_headers = {"server": reply.headers.get("server"), "content-type": reply.headers.get("content-type"),
                                       "encoding": reply.charset_encoding}
                if reply.status_code in {401, 403, 429} or reply.has_redirect_location:
                    raise AccessRestricted(f"公开源返回 HTTP {reply.status_code}，已停止")
                if reply.status_code >= 500:
                    raise httpx.HTTPStatusError("source unavailable", request=reply.request, response=reply)
                if reply.status_code != 200 or len(reply.content) > 12_000_000:
                    raise SourceError(f"异常 HTTP 响应 {reply.status_code}")
                page = parse_page(reply.content, reply.charset_encoding)
                if re.search("验证码|验证挑战|访问过于频繁", text(page.title)) or page.select_one('input[name*="captcha" i]'):
                    raise AccessRestricted("页面要求访问验证，已停止")
                return page
            except (httpx.TransportError, httpx.HTTPStatusError) as error:
                if attempt == 3:
                    raise SourceError(f"来源连接失败（{type(error).__name__}）") from error
                time.sleep(2**attempt)

    def test_connection(self):
        page = self.fetch(SOURCE)
        catalog = parse_catalog(page)
        return {"ok": True, "title": text(page.title), "records": catalog.total,
                "pages": catalog.pages, "response_ms": self.last_ms, "url": SOURCE}

    def discover_projects(self, query="", page_callback=lambda _: None):
        page = self.fetch(SOURCE)
        if query:
            data = form_payload(page)
            data.update(txtXMMC=query, btnQuery="查询")
            page = self.fetch(SOURCE, data)
        current = parse_catalog(page)
        expected = (current.total, current.pages)
        seen = {}
        while True:
            for project in current.projects:
                if project["id"] in seen:
                    raise SourceError("目录分页返回了重复备案 ID")
                seen[project["id"]] = project
            page_callback(current)
            if current.index >= current.pages:
                break
            target = page.select_one("#PageNavigator1_LnkBtnNext[href]")
            event = re.fullmatch(r"javascript:__doPostBack\('([^']+)','([^']*)'\)", target["href"]) if target else None
            if not event:
                raise SourceError("目录下一页表单回发结构变化")
            data = form_payload(page)
            data.update(__EVENTTARGET=event[1], __EVENTARGUMENT=event[2])
            page = self.fetch(SOURCE, data)
            parsed = parse_catalog(page)
            if parsed.index != current.index + 1 or (parsed.total, parsed.pages) != expected:
                raise SourceError("目录分页总数或当前页发生变化")
            current = parsed
        if len(seen) != expected[0]:
            raise SourceError(f"目录记录数校验失败（解析 {len(seen)} / 页面声明 {expected[0]}）")
        return list(seen.values())

    def fetch_project(self, project):
        return parse_project(self.fetch(project["url"]), project)

    def fetch_rooms(self, building):
        return parse_rooms(self.fetch(building["url"]), building)

    def fetch_room_graph(self, building):
        identifier = building["id"]
        if not re.fullmatch(r"[0-9]+", identifier):
            raise SourceError("未能核实图形销控楼栋 ID")
        # The public project page uses this exact read operation for the unfiltered graphic.
        xml = ('<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n'
               '<param funname="SouthDigital.TMSFW.CBuildTableEx.GetPublicHTML">\n'
               f'<item>{identifier}</item>\n<item> 1=1</item>\n</param>\n')
        url = f"{ORIGIN}/Common/Agents/ExeFunCommon.aspx?req={time.time_ns() // 1_000_000}"
        return self._request(url, "POST", content=quote(xml, safe="?=/"), headers={"Content-Type": "text/plain;charset=UTF-8"})

    def fetch_room_detail(self, room):
        return parse_room_details(self.fetch(room["url"]), room)

    def fetch_permit(self, permit):
        return parse_permit(self.fetch(permit["url"]), permit)

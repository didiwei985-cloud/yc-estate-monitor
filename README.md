# 永城房产观察 · YC Estate Monitor

[下载演示版](https://github.com/didiwei985-cloud/yc-estate-monitor/releases/latest) · [本地运行](#本地运行) · [数据说明](#数据说明) · [MIT](LICENSE)

**从一套可售房源，找到它在小区、楼栋和楼层里的位置。** 在手机上按面积、户位和楼层筛选，点「规划图定位」查看楼栋，再打开同层销控表。回到电脑上可以对比房源、记录报价，或导出筛选结果。

A local housing inventory app with a clickable site plan, floor-by-floor availability, historical snapshots and Excel export. The demo generates 320 fictional homes across eight buildings. Live collection is disabled by default.

> 以下截图来自实际运行的开源版。房源、销售记录、面积和规划示意图均为模拟内容。项目由个人开发，与当地主管部门及开发企业无隶属关系。

![分区示意图展示 8 栋模拟楼和选中楼栋的面积分布](docs/plan.png)

<table>
<tr>
<td width="32%" align="center"><a href="docs/mobile.png"><img src="docs/mobile.png" width="100%" alt="手机端筛选模拟房源并定位"></a></td>
<td width="68%" align="center"><a href="docs/matrix.png"><img src="docs/matrix.png" width="100%" alt="按单元、楼层和户位查看销控"></a><br><a href="docs/overview.png"><img src="docs/overview.png" width="100%" alt="观察销售状态、趋势和库存"></a></td>
</tr>
</table>

[手机选房](docs/mobile.png) · [电子销控](docs/matrix.png) · [数据总览](docs/overview.png)

## 试着找一套房

1. 进入「智能选房」，选 **C 区**，保留「可售」条件，点「导出筛选结果」查看 Excel 中的面积和户位依据。
2. 在任一候选房源上点「规划图定位」。打开「查看该层销控」，核对同一房号在楼层中的位置。
3. 点开房号，收藏、记录一笔示例报价，再添加第二套房源进行对比。可在「购房预算」调整首付比例、贷款利率和期限。
4. 切换历史快照查看以往的房源状态。首次观测建立基线，后续变化按观测时间记录，无法由此确定实际成交时间。

## 本地运行

支持 macOS、Linux 或 Windows 下的 WSL。需要 Python 3.12 及以上、Make。首次安装依赖需要联网。服务只监听本机，使用浏览器打开 [127.0.0.1:17940](http://127.0.0.1:17940)。按 Ctrl+C 停止。

### 方式一 · 下载已构建前端的演示包

从 [Releases](https://github.com/didiwei985-cloud/yc-estate-monitor/releases/latest) 下载文件名以 `-demo.zip` 结尾的压缩包，解压后在包含 Makefile 的目录运行以下命令。此方式只安装 Python 依赖。

```sh
make backend
make start
```

### 方式二 · 从源码构建

额外需要 Node.js 与 pnpm。发布时使用 Node.js 26 和 pnpm 11。

```sh
git clone https://github.com/didiwei985-cloud/yc-estate-monitor.git
cd yc-estate-monitor
make demo
```

以后直接运行 `make start`。使用特定 Python 版本时，可以传入 `PYTHON=python3.12`。开发前端时，另开终端执行 `cd frontend && pnpm dev`，访问 [127.0.0.1:17942](http://127.0.0.1:17942)。

## 数据说明

- **演示数据**由 [生成器](backend/app/demo.py) 在首次启动时创建。4 个分区 × 2 栋 × 10 层 × 每层 4 户，共 320 套，包含连续 9 天的模拟快照。
- **模拟出售面积**来自[虚构的户位表](frontend/src/hanfengSaleAreas.ts)，与模拟备案建筑面积分列。示意图和户位仅匹配演示楼栋。真实模式按公示建筑面积筛选。
- **状态统计**区分可售、已预定、已签约、已备案、已售等状态。只有明确标记「可售」的房源才进入默认候选。无法核实的缺失记录不会自动计为售出。
- **本地存储**使用独立的 `data/database/demo.sqlite` 和 `data/database/live.sqlite`。演示模式下输入的报价、备注和收藏也会留在本机。请勿提交数据目录、个人导出文件、访问凭据或真实图纸。
- **可选公示适配器**保留了针对永城汉风文旅产业园公开页面的解析逻辑。应用默认关闭联网采集和调度。仅在有权访问且符合来源使用规则时，才可用 `make start ESTATE_ALLOW_LIVE=1` 开启手动采集入口。适配器串行请求，间隔至少 3 秒，遇到访问限制或验证页面停止。页面结构和可用性可能变化。演示与自动化测试均无需访问该网站。

## 代码与测试

| 目录 | 内容 |
| --- | --- |
| [frontend/src](frontend/src) | Vue 3、TypeScript、Pinia、ECharts，包含筛选、示意图联动和逐层销控 |
| [backend/app](backend/app) | FastAPI、SQLite、快照与变化统计、预算计算、Excel 和 PDF 导出 |
| [backend/tests](backend/tests) | 使用本地测试样本核对解析、状态变化、导出和数据隔离 |
| [frontend/tests](frontend/tests) | Playwright 桌面 Chromium 与模拟 iPhone 的 WebKit 流程 |

```sh
make setup
make test
make browsers
make e2e
```

浏览器测试会在临时目录和独立端口启动服务，结束后清理。API 文档位于本地服务的 [docs 页面](http://127.0.0.1:17940/docs)。

项目源码和原创演示素材采用 [MIT 许可证](LICENSE)。前端构建时生成 `frontend/dist/THIRD-PARTY-LICENSES.md`，列出打包依赖的许可说明。

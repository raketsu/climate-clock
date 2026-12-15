# climate-clock：城市气温降水气候图生成器

输入城市名或经纬度，查询 Open-Meteo 历史数据，聚合为多年**月气候态**，绘制气温折线 + 降水柱状图，输出自包含 HTML/SVG 报告或交互网页；同时给出**最近的实测站**做对照（更近时直接改用实测站数据）。

- **核心零依赖**：数据获取、缓存、聚合、SVG/HTML 输出与 CLI 只用 Python 标准库（3.10+）。
- **中文地名可查**：内置 17,855 条中国地名索引（含县/区/镇与别名），`三门县`、`海游`、`杭州市` 都能命中。
- **支持经纬度**：`31.2304,121.4737`、`31°13'49"N 121°28'25"E`、`北纬31.23 东经121.47` 均可直接查询。
- **数据位置透明**：每次都标注实际取数的网格点名称、行政区归属（乡 → 县 → 地区 → 省 → 国家；境外为中英文对照），以及与查询点的距离、方位；该点无数据时自动改用直线距离最近且有数据的城市。
- **两种图式**：常规双轴图、Walter-Lieth 标准气候图（1℃:2mm、Gaussen `P<2T` 干湿月）。
- **额外两张图**：离线可缩放世界地图（标注查询点/数据点）、风向玫瑰图（16 扇区 × 5 档风速）。
- **工程化**：`pyproject.toml` 打包、`climate-clock` 命令、SQLite 缓存、251 项单元测试、GitHub Actions。

## 快速开始

### 1. 零依赖 CLI（立即可用）

```bash
# 联网查询北京（默认 2017 年至当前年），生成 北京_气候图.html
python -m climate_clock 北京

# 按经纬度查询（支持 29.12,121.37 / 29.12N 121.37E / 北纬29.12 东经121.37）
python -m climate_clock 29.1236,121.3734 --years 2017 2025
python -m climate_clock --lat 29.1236 --lon 121.3734

# 指定年份、Walter-Lieth 标准图、输出路径
python -m climate_clock Beijing --years 1991 2020 --style walter --out beijing.html

# 同名城市选第 2 个候选；机器可读 JSON 输出
python -m climate_clock Paris --pick 2 --json

# 附最近实测站对照表（默认只报距离方位，不取数）
python -m climate_clock 北京 --station

# 精简输出：不要地图 / 不要风向 / 不要就近回退
python -m climate_clock 三亚 --no-map --no-fallback

# 离线演示（自带样例，不联网）
python -m climate_clock --offline --sample sample/beijing_2025_daily.json --city 北京 --out demo.html

# 缓存管理
python -m climate_clock --cache-info
python -m climate_clock --clear-cache
```

生成的 HTML 完全自包含：内联 SVG 气候图、风向玫瑰、世界地图、指标卡、12 个月数据表与下载按钮，浏览器直接打开即可；**地图缩放不依赖网络**。

### 2. 安装为包（可选）

```bash
pip install -e .            # 安装后可直接使用 climate-clock 命令
pip install -e ".[web]"     # 连同 Streamlit / matplotlib / pandas
pip install -e ".[zh]"      # 拼音兜底（pypinyin），可选
pip install -e ".[all]"     # 全部可选依赖
```

### 3. Streamlit 网页界面

```bash
pip install -r requirements.txt
streamlit run app.py
```

左侧「查询设置」提供**两种输入方式**，用单选按钮切换：

| 方式 | 控件 |
|---|---|
| 城市名 | 一个文本框，支持中文/英文，也可写 `三门, 浙江` 消歧 |
| 经纬度 | 第一行经度：`度`（留空，可 1 位小数）+ `分`（默认 `0.0`，可 1 位小数）+ `E / W`；<br>第二行纬度：`度`（留空，可 1 位小数）+ `分`（默认 `0.0`，可 1 位小数）+ `N / S` |

度数留空时不发起查询并给出提示；度与分合计超出 90°/180° 时直接报错（如纬度 90°30′）。
半球方向只用字母 `E / W / N / S`，填好后侧栏实时显示换算结果（如 `31.7083°N, 121.5000°E`）。
其余功能：同名城市下拉消歧、年份范围、样式切换、PNG/SVG/HTML 下载、地图与风向玫瑰、数据表与缓存清理。

### 4. 纯浏览器版（Pyodide，无需服务器）

Python 跑在浏览器里（Pyodide / WebAssembly），没有后端、不需要安装、不用部署：

```bash
python scripts/build_web_bundle.py     # 把核心包打成 web/pkg/climate_clock.zip
python scripts/serve_web.py            # 打开 http://127.0.0.1:8765/
```

| 文件 | 作用 |
|---|---|
| `web/index.html` | 页面与样式（单文件，无构建步骤） |
| `web/app.js` | 加载 Pyodide、解包、调用 Python、把报告塞进 iframe |
| `web/bridge.py` | Python 侧桥接：主查询 `render(city, start, end)` / `render_at(lat, lon, …)`，按需 `render_wind(…)` 与 `render_station(…)` |
| `web/pkg/climate_clock.zip` | 脚本生成的核心包（1.7 MB，含 1.7 万个中国地名与世界国界） |
| `web/vendor/pyodide/` | 自托管的运行时（13 MB，来自 `npm install pyodide`），断网也能加载 |
| `web/standalone.html` | 单文件版（约 10.8 MB，内嵌核心包、桥接脚本与 Pyodide 运行时），双击即可离线启动，不依赖同级目录与 CDN |
| `web/edge-functions/api/om/[target].js` | 同源转发边缘函数：`/api/om/{archive,geocode}` → Open-Meteo，网页探测到直连不通时自动启用 |

`web/index.html` 需要同级目录里的 `pkg/`、`bridge.py`、`vendor/`，因此**必须通过 HTTP 打开**
（`python scripts/serve_web.py`）。直接双击会因浏览器拦截模块加载而失败，页面上会给出提示。

想不依赖任何服务、直接发给别人，用单文件版：

```bash
python scripts/build_standalone.py     # 生成 web/standalone.html
```

单文件版把核心包（base64）、`bridge.py` 与 Pyodide 运行时（5 个文件各自 gzip+base64，约 8 MB）
全部内嵌进 HTML：`file://` 双击即可离线启动（实测约 2.5 秒就绪，零运行时网络请求），
不再依赖任何 CDN——直连 jsDelivr / unpkg 都不通的网络里也能用。查询取数本身仍需联网访问
Open-Meteo。想打小包可加 `--no-runtime`（约 2.9 MB），运行时改为联网加载。
需较新浏览器（支持 `DecompressionStream`：Chrome 80+ / Edge / Safari 16.4+ / Firefox 113+）。

**取数通道**：网页版（http/https 打开）启动时先探测能否直连 Open-Meteo——能直连就一直直连、失败再试转发；直连不通（部分校园网出口把 open-meteo.com 的 443 丢包）则自动改走本站同源转发 `/api/om/{archive,geocode}`（`web/edge-functions/api/om/[target].js`，随 `web/` 一起部署）。单文件版（`file://` / `content://`）没有同源后端，只能直连。命令行也可复用转发：`CLIMATE_OM_PROXY=https://<站点>/api/om python -m climate_clock 武汉`。

页面上的输入方式与 Streamlit 版一致：

- **按城市**：直接输入中文/英文城市名。
- **按经纬度**：经度、纬度各一行，分别填「度 / 分 / 半球」（E/W、N/S），度与分都接受 1 位小数；
  度留空则无法查询，分超过 59.9 会被拒绝。
- **不选时段**：统计时段固定为 2017 年至当前年，说明文字里会写出来；当年还没过完的月份由后端剔除，
  不会把几天的数据当整月平均。
- **两个按需按钮**：报告生成后，工具条（在报告上方）出现「查询最近实测站」与「加载风向」，
  只有点击才发请求；实测站按钮会先给出站名、距离与方位，取回后把对照表插到报告末尾。

页面支持两种查询方式：**按城市**（`render`）与**按经纬度**（`render_at`），
后者直接调用 `service.result_from_coords`，输出与命令行 `--lat/--lon` 一致。

城市名解析顺序：本地中文索引 → Open-Meteo 地理编码（去后缀/拼音回退）→ **世界索引中文译名兜底**。
第三级用于接口查不到中文名的情况，例如「大阪」在接口里返回空、「东京」只返回国内同名村庄；
此时用 Natural Earth 的 `NAME_ZH` 直接命中大阪市（275 万）与东京都（973 万）。
若当前候选只是国内小地名（人口 < 2 万且非首都/首府），而世界索引里有精确同名的大城市
（人口 ≥ 10 万或 PPLC/PPLA），则自动改用后者——但「东京城」这类精确到全名的查询不受影响。

与命令行版共用同一套核心代码，唯一改动在 `http.py`：`sys.platform == "emscripten"` 时
自动改走 `pyodide.http.open_url`（同步 XHR），其余环境仍是 `urllib`，行为不变。
两个 Open-Meteo 接口都返回 `Access-Control-Allow-Origin: *`，浏览器可直连，
因此查询消耗的是**访客本机出口 IP** 的免费额度，与部署方无关。

实测（Pyodide 3.14 运行时，走与浏览器相同的 `open_url` 路径）：三门 2016–2025 用时 13 秒，
报告 88 KB，含 Walter-Lieth 图、风向玫瑰与世界地图；数据点标注为
`三门（三门县 · 台州市 · 浙江 · 中国）`，距查询点 3.3 km。

### 实测结果（2026-12-09）

北京 2016–2025：年平均气温 **13.4 ℃**、年降水 **647.3 mm**，湿润月 9 个 / 干旱月 3 个（半干旱）；
主导风向 **南西南**（11% 天数）、平均风速 4.8 m/s；ERA5 网格点距城市中心 3.5 km（西西南）。
示例输出见 `demo/北京气候图_真实数据_双轴.html`、`demo/北京气候图_真实数据_Walter.html` 及同名 PNG。

### 实测结果（2026-12-11，默认时段改为 2017 至当前年）

北京 2017–2025：年平均气温 **13.46 ℃**、年降水 **644.2 mm**，湿润月 9 个 / 干旱月 3 个（半干旱）。
与 2016–2025 相比气温高 0.06 ℃、降水少 3.1 mm —— 北京一带的换源台阶不明显；
但在模式差异大的地区（山区、海陆交界）这一差值可达 1 ℃ 量级，这也是默认避开 2016 的原因。

北京 2017–2026（当前年，12 月未过完已剔除）：**13.54 ℃ / 645.9 mm**，比 2017–2025 高 0.08 ℃。

## 经纬度查询、就近回退与数据位置

### 支持的坐标写法

| 写法 | 示例 |
|---|---|
| 十进制度 | `31.2304,121.4737`、`31.2304 121.4737` |
| 带方向字母 | `31.23N 121.47E`、`N31.23 E121.47`、`31.23°N 121.47°E` |
| 度分秒 | `31°13'49"N 121°28'25"E`、`31° 13′ 49″ N 121° 28′ 25″ E` |
| 中文经度纬度 | `北纬31.23 东经121.47` |
| 命令行参数 | `--lat 31.2304 --lon 121.4737` |

解析在 `climate_clock/query.py::parse_coords`：先做 NFKC 归一化与分秒符号替换，再用带前后半球字母的 token 正则取两个分量；
两个分量之间只允许逗号/分号/空格，因此 `31.23N121.47E` 这类无分隔写法会被拒绝而不是猜错。
若首个分量超过 90，按“经度, 纬度”理解。查询点名称按最近地名反查（15 km 内命名为“三门附近”，否则用十进制坐标）。

### 距离始终标注

ERA5 是 0.25° 格点（约 28 km），**接口返回的坐标是所用网格单元中心**，与请求点天然存在偏移。
所以即使普通城市查询，报告也会写明：

```
数据点: 数据取自 三门（三门县 · 台州市 · 浙江 · 中国） · 29.1388°N, 121.3448°E，距查询点 3.3 km（西西北） · 坐标输入
```

报告副标题写明“数据点 三门（三门县 · 台州市 · 浙江 · 中国） · 坐标 29.1388°N, 121.3448°E”，并配一张“数据点距离”指标卡。距离用 haversine，方位用初始方位角换算 16 方位名。

### 数据点名称与行政区归属

网格中心本身没有名字，程序用本地 GeoNames 索引反查：

- **按级别加权取最近**：`距离 − 级别加成`（PPLC 25 km / PPLA 15 / PPLA2 10 / PPLA3 5 / 乡镇 0）。
  否则北京市中心的网格点会被 1.5 km 外的街道办名字抢走（“宣武区”）而不是“北京”；
- **补县一级**：乡镇/村级地点再找最近的县级行政区（60 km 内、同省），得到完整的
  **乡 → 县 → 地区 → 省 → 国家** 归属；
- **直辖市**去掉地级市一级，避免“西城区 · 海淀 · 北京”这类 GeoNames 编码错位；
**境外同口径**：境外点位用 3.4 万个全球城镇点（GeoNames cities15000）与 Natural Earth 国界多边形：

- 名称**有中文就“中文（英文）”，没有中文只显示外文**；二级行政区（州/省/大区）同规则：
  美国 51 州、日本 47 都道府县、加拿大、澳大利亚、德国、印度、巴西、泰国等覆盖 100%，
  整体 89% 的境外城镇能给出中文州名，其余（如孟加拉 Dhaka Division）按规则只显示英文；
- 国家名优先取多边形归属，落海或无城镇时退回国家一级，两者都没有才退回十进制坐标；
- 港澳台按中国口径标注：`香港（Hong Kong） · 中国（China）`、`澳门（Macau） · 中国（China）`、
  `台北（Taipei） · 中国台湾（Taiwan, China）`。港澳点位不会被广东地名抢走（国界多边形先行判断）；
- 境外各级自带英文括号，链条改用平铺（`·`）而不是再套一层括号。

实测：

| 数据点 | 报告里显示 |
|---|---|
| 北京网格点 `39.8946°N, 116.3598°E` | 北京（中国） |
| 三门网格点 `29.1388°N, 121.3448°E` | 三门（三门县 · 台州市 · 浙江 · 中国） |
| 宁海县力洋镇附近 | 力洋（宁海县 · 宁波市 · 浙江 · 中国） |
| 乌鲁木齐网格点 | 乌鲁木齐（新疆 · 中国） |
| 巴黎 `48.8566°N, 2.3522°E` | 巴黎（Paris） · 法兰西岛（Île-de-France） · 法国（France） |
| 洛杉矶 / 纽约 | 洛杉矶（Los Angeles） · 加利福尼亚州（California） · 美国（United States of America）／纽约（New York City） · 纽约州（New York） · 美国 |
| 伦敦 / 罗马 / 悉尼 | 伦敦（London） · 英格兰（England） · 英国（United Kingdom）／罗马（Rome） · 拉齐奥（Lazio） · 意大利（Italy）／悉尼（Sydney） · 新南威尔士州（New South Wales） · 澳大利亚（Australia） |
| 达卡（无中文州名） | 达卡（Dhaka） · Dhaka Division · 孟加拉国（Bangladesh） |
| 法国中部乡下 `46.5°N, 2.5°E` | 蒙吕松（Montlucon） · Auvergne-Rhône-Alpes · 法国（France） |
| 香港 / 澳门 / 台北 | 香港（Hong Kong） · 中国（China）／澳门（Macau） · 中国（China）／台北（Taipei） · 中国台湾（Taiwan, China） |
| 太平洋 `0°N, 140°W` | `0.0000°N, 140.0000°W` |
| 图瓦 `50°N, 90°E`（40 km 内无城镇） | `50.0176°N, 90.0000°E · 俄罗斯（Russia）` |

**国家不会顶替地名。** 半径内没有城镇时，名称位置用网格坐标代替，国家只作为行政区归属出现
（`50.0176°N, 90.0000°E · 俄罗斯（Russia）`，而不是“数据点：俄罗斯”）。坐标点同样标注与查询点的
距离和方位（该点 `1.9 km（北）`），报告里对应一张“数据点距离”卡片。

`--json` 的 `provenance` 中对应 `data_name / data_county / data_prefecture / data_province / data_country / data_foreign` 字段；
Streamlit 界面在“数据位置”下列出箭头式层级（`行政层级：三门 → 三门县 → 台州市 → 浙江 → 中国`），地图标签也改用数据点名称。

已知局限：境外 40 km 内没有城镇时，名称位置只能用坐标代替、行政区只到国家一级（如大洋深处、极地或荒野）；GeoNames 个别历史名（如乌鲁木齐旧称“迪化”）已在构建时按“市”后缀重选；一些偏小的境外城镇没有中文译名，按规则只显示外文。

### 无数据时改用最近的城市

`build_result_with_fallback` 先用查询点取数，再用**有效日比例**（气温与降水同时非空的天数占比）判断是否可用，低于 90% 即视为该点无数据：

1. 在本地 1.7 万条地名索引里按大圆距离排序，取最近 3 个；
2. 逐个取数，第一个达标的就用；
3. 全部不达标时保留原始结果（数据不全但比直接报错有用），并说明原因。

回退结果的 `reason` 会写成“原位置无可用数据，改用最近的「XX」（12 km）”，地图上同时画出查询点与数据点并用虚线连接。

> 实际上 ERA5 全球覆盖，海洋和沙漠也有数据，所以回退很少触发；真正会触发的场景是年份越界、接口返回全 `null`，或请求点被吸附到很远的陆地格点。这一机制的价值在于**不会静默给出错误地点的数据**。

## 风向玫瑰图（按需加载）

风向**默认不取**：两个额外变量会让首次请求变慢，而多数查询只看气温降水。需要时再要：

| 入口 | 做法 |
|---|---|
| 命令行 | `--wind` |
| 浏览器版 | 报告生成后点「加载风向」按钮 |
| Streamlit | 勾选侧栏「加载风向玫瑰图（额外一次请求）」 |

点按钮时才单独发一次请求，只取 `wind_direction_10m_dominant`（日主导风向）与 `wind_speed_10m_max`（日最大风速，`wind_speed_unit=ms`），
按 `wind|纬度|经度|起止年` 单独缓存；返回的 SVG 片段替换报告里的 `<!--wind-zone-->` 占位，**不需要重新查询气温降水**。
随后在 `climate_clock/wind.py` 里按 16 扇区 × 5 档风速（<3 / 3–6 / 6–9 / 9–12 / >12 m/s）计数，
由 `output/windrose.py` 绘制堆叠环形扇区，中心显示样本天数，右侧给出平均风速与主导风向。

需要说清的两点：

- 日主导风向是 Open-Meteo 对 24 小时的聚合结果，只能反映“每天主要刮什么风”，**不是小时级频次**，也无法给出静风频率；
- 扇区方向为**风的来向**（0° 为北风），与气象惯例一致，图注里已标注。

无风向数据时整个区块自动隐藏；命令行不加 `--wind` 时报告里保留一个被注释掉的占位标记，不影响阅读。

## 实测站对照（GHCN-Daily）

再分析格点是模式值，不是某个温度计的读数。为了能对着看，程序会给出**最近的实测站**：
内置索引 14,218 个站点（同时具备 TMAX/TMIN/PRCP、近年仍在观测，327 KB gzip），
按直线距离找 200 km 内最近的 2–3 个候选，再逐个检查数据质量。

**默认不取实测站日值。** 站点数据要向 NOAA 另发一次请求（通常几秒到几十秒），
不应拖慢主查询，所以：

- 主查询只发一次 Open-Meteo 请求，随后用**本地索引**（零网络）给出最近站的名字、距离、方位、记录跨度；
- 浏览器版在工具条上给一个「查询最近实测站」按钮，点它才向 NOAA 取数；
- CLI 用 `--station`（`python -m climate_clock 北京 --station`）才会取数；
- 所有入口都会先说明「站离查询点多远、朝哪个方向」，再问要不要取，避免误以为站点就在该点上。

### 优先级规则（取数之后）

| 情况 | 处理 |
|---|---|
| 实测站比格点**更近** | CLI / Streamlit 整份报告改用实测站，格点数字不再展示；浏览器版把站点表附在后面并标注“比格点更近” |
| 实测站更远 | 先给格点数据，再附一张实测站对照表 |
| 200 km 内没有可用站 | 只给格点，并注明最近那个站为何不可用（缺测比例、未覆盖时段） |

两处都标注**与查询点的距离和方向**（例如「距查询点 15.4 km（南）」），以及站点海拔。

### 站点可用性判定

GHCN 的站点记录参差不齐（中国站点尤甚），直接算气候态会把降水总量算低。程序因此：

1. 索引层要求 TMAX/TMIN/PRCP 三要素齐全且近十年仍有观测；
2. 运行时要求该站覆盖查询时段；
3. 逐月检查，某个“年-月”有效日不足 90% 就**整月丢弃**（`aggregate.monthly_normals(min_month_ratio=0.9)`）；
4. 12 个月都必须有值，且每月至少有 3 年完整记录（时段不足 3 年时按年数放宽）。

不满足就换下一个候选，并在报告里说明“最近的站 XX（YY km）记录不完整（13%），未采用”。

### 实测结果（2016–2025 时段）

| 查询 | 结果 |
|---|---|
| 三门 | 格点 3.3 km 为主；对照站 Dachen Dao（CHM00058666）90 km（南东南），有效率 56%、每月至少 3 年 → 18.61 ℃ / 1478.3 mm（格点 18.87 ℃ / 1736.3 mm） |
| 北京 | 最近的 Beijing（CHM00054511）10 km 但 TMIN 缺测 87% → 未采用，报告注明原因 |
| 50, 90 | 格点 1.9 km 为主；最近站 Mugur-Aksy 51 km 只到 2019 年 → 未采用 |
| 48.7167, 2.3842（Orly 机场） | **实测站仅 3.4 km**，比格点 12.3 km 更近 → 只用实测站：13.01 ℃ / 654.3 mm |
| 40.779, -73.969（纽约中央公园） | 实测站 0 km、记录 100% → 只用实测站：13.72 ℃ / 1276.6 mm |

站点名沿用 GHCN 原始英文名（如 `Paris-Montsouris`、`Ny City Cntrl Park`），国别按 FIPS→ISO 映射后显示中文。

**局限**：GHCN 的中国站点普遍只有 50–60% 的要素覆盖（多数年份缺 TMIN），因此国内点位大多只能“格点为主 + 站点点缀或注明不可用”；
国外站点间距通常几十公里，与格点的差异既来自观测与模式，也来自海拔与地形代表性。

## 位置示意图（离线可缩放世界地图）

报告底部是一张等距圆柱投影的世界地图，陆地轮廓来自**内置的 Natural Earth 110m 数据**（公有领域，gzip 后 21 KB），
因此不请求任何在线瓦片，断网也能缩放：

- 查询点：空心蓝圈；数据点：实心红点；两点相距较远时用红色虚线连接并标注距离；
- 两点在世界尺度上重合（相差不到 1 px）时合并成一个“蓝圈套红点”，距离直接写进标签；
- 交互：滚轮以光标为中心缩放（最大 24×）、按住拖拽平移、双击或 ⌂ 复位，`＋ / －` 按钮备用；
- 标记半径、描边与字号随缩放反向变化，放大后仍保持屏幕上的固定大小；
- 极区裁剪到 ±86°，避免等距圆柱在极点附近的极端拉伸。

数据文件由脚本生成，可随时重建：

```bash
# Natural Earth 110m land（公有领域）
curl -O https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_land.geojson
python scripts/build_world_map.py --input ne_110m_land.geojson
# 已写入 climate_clock/data/world_land_110m.json.gz：128 个环 / 5122 个点 / 21 KB
```

`--no-map` 可跳过该区块；未随包提供地图数据时也会自动省略，不影响其他内容。

## 中文地名检索：为什么需要本地索引

第一版直接用 Open-Meteo Geocoding API 查中文名，遇到过一个典型问题：

| 查询 | 结果 | 原因 |
|---|---|---|
| `三门` | ✅ 命中（浙江台州） | GeoNames 收录的是“三门”而不是“三门县” |
| `三门县` | ❌ 空 | 带后缀“县”后与索引名不再前缀匹配 |
| `三门, 浙江` | ✅ 命中 | 逗号限定符按省份过滤 |
| `海游` | ❌ 空 | Open-Meteo 返回的 `name` 是 `Haiyou`，中文只在 alternate names 里 |
| `Haiyou` | ✅ 命中 | 同上 |

而返回的 `admin1/admin2` 又是中文，于是出现“拼音能查、中文查不到、显示却是中文”的割裂。现在用两档策略彻底解决：

**第一档：查询归一化 + 兜底链**（`climate_clock/query.py`）

- NFKC 归一化，全角逗号/空格/`·` 统一；`台州市` → `台州`（剥掉 `自治县/县/区/旗/市/镇/乡/街道/盟` 等后缀）。
- 从 `浙江台州三门县`、`三门, 浙江` 这类写法中拆出省、市与核心地名（注意避开“三门峡”被误拆成“三门”）。
- 依次尝试 `core` → `term` → `core, 省` → `拼音` 四个变体，任一命中即返回，全部失败才报 `LocationNotFound`。

**第二档：内置中国地名索引**（`climate_clock/local_index.py` + `data/china_places.json.gz`）

- 17,855 条，字段：地名、别名（简体/繁体/拼音）、省、地级市、经纬度、人口、要素码、来源；另有 **2,895 条县级行政区**（县/区/县级市/旗）中心点表，用于给任意坐标补上“县”这一级。
- 由 GeoNames `CN.zip` + `admin2Codes.txt` 离线生成（见下节），随包分发（470 KB，gzip）。
- 精确 > 前缀 > 包含，单字只允许精确匹配；地级市名称优先取 `PPLA2` 记录，避免乡镇名覆盖市名。
- 本地命中直接返回，**不发起网络请求**，因此离线也能查中文地名。

**排序**（`climate_clock/ranking.py`）：匹配质量（精确 0 / 前缀 1 / 包含 2）→ 省匹配 → 市匹配 → 要素等级 → 人口 → 来源（本地优先）。

实测：

```bash
python -m climate_clock 三门县 --years 2016 2025 --out demo/三门县_气候图.html
#   1. 三门 / 台州市 / 浙江 / 中国 [本地索引] (29.12358, 121.37344)
#   2. 三门峡市 / 河南 / 中国 [本地索引]
#   3. 三门坡镇 / 海南 / 中国 [本地索引]
# 已选择: 三门 / 台州市 / 浙江 / 中国（来源：本地中文索引）
# 年平均气温: 18.87 ℃ / 年降水量: 1736.3 mm / 湿润月 12 个
```

`海游`（三门县政府驻地）同样命中 `海游 / 台州市 / 浙江`，并因坐标相同直接复用缓存。输出见 `demo/三门县_气候图.html`、`demo/海游_气候图.html`。

### 重建地名索引

```bash
# 1. 下载 GeoNames 中国数据（CC BY 4.0，约 31 MB）与行政区划码表
curl -O https://download.geonames.org/export/dump/CN.zip
curl -O https://download.geonames.org/export/dump/admin1CodesASCII.txt
curl -O https://download.geonames.org/export/dump/admin2Codes.txt

# 2. 重新生成 climate_clock/data/china_places.json.gz
python scripts/build_china_index.py --cn-zip CN.zip \
    --admin2 admin2Codes.txt --out climate_clock/data/china_places.json.gz --limit 30000

# 3. 境外城镇点与国界（cities15000.zip、NE 110m/10m 国界、10m 城市点、admin1CodesASCII.txt）
python scripts/build_world_index.py --cities cities15000.zip \
    --ne-pop ne_10m_populated_places.geojson \
    --ne-countries ne_110m_admin_0_countries.geojson \
    --ne-countries-detail ne_10m_admin_0_countries.geojson \
    --admin1 admin1CodesASCII.txt --out-dir climate_clock/data
```

脚本只保留 `PPL/PPLA*/PPLC`，并要求有人口数据或带乡镇类别名，最终按要素等级+人口排序截断；同时把 `ADM3`（县级）记录另存为 `counties`，供坐标反查补县名。地名数据版权归 GeoNames（CC BY 4.0），分发时请保留署名。

## 两种图表样式

| 样式 | 说明 |
|---|---|
| `normal` | 左轴降水柱（mm）、右轴气温折线（℃） |
| `walter` | 1℃:2mm 耦合刻度（>100mm 压缩为 1℃:10mm），蓝=湿润月、黄=干旱月，底部黑条=霜期（月均温<0℃） |

## 数据口径与来源

- **地理编码**：优先查内置中国地名索引（离线、中文友好），未命中时回退 Open-Meteo Geocoding API 并按归一化变体逐个尝试。
- **历史数据**：Open-Meteo Historical Weather Archive API（ECMWF ERA5 再分析，1940 年至今，约 0.25° 格点，日值）。
- **气温**：每日 `(最高温+最低温)/2` → 按月平均 → 多年同月平均。
- **降水**：逐年同月总量求和 → 多年同月平均（避免缺测天数差异）。
- **风向**：日主导风向 `wind_direction_10m_dominant` 与日最大风速 `wind_speed_10m_max`（`wind_speed_unit=ms`），默认不取，按需单独请求，逐日按 16 扇区 × 5 档计数。
- **实测站**：NOAA GHCN-Daily，经由 Climate Data Online 的 `daily-summaries` 服务按日期范围取宽表 CSV（`units=metric`），只取 TMAX/TMIN/PRCP；同一站不同年份缺测很常见，故按“整月 ≥90% 有效”过滤后再聚合。
- **模型与默认时段**：请求未指定 `models`，Open-Meteo 走 `best_match` —— 2017 年起为 ECMWF IFS 9 km，2016 及以前为 ERA5 0.25°。两段数据来自不同模式，交界处有约 1 ℃ 的系统性差异，因此**默认统计时段取 2017–2025**，只覆盖 IFS 一段，避免把一个台阶平均进气候态。

  默认时段是 **2017 年至当前年**（不选时段，界面与说明里直接写出）；当年最后一个月往往只过了几天，
  `aggregate.monthly_normals(drop_from=…)` 会把“当前月”整月排除，避免把几天的降水当整月总量。

  报告与命令行都会写明本时段命中的模式：指标卡“数据来源”显示 `ECMWF IFS 9 km` / `ECMWF ERA5 0.25°` / `… 混合`，页脚补一句换源说明；自定义时段跨过 2017 年时，报告顶部会多一条黄色提示，命令行打到 stderr，网页摘要区也会标出。需要严格同源可自行改 `models` 参数（尚未做成界面开关）。
- **海拔与海域**：海拔取自 Open-Meteo 的模式地形/DEM。**海面格点会返回 0 m**，且附近没有地名、没有归属国；
  程序把这种点标成「海拔 0 m（海面）」，并在报告顶部说明「数值来自再分析模式在该格点的海面气象结果，不是陆地观测」。
  例：`45, 30` 落在黑海西部开阔水域，周边格点海拔全为 0 m，最近陆地是多瑙河三角洲（罗马尼亚 Sulina 站，约 28 km 西北）。
  判定逻辑见 `Provenance.data_offshore`：格点 + 无地名 + 无国家 + 海拔 ≤ 1 m。
- **网格吸附**：接口返回的 `latitude/longitude` 是网格中心，程序会保留并与查询点计算距离，见上文“数据位置透明”。
- **境外地名**：城镇点来自 GeoNames `cities15000`，中文译名优先取 Natural Earth 的简体 `NAME_ZH`（按人口一对一承接，3,400+ 个城镇），其次 GeoNames 中文别名，都没有就只显示外文；一级行政区中文名取自 Natural Earth 的 admin-1（10m + 50m），法国、意大利、英国、爱尔兰、韩国等源数据层级不一致的国家另用人工整理表补齐；国界取 Natural Earth 110m（港澳另取 10m 补全）。
- **非商用限制**：Open-Meteo 免费层约每天 1 万次调用；商用需 key。数据源自 Copernicus Climate Change Service，发布请保留署名。
- 再分析数据落在规则格点，API 会把坐标吸附到最近格点；最近一周可能微调，回溯研究建议避开。

## 配置

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `CLIMATE_CACHE_DIR` | `~/.climate-clock/cache` | SQLite 缓存目录 |
| `CLIMATE_CACHE_TTL` | `604800` | 缓存有效期（秒） |
| `CLIMATE_TIMEOUT` | `30` | 单次请求超时（秒） |
| `CLIMATE_RETRIES` | `2` | 失败重试次数（指数退避） |
| `CLIMATE_BACKOFF` | `0.6` | 首次退避秒数 |

## 项目结构

```
climate-clock/
├── app.py                        # Streamlit 薄入口
├── pyproject.toml                # 打包 / 可选依赖 / 命令入口
├── requirements.txt
├── LICENSE
├── .streamlit/config.toml
├── .github/workflows/tests.yml
├── climate_clock/
│   ├── config.py                 # Settings（dataclass + 环境变量）
│   ├── models.py                 # Location / DailySeries / MonthNormal / ClimateNormals
│   ├── errors.py                 # 统一异常
│   ├── http.py                   # 超时、重试、错误分类
│   ├── cache.py                  # SQLite，按条目 TTL
│   ├── api.py                    # 地理编码 + 历史日值（含网格坐标回填）+ 按需风向
│   ├── stations.py               # 实测站索引与日值（GHCN-Daily，最近站 + 覆盖率判定）
│   ├── geo.py                    # 大圆距离、方位角、坐标格式化
│   ├── query.py                  # ① 查询归一化：剥后缀、拆省市、拼音/限定变体、坐标解析
│   ├── local_index.py            # ② 内置中国地名索引（gzip JSON，lru_cache）+ 最近邻查询
│   ├── world_index.py            # 境外城市点与国界多边形（中英文名、点到国）
│   ├── ranking.py                # 候选排序：匹配质量 > 省市 > 要素 > 人口 > 来源
│   ├── aggregate.py              # 日值 -> 月气候态
│   ├── wind.py                   # 日主导风向 -> 16 扇区 × 5 档风速
│   ├── walter.py                 # 1℃:2mm 换算 + 干湿月指标
│   ├── service.py                # 编排层（就近回退、数据点溯源）
│   ├── cli.py / __main__.py      # 命令行
│   ├── webapp.py                 # Streamlit 实现
│   ├── output/svg.py             # 零依赖 SVG 气候图
│   ├── output/windrose.py        # 零依赖 SVG 风向玫瑰
│   ├── output/map.py             # 离线世界地图 + 缩放脚本
│   ├── output/html.py            # 报告组装
│   ├── output/chart_mpl.py       # matplotlib（可选）
│   ├── data/china_places.json.gz # 17,855 条地名 + 2,895 条县级行政区（GeoNames CC BY 4.0）
│   ├── data/world_places.json.gz # 34,270 个境外城镇点 + 一级行政区中文名（GeoNames + Natural Earth）
│   ├── data/world_countries.json.gz # 179 个国家/地区国界与中英文名（Natural Earth）
│   ├── data/world_land_110m.json.gz # 世界陆地轮廓（Natural Earth，公有领域）
│   ├── data/ghcn_stations.json.gz # 14,218 个实测站索引（NOAA GHCN-Daily，公有领域）
│   └── templates/report.html     # HTML 模板（与代码分离）
├── scripts/build_china_index.py  # 从 GeoNames 重建地名索引
├── scripts/build_world_index.py  # 重建境外城镇点与国界数据
├── scripts/build_world_map.py    # 从 Natural Earth 重建地图数据
├── scripts/build_station_index.py # 从 GHCN 站点/要素清单重建实测站索引
├── sample/beijing_2025_daily.json
└── tests/                        # 251 项 unittest
```

## 测试

```bash
python -m unittest discover -s tests -t . -v
```

覆盖：实测站索引与 CSV 解析、站点优先级（更近则接管报告）、按需风向、海拔溯源，以及查询归一化与变体生成、坐标解析（十进制度/度分秒/中文方向/非法值）、球面距离与方位、本地索引精确/前缀/包含匹配、按级别加权的坐标反查与县级补齐、境外城镇/国界/一级行政区中文名反查（含港澳台口径）、排序优先级、就近回退链与有效日比例、聚合（含缺测/非法日期）、Walter 换算与四种气候型、风向扇区分箱与玫瑰 SVG、地图投影与世界地图渲染、缓存 TTL/隔离/损坏、HTTP 重试与错误分类、API 解析（含网格坐标与风数组）与年份校验、服务编排、SVG 转义与空数据、HTML 模板、CLI 离线/JSON/缓存命令、Streamlit 界面冒烟（未装 streamlit 自动跳过）。GitHub Actions 在 Python 3.10/3.12/3.13 上运行。

## 依赖与环境状态

2026-12-09 已在当前环境完成下载与实测：

| 组件 | 状态 | 安装 / 下载 |
|---|---|---|
| streamlit 1.68.0 / matplotlib 3.11.2 / pandas 3.1.2 | 已安装，网页与 PNG 实测通过 | `pip install -r requirements.txt`；<https://pypi.org/project/streamlit/>、<https://pypi.org/project/matplotlib/>、<https://pypi.org/project/pandas/> |
| setuptools 84.2.1 / build 1.6.1 | 已安装，wheel 构建成功 | `pip install setuptools build`；<https://pypi.org/project/setuptools/>、<https://pypi.org/project/build/> |
| pytest 9.2.0 | 已安装，251 项测试通过 | `pip install pytest`；<https://pypi.org/project/pytest/> |
| pypinyin ≥0.51 | 可选，未安装时仅跳过拼音兜底（本地索引仍可用） | `pip install "climate-clock[zh]"`；<https://pypi.org/project/pypinyin/> |
| GeoNames `CN.zip` | 已下载并生成内置索引（31 MB → 470 KB，含 2,895 条县级行政区） | <https://download.geonames.org/export/dump/CN.zip> |
| GeoNames `cities15000.zip` | 已下载并生成境外城镇点（3.4 MB → 1.0 MB，34,270 个） | <https://download.geonames.org/export/dump/cities15000.zip> |
| Natural Earth 110m 国界 + 10m 港澳 | 已下载并生成国界数据（14 MB → 50 KB，179 个国家/地区） | <https://github.com/nvkelso/natural-earth-vector/tree/master/geojson> |
| Natural Earth 10m 城市点 | 仅用于取 `NAME_ZH` 简体译名（19 MB，产物已内联，不必随包分发） | <https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_10m_populated_places.geojson> |
| Natural Earth 10m/50m 一级行政区 | 仅用于取州/省中文名（41 MB → 已内联进 `world_places.json.gz`） | <https://github.com/nvkelso/natural-earth-vector/tree/master/geojson/ne_10m_admin_1_states_provinces.geojson> |
| Natural Earth 110m 陆地 | 已下载并生成内置地图数据（138 KB → 21 KB，公有领域） | <https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_land.geojson> |
| 中文字体 | Windows 自带微软雅黑，渲染正常 | Linux 装 Noto Sans CJK：<https://github.com/notofonts/noto-cjk/releases> 或 <https://fonts.google.com/noto/specimen/Noto+Sans+SC> |
| 真实气候数据 | 已通过 API 实测（北京 2016–2025） | 见下方“数据源下载地址” |

网络受限时改用国内镜像：`pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple`。一键安装全部可选依赖：`pip install -e ".[web,dev]"`。

### 数据源下载地址

| 数据源 | 说明 | 地址 |
|---|---|---|
| Open-Meteo Archive API | 本项目默认，ERA5 日值，免 key | <https://open-meteo.com/en/docs/historical-weather-api> |
| Open-Meteo Geocoding API | 城市名 → 经纬度 | <https://open-meteo.com/en/docs/geocoding-api> |
| Meteostat | 站点观测，Python 包，CC BY 4.0 | <https://pypi.org/project/meteostat/>、<https://dev.meteostat.net/> |
| NOAA GHCN-Daily | 全球站点逐日观测，本项目实测站来源 | <https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily> |
| NOAA CDO 数据服务 | 按站点 + 日期范围取宽表 CSV（`dataset=daily-summaries`） | <https://www.ncei.noaa.gov/access/services/data/v1> |
| GHCN 站点与要素清单 | 重建站索引用的原始清单 | <https://www.ncei.noaa.gov/pub/data/ghcn/daily/> |
| WorldClim 2.1 | 长期气候栅格（月均温/降水） | <https://www.worldclim.org/data/worldclim21.html> |
| 中国气象数据网 | 国内站点实测，需注册申请 | <https://data.cma.cn/> |
| Copernicus CDS / ERA5 | ERA5 原始再分析数据 | <https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels> |

重建实测站索引（下载约 48 MB 的站点与要素清单，输出 327 KB）：

```bash
python scripts/build_station_index.py
```

用真实 API 响应替换样例：

```bash
curl "https://archive-api.open-meteo.com/v1/archive?latitude=39.9042&longitude=116.4074&start_date=2025-01-01&end_date=2025-12-31&daily=temperature_2m_max,temperature_2m_min,precipitation_sum&timezone=auto" -o sample/beijing_2025_real.json
python -m climate_clock --offline --sample sample/beijing_2025_real.json --city 北京 --out beijing.html
```

## 常见问题

- **CLI 报网络错误**：检查本机代理/防火墙；代码已内置 2 次指数退避重试，可用 `CLIMATE_RETRIES` 调整。
- **中文地名查不到**：先试 `--count 8` 看候选，或去掉“县/区/市”后缀（`三门县` → `三门`）；仍无结果说明不在内置索引里，会自动回退在线 API。要扩充索引，按“重建地名索引”一节重新生成即可。
- **拼音能查、中文查不到**：v2.1.0 之前的已知问题，现已由本地中文索引修复；确认 `climate_clock/data/china_places.json.gz` 存在（`python -c "from climate_clock import local_index; print(local_index.size())"` 应输出 17855）。
- **中文字体显示为方块**：安装 Noto Sans CJK 或在 `chart_mpl.py` 的 `CJK_FILES` 中补充字体路径；SVG 模式使用系统字体栈，通常无需处理。
- **想用站点实测数据**：替换 `api.fetch_daily` 的数据来源，只要返回 `DailySeries` 即可复用聚合、绘图与报告。
- **报告里多了“数据点距离”**：这是 ERA5 网格吸附的真实偏移，不是 bug；`--json` 里的 `provenance` 字段给出原始经纬度与距离。
- **风向玫瑰只有 16 个扇区、没有静风比例**：日主导风向是 24 小时聚合值，无法还原小时频次；需要真频次应改用小时级数据自行统计。
- **地图打开是空白**：说明打包时漏了 `data/world_land_110m.json.gz`；用 `python scripts/build_world_map.py` 重建，或用 `--no-map` 关闭。

## 许可与署名

代码 MIT（见 `LICENSE`）。气候数据来自 Open-Meteo / ECMWF ERA5 / Copernicus Climate Change Service，遵循其非商业使用条款并保留署名；
实测站数据来自 NOAA GHCN-Daily 与 Climate Data Online（美国联邦政府作品，公有领域，无强制署名义务，此处致谢）；
中国地名索引来自 GeoNames（CC BY 4.0）；世界地图陆地轮廓来自 Natural Earth（公有领域）。

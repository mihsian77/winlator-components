# Winlator 组件仓库

WinRunner（官方线）和 moonlator（Bionic 线）用的组件分发。组件包统一 `.tzst`（音色库 `.sf2`）；
`input_controls/` 是例外，见下。

Box64 / Turnip 这类 native 包内嵌的 `/data/data/com.winlator` 路径会在转换时替换成
WinRunner 的 12 字节 applicationId `com.moon.win`（box64 的 ELF 解释器和 Turnip 的
Vulkan ICD JSON 都靠这层路径找 rootfs）。手工上传或历史遗留的 `.tzst` 用
`tools/patch_appid.py` 处理。WinRunner 运行时从本仓的 `<分类>/index.txt` 取文件名，
再从对应 release 下载资产。

## 目录结构

仓库根的 `categories.json` 是分类、同步来源、保留策略和 catalog 默认元数据的单一配置；
同步脚本、moonlator 生成脚本和校验脚本都从这里读。新增或调整分类先改这个文件，
不要分别去改脚本里的列表。

每个 release 分类在仓库里对应四个索引文件：

- `index.txt`：文件名一行一个，按 `(版本段, uploadTime, 文件名)` 升序，与 `catalog.json` 的 `entries` 同序
- `sha256.txt`：`<sha256>  <文件名>`
- `meta.json`：`{文件名: {size, created, sha256}}`
- `catalog.json`：结构化清单（schema 2），字段口径见 `docs/SCHEMA.md`

`input_controls/` 例外：Pack v2.2 标准档 `.icp` 文件 + `index.txt` + `manifest.json`，
不参与四件套，没有 `sha256.txt` / `meta.json` / `catalog.json`，不走 `sync_components.py`。
Pack v2.2 另发独立的 `input-controls-v2` Release（zip / manifest / index / 校验报告），
目录说明、兼容约定和来源见 `input_controls/README.md`。

## 来源

- **Box64 / WOWBox64 / FEX** → 自动同步自有的 `mihsian77/box64`、`mihsian77/FEX` Release（每天，规范命名后进组件仓）
- **Turnip** → 由 `mihsian77/winlator-driver-builder` 自行构建，目前靠手动收录，尚未接入自动同步
- **DXVK/VKD3D 稳定版** → 自动同步 `Arihany/WinlatorWCPHub`（每周）
- **VKD3D / D7VK / Box64 每夜版** → 自动同步 `nicholasx417/WinNative-Components`（每天；Box64 每夜版保留作对照）
- **旧版/特殊版** → 手动收录自官方 `brunodev85/winlator`、`afeimod/winlator-mod`、`Vauzi-17/710`、`ajay9634/PcEmuFiles-Hub`
- **虚拟按键配置** → `input_controls/`，Pack v2.2 标准档（通用 / 场景 / 游戏专用），给在线导入和本地文件导入用

新发布的资产名、tag、分类归属和保留数量按 `docs/RELEASING.md` 执行；历史资产保持原名。

## moonlator 内容目录

`moonlator/contents.json` 给 moonlator（Bionic 线）的组件列表用，只收 DXVK / VKD3D /
D7VK 这类 Windows 侧 DLL 包，它们不依赖 Android applicationId。Box64 / Turnip 的
native 包嵌了 WinRunner 的 `com.moon.win` 路径，不放进这个目录。

目录用 `python3 tools/gen_moonlator_catalog.py` 从本地 release 的 `catalog.json` 生成，
每条带 release 下载地址和 `sha256`；改了组件清单后重新生成：
`python3 tools/gen_moonlator_catalog.py --check` 可检查是否过期。

## 同步

- `.github/workflows/sync-wcphub.yml`：每周同步 WCPHub，跑 `python3 sync_components.py wcphub`
- `.github/workflows/sync-winnative.yml`：每天同步 WinNative nightly，跑 `python3 sync_components.py winnative`
- `.github/workflows/sync-own.yml`：每天同步自有 box64 / FEX Release，跑 `python3 sync_components.py own`

三个同步 workflow 跑完都会执行 `update_index()`，分类清单和同步来源都从 `categories.json`
读取；远端存在的分类 Release 会再和配置核对，遇到未配置的 Release 直接报错。
`input-controls-*` 的独立发布不算组件分类。

## 校验

- `python3 tools/check_repo.py`：离线核对各分类四件套一致性、input_controls 索引、Pack v2 manifest
  和发布摘要 `input_controls/release_digest.json`；加 `--online` 会拉 GitHub Release 检查悬空条目、
  遗漏资产、moonlator 目录，以及 input-controls-v2 的资产名、大小和 sha256
- `python3 sync_components.py index`：只刷新本地索引四件套，不下载也不上传资产
- `python3 -m unittest discover -s tests`：同步脚本、目录校验与按键包回归测试
- `python3 tools/plan_retention.py`：只读输出稳定分类的保留 / 归档建议，不删除资产
- `python3 tools/patch_appid.py --check <file.tzst>`：检查包内是否还残留 `com.winlator`
- `python3 tools/patch_appid.py <file.tzst>`：原地改写成 `com.moon.win` 并校验残留清零
- 本地依赖统一装 `pip install -r requirements.txt`（目前只有 `zstandard`）；
  workflow 里的 action 已锁到具体提交，避免上游标签漂移。
- 三个同步 workflow 在提交前会跑前两条；`.github/workflows/check-repo.yml` 在 push / PR / 手动触发 / 每日定时都会跑，
  定时任务会用 `--online` 核对远端 Release 与本地索引是否一致

## 许可与来源

组件包是上游项目的构建产物，各自遵循上游许可证；`catalog.json` 的 `license` 字段只记录
已知信息，空串表示还没核实。`input_controls/` 的按键包有独立的许可和来源说明，见
`input_controls/LICENSE` 和 `input_controls/CREDITS.md`。

本仓库自己的脚本、工具和文档目前没有统一的许可证声明，使用和再分发前请先看对应文件与
上游来源，不要默认它们和某个组件采用同一许可证。

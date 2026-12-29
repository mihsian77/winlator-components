# 虚拟按键配置（input_controls）

给 WinRunner（官方线）和 moonlator（Bionic 线）在线导入用的按键配置目录。
`index.txt` 保留原有官方配置顺序，后面追加 Pack v1 的通用 / 场景 / 游戏专用配置。
`manifest.json` 是 Pack v1 的结构化清单（版本、分类、标签、来源、许可、文件 sha256、兼容说明）。

## Pack v1 是什么

Pack v1 按两个 App 都支持的类型、绑定和图标重新设计，不是从社区仓库整包搬运：

- **通用（U 前缀）**：Xbox 手柄布局、鼠标触控板、键盘鼠标混合
- **按键场景（S 前缀）**：FPS、RTS、MOBA、ARPG、竞速、格斗街机、平台动作、点击冒险/视觉小说
- **游戏专用（G 前缀）**：GTA 5、GTA 圣安地列斯、上古卷轴 5 天际、辐射 新维加斯、孤岛惊魂 3、黑暗之魂、极品飞车 最高通缉 2005、刺客信条 4 黑旗、生化危机 5、MUGEN

App 内显示名带 `[通用]`、`[场景]`、`[游戏]` 前缀，现有列表按名称即可看出分组。
完整清单以 `manifest.json` 为准。

## 跨端兼容约定

- 只用两端共同控件类型：`BUTTON`、`D_PAD`、`STICK`、`TRACKPAD`。
- 只用两端共同支持的标准绑定名（显式 `KEY_*_L`，不依赖别名）。
- 图标只用 `iconId=0`（文字）和 `1-5`（回车与四个方向箭头）；两端 6-14 号图标语义不同，WinRunner 的图标数组只有 18 项，`iconId >= 18` 会越界。
- `mouseMoveMode` 只写 `true`；纯视角区是 `BUTTON RECT + bindings 全 NONE + mouseMoveMode:true + 低 opacity`。
- 不使用 `RADIAL_MENU`、`MIDI_KEY`、`ARCADE_STICK`、Bannerlator `.icpx` 扩展类型，也不写单端颜色/自定义图标/宏字段。

## 来源与许可

Pack v1 的 21 份布局由 mihsian77 重写，以 MIT 发布（见同目录 `LICENSE`）。
游戏专用配置的键位参考了社区配置里的按键映射，作者与来源记在 `manifest.json` 的 `references` 和每项 `notes` 里；没有复制社区文件、图标或 `.icpx` 结构。

- 参考来源：Bannerlator Discord 分享（Sr.Ed_137、UNHolyBlunts 等）、`winebox64/winlator`（Apache-2.0）、PR #2 引用的 NeuralScale v6 / Bionic Hub 4 / Winlator 11.3、官方自带配置。
- 许可未明确的社区合集（Xnick417x、Bannerlator Discord 等）只做研究和键位参考，没有打进本仓。

## 导入与验证

- 两个 App 的输入控制页面支持本地选文件导入（`ACTION_OPEN_DOCUMENT`）；在线导入则按 `index.txt` 逐行取文件。
- 仓库校验：`python3 tools/check_repo.py` 会核对 `index.txt` 与 `.icp` 集合，并校验 `manifest.json` 的 sha256、字段和跨端白名单；`python3 -m unittest discover -s tests` 跑回归测试。
- 已知限制：未做真机手势/显示验证；场景和游戏专用键位按 PC 默认与社区参考整理，不同版本或模组可能要在 App 里手动改键。
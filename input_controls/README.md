# 虚拟按键配置（input_controls）

给 WinRunner（官方线）和 moonlator（Bionic 线）在线导入用的 Pack v2.2 标准档按键模板目录。
`index.txt` 一行一个文件名，与 `manifest.json` 的 `items` 顺序一致；App 按行取文件下载后导入。

## Pack v2.2 是什么

从全网 Winlator 生态按键配置里拆解、重写、融合成的中文模板库，分三类：

- **通用分类（U 前缀）**：标准手柄、经典掌机、桌面触控板、标准键鼠、全键盘 QWERTY
- **游戏场景（S 前缀）**：FPS（键鼠/手柄）、开放世界动作、RTS、MOBA、ARPG、CRPG/回合战术、赛车、格斗街机、平台跳跃、沙盒生存、模拟经营、MMO、卡牌肉鸽、点击冒险/视觉小说、体育、桌面办公/浏览器
- **游戏专用（G 前缀）**：GTA 5、上古卷轴 5、使命召唤 MW2、魔兽争霸 3、三国群英传 7 等游戏专用模板

默认标签按用途自动分流：键位按钮显示原键位（`E`、`Tab`、`LB`），动作按钮显示 `动作·键位`（`开火·左键`、`换枪·1`），纯触屏按钮显示中文短名。`manifest.json` 记录每套模板的 id、代号、分类、标签、文件与元素数量；完整模板、图标库、能力矩阵和分支配导出在 `input-controls-v2` Release 的 `pulse-input-pack-v2.2.zip` 里。

## 跨端兼容约定（标准档）

- 只用两端共同控件类型：`BUTTON`、`D_PAD`、`STICK`、`TRACKPAD`。
- 只用两端共同支持的标准绑定名（显式 `KEY_*_L`，不依赖别名）。
- 标准档图标只用 `iconId=0`（文字模式），避免两端 6–14 号图标语义不一致和 WinRunner 图标数组越界。
- `mouseMoveMode` 只写 `true`；纯视角区是 `BUTTON RECT + bindings 全 NONE + mouseMoveMode:true + 低 opacity`。
- 不使用 `RADIAL_MENU`、`MIDI_KEY`、`ARCADE_STICK`、Bannerlator `.icpx` 扩展类型，也不写单端颜色、自定义图标和宏字段。

## 来源与许可

Pack v2.2 由 mihsian77 重写融合，以 MIT 发布（见同目录 `LICENSE`，来源与许可见 `CREDITS.md`）。
游戏专用模板参考了公开生态配置的键位思路，没有打包第三方原始配置、图标或 `.icpx` 结构。

## 导入与验证

- App 的输入控制页面支持本地选文件导入；在线导入按 `index.txt` 逐行取文件。
- 仓库校验：`python3 tools/check_repo.py` 核对 `index.txt` 与 `.icp` 集合、`manifest.json` 条目和跨端兼容白名单；`python3 -m unittest discover -s tests` 跑回归测试。
- 已知限制：只做了本地静态导出与兼容性校验，未做真机手势/显示验证；不同游戏版本或模组可能需要在 App 里手动改键。

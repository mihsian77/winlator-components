# 组件发布命名与保留规则

这份规则只管**新发布**的组件资产。仓库里已经存在的历史资产保持原名，不改名、不重新打 tag：
`catalog.json` 的 `id` 由文件名派生，改名会让旧索引和用户本地记录对不上。

分类名、同步来源、保留策略和 catalog 默认元数据统一写在仓库根 `categories.json`；
新增分类或改来源时改这里，然后跑测试和 `tools/check_repo.py`。

## 资产命名

统一格式：

```
<family>-<version>[-<variant>]-<build>.tzst
```

- 全部小写 ASCII，分隔符只用 `-`，扩展名 `.tzst`（音色库 `.sf2` 例外）。
- `<family>` 用固定名称：`box64`、`wowbox64`、`fex`、`turnip`、`dxvk`、`vkd3d`、`d7vk`、`wined3d`；Wine / Proton 直接用 `wine` / `proton`。
- `<version>` 紧跟 family，只写数字和点，不带 `v` 前缀。解析脚本按文件名里**第一段**点分数字取版本，例如 `0.4.5`、`2612`、`26.3.3`。
- `<variant>` 可选，只用固定词：`bionic`、`wow64`、`arm64ec`、`gplasync`、`sarek`、`dyasync`；同一变体不要再用不同拼写。
- `<build>` 可选，自建构建用 `wl1`、`wl2` 递增；公开资产不用 `-dev`（现有脚本会把带 `-dev` 的文件从公开索引过滤掉，只留作本机测试）。
- 解析器兼容旧的 `fex-<variant>-<version>` 顺序，但新产物统一按上面的规范顺序发布。
- 一个版本对应一个 Release，Release 里放齐该版本所有变体；tag 用同一个语义，不另起大小写或 `v` 前缀。

新产物示例：

- `box64-0.4.5-3-wl1.tzst`
- `wowbox64-0.4.5-3-wl1.tzst`
- `fex-2612-arm64ec-wl2.tzst`、`fex-2612-wow64-wl2.tzst`
- `turnip-26.3.3-wl1.tzst`

分类归属：`box64` 放 box64 主程序，`wowbox64` 放 WOWBox64 DLL，`fex` 放 arm64ec / wow64 变体，`turnip` 放 Turnip 驱动；新分类按客户端实际能识别的类型来开，不为了堆文件建空分类。

## 保留数量

- **nightly 分类**：每个分类保留最近 3 个（沿用 `NIGHTLY_KEEP = 3`），按资产上传时间清理，同时间再按版本段和文件名排序，保证清理集合稳定。当前三个每夜分类各只有一种变体；以后同分类出多变体时，要先把清理逻辑改成按变体分组再启用。
- **自建稳定版**：每个分类的每个变体保留最近 3 个版本；更老的先归档到独立的 archive Release 再清理，不直接删唯一副本。
- **同步来的稳定版**：同样按变体计数，每个变体保留最近 3 个版本；历史积压先出清理清单，人工确认后再删，不在同步 workflow 里顺手批量删。
- Wine / Proton 体积大，每个架构各保留最近 3 个版本。
- `input_controls/` 是独立发布的配置包，不套用这套资产保留规则。
- 清理前先跑 `python3 tools/plan_retention.py` 查看只读建议；该工具只按本地 catalog 输出保留/归档清单，不会删除资产。

## 目标端约定

- WinRunner（官方线）使用去掉 `profile.json`、包内 `com.winlator` 已替换为 `com.moon.win` 的扁平 `.tzst`；当前同步脚本的转换结果属于这一类。
- moonlator（Bionic 线）使用带 `profile.json` 的 `.wcp`，或可被 `ContentsManager` 识别为 flat 标准的 `.tzst`（`usr/local/bin/box64` 等标准路径，或包内带 `manifest.json` / `profile.json` 说明 target）。只含根目录 `wowbox64.dll` / `lib*ex.dll` 的压缩包需要补 manifest 或 profile 后才能进入 moonlator 内容目录。

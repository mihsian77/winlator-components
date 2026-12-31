# catalog.json（schema v2）字段口径

每分类目录多一个 `catalog.json`，与 index.txt / sha256.txt / meta.json 并存。
旧三件套格式与内容一律不动，旧安装器不受影响。
`input_controls/` 是例外目录：没有 `catalog.json`，使用独立 manifest，详见文末。

## 顶层

```json
{"schema": 2, "category": "dxvk", "entries": [ ... ]}
```

- `schema`：格式版本，固定 2。消费方不认识的版本值必须整文件弃用、回退旧三件套。
- `category`：分类名，应与所在目录名一致，供消费方自检。
- `entries`：条目数组，按 `(version, uploadTime, 文件名)` 升序，与 `index.txt` 的行顺序完全一致。

## 条目字段

| 字段 | 类型 | 含义 | 缺失时 |
|---|---|---|---|
| id | string | 稳定标识，文件名去扩展名转小写 | 不允许缺失 |
| file | string | 资产文件名（下载用） | 不允许缺失 |
| name | string | 展示名，默认取文件名主干 | 空则用 file |
| description | string | 一句话说明 | 空串 |
| author | string | 上游作者/仓库 | 空串 |
| license | string | 上游许可证标识 | 空串（**不猜**，见下） |
| gpuTargets | string[] | 适用 GPU，`all` / `adreno` / `mali` 等 | `["all"]` |
| version | int[] | 版本段数组，从文件名解析，**排序主键**；解析不到为 `[]`（排最前） | `[]` |
| uploadTime | int | 资产上传时间 epoch 秒；同版本时的次要排序键（index 与 catalog 共用），**不能当版本依据** | 0 |
| versionName | string | 给人看的版本串，从文件名抠 | 空串 |
| size | int | 字节 | 0 |
| created | string | 资产创建时间 ISO8601（与 meta.json 同源） | 空串 |
| sha256 | string | 小写 hex，取 GitHub asset digest | 空串 |
| md5 | string | **大写** hex，只来自 catalog_overrides.json | 空串 |

## 三条硬规则

1. **id 稳定**：id 由文件名派生，文件不改名 id 就不变。改名等于换组件，
   消费方按 id 记住的偏好/兼容标记会失联，所以公开资产禁止改名复用。
2. **version 是版本段数组，不是时间戳**：从文件名抠第一段连续点分数字，按段比较。
   **绝对不能用 created_at / uploadTime 排序**——远端资产重新上传后，created_at
   可能集中在同一批时间且先后乱序（同名分类里 `24.2.0` 的时间戳可能晚于 `26.2.1`），
   按时间排不可靠。数组比较同时避免字符串比较的问题：`26.1.0.15` 按字符串会排在
   `26.1.0.4` 前面，按段比才对。
   不可解析的文件名（如 `VKD3D-RE-FIX`）排最前，不猜版本。
3. **md5 只认人工/工具回填的大写值**：GitHub asset digest 只提供 sha256，
   为拿 md5 去下载全部资产不划算。md5 是对齐 winlator-contents wrappers.json
   生态（其 file_checksum 为大写 MD5）的兼容字段；本仓下载校验的权威值是 sha256。
   回填用 `tools/backfill_md5.py`（可选，一次性），写入 catalog_overrides.json。

## 覆盖表 catalog_overrides.json（仓库根，人工维护，可无）

```json
{
  "dxvk": {
    "dxvk-2.7.1.tzst": {
      "name": "DXVK 2.7.1",
      "description": "稳定版",
      "md5": "0a1b2c...",
      "gpuTargets": ["all"]
    }
  }
}
```

按 `分类 -> 文件名` 定位，只写要覆盖的字段。脚本读不到该文件时静默用默认值，
不影响出包。默认值（author/license/description/gpuTargets）见仓库根 `categories.json`
各分类的 `catalog` 字段，license 为空串的条目表示未核实，禁止自行补猜。

## 生成端约束

- `update_index()` 每轮都重写 catalog.json，输出必须确定：同输入同输出，
  不写生成时间戳，否则幂等性破坏、每轮产生空提交。
- 上传顺序仍从旧到新（reversed(releases)），`-dev` 自编包继续被过滤，catalog 不含它们。
- `index.txt` 与 `catalog.json` 必须逐条同序，排序三元组都是 `(version, uploadTime, file)`：
  只按 `(version, file)` 排序时，catalog 与 index 在 nightly 同版本多包情况下可能选出
  不同的“最后一个”，两边“最新”口径必须保持一致。

## 例外目录 input_controls

`input_controls/` 不适用本文件：

- `.icp` 虚拟按键配置文件（Pack v2.2 标准档）+ `index.txt`（一行一个文件名）+ Pack v2 的 `manifest.json`
- 没有 `sha256.txt` / `meta.json` / `catalog.json`，不进上面四件套
- Pack v2.2 有独立的 `input-controls-v2` Release（zip / manifest / index / 校验报告），不在 `update_index()` 的处理范围里
- `sync_components.py` 不会改写这个目录，改动请手动提交
- `manifest.json` 的 `schemaVersion` 为 2，顶层包含 `pack` / `name` / `version` / `license` / `categories` / `items`；
  每项包含 `id`、`code`、`name`、`category`、`exportFile`、`elements` 等字段。
- 离线校验由 `tools/check_input_controls.py` 执行，并从 `tools/check_repo.py` 调用
- `release_digest.json` 记录 input-controls-v2 发布资产的文件名、大小和 sha256；离线校验格式，
  `check_repo.py --online` 核对远端资产集合与摘要。它只用于发现发布资产被替换或漂移，
  不参与本地 `.icp` 文件内容校验

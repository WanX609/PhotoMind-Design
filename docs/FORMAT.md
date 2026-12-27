# 设计模板与改稿协议

模板定义画板、组件和对象。补丁按稳定 ID 改字段。保存后的 `.photomind` 工程包含模板、素材和可见图层。交接时把这份工程交给下一位编辑者，保留每次命令返回的 `revision`。

## 跑一遍双画板示例

在已安装插件的 PowerShell 中，从仓库根目录运行。使用 [ATLAS 模板](../examples/atlas.json)和[配套补丁](../examples/atlas.patch.json)，需安装 `arialbd.ttf` 和 `msyhbd.ttc`。工程与导出文件都使用新路径。

```powershell
pm-design fonts
pm-design new atlas.photomind examples/atlas.json --strict
$base = (pm-design info atlas.photomind | ConvertFrom-Json).revision
pm-design info atlas.photomind --only coverTitle
pm-design measure atlas.photomind coverTitle
pm-design patch atlas.photomind examples/atlas.patch.json --base $base --dry-run --proof draft.png
pm-design patch atlas.photomind examples/atlas.patch.json --base $base --strict
pm-design diff atlas.photomind $base
pm-design check atlas.photomind --deep
pm-design preview atlas.photomind detail.png --only sample --size 480
pm-design export atlas.photomind cover.svg --board cover
pm-design export atlas.photomind share.png --board share
pm-design export atlas.photomind report.pdf
pm-design export atlas.photomind layers.psd
```

`info` 只读修订和对象清单，指定 `--only` 可看解析后的全部字段。`--dry-run` 在独立草稿中演算，返回受影响对象，`--proof` 另写长边最多 800 像素的拼版 PNG。正式改稿仍需提供原修订。遇到版本冲突，先用 `diff` 核对他人的修改，再决定保留哪些字段。不要自动换成最新版本重试。

## 最小模板

以下内容可存为 UTF-8 的 `card.json`，运行 `pm-design new card.photomind card.json --strict`。三个对象按数组顺序从底向上叠放。

```json
{
  "ppi": 144,
  "boards": [
    {"id":"card","width":900,"height":500,"grid":{"columns":6,"margin":60,"gutter":24}}
  ],
  "components": {
    "caption":{"type":"text","size":32,"fill":"#126D67","wrap":false}
  },
  "nodes": [
    {"id":"paper","type":"rect","box":[0,0,900,500],"fill":"#FFF6DE","allow":"*","locked":true},
    {"id":"title","type":"text","text":"ATLAS","size":96,"box":[0,90,780,130],
     "fill":"#072E37","role":"主标题","pin":{"column":1,"span":6}},
    {"id":"date","component":"caption","text":"2026.05.01","box":[0,0,340,60],
     "pin":{"to":"title","x":"left","y":"after","dy":24}}
  ]
}
```

对象 ID 在整份工程内唯一，画板 ID 也不能重复。对象、组件、画板和素材别名以英文字母开头，后续可用英文字母、数字、下划线或连字符，总长最多 64。素材别名不能占用 64 位小写十六进制摘要。未知字段会被拒绝。

### 位置与组件

| 字段 | 用法 |
| --- | --- |
| `boards` | 每块画板指定 `id`、`width`、`height`，可带 `grid`。画板按顺序水平拼版，内部使用各自的局部坐标。`ppi` 为整个模板的像素密度，默认 72。 |
| `nodes[].board` | 省略时使用第一块画板。`box` 为整数像素 `[x,y,宽,高]`，原点在画板左上，向右、向下为正。解算后必须完全落在画板内。 |
| `components` | 键为组件名，值提供 `type` 及公共字段，不含 `id`、`board` 或 `component`。实例写 `component` 并省略 `type`，实例字段覆盖同名公共字段。 |
| `pin.to` | 缺省锚定当前画板，也可指向同画板的对象 ID。允许前向引用，禁止循环、过深依赖和跨画板引用。 |
| `pin.x`、`pin.y` | 水平用 `left/center/right`，垂直用 `top/center/bottom`。两轴还可用 `before/after` 紧贴目标前后边缘。`dx/dy` 为对应轴的整数偏移，范围 ±8192。未指定的轴保留 `box` 的值。 |
| `pin.column`、`pin.span` | 从第 1 栏起算，默认跨 1 栏，自动计算横坐标和宽度。不能同时用 `to`、`x` 或 `dx`。画板的 `grid.columns` 为 1–128，`margin` 是左右边距，`gutter` 是栏间距。 |
| `role`、`locked`、`allow` | 用简短角色描述辅助定位。`locked: true` 保护已有对象，联动修改也受限。`allow` 为允许相交的对象 ID 数组，`"*"` 适合满版背景。 |

### 各类对象

除图片外都能设置 `fill` 和 `stroke`，使用 `#RRGGBB` 或 `none`。默认黑色填充，无描边。设描边后 `stroke_width` 默认 1，最大为框的短边。绘制结果裁切到对象框。

- **文字**　`type: "text"` 必填 `text` 与整数像素 `size`。`align` 支持 `left/center/right`，`tracking` 是字距增量，`line_height` 是基线距离，默认字号的 1.2 倍。默认 `wrap: true`，按合法断点换行，过长单词可按字素紧急分行。固定标题可关闭自动换行。显式换行仍生效。文字不会自动扩大对象框。
- **字体**　`font` 只接受本机已安装的文件名，省略时自动选择。`fallback` 是有序回退文件名数组，显式空数组关闭回退。`font_hash` 可固定主字体文件的 SHA-256。`weight` 为 1–1000 的整数，仅作用于可变字体的 `wght` 轴。固定字重请直接选对应文件。`measure` 返回每行文字、基线、前进宽度、字体、实际字重和缺字簇。`ink` 为对象框内裁切前的 `[左,上,右,下]`，不计描边，空行返回 `null`。
- **几何图形**　`rect` 可设圆角 `radius`，`ellipse` 以内接椭圆填充对象框。`path.commands` 使用对象框内的绝对像素坐标，首条必须为 `M`。例如 `[["M",0,12],["L",20,4],["Q",32,0,40,16],["C",50,22,52,25,60,30],["Z"]]`。`Q` 有一个控制点，`C` 有两个。
- **图片**　`type: "image"` 以 `asset` 引用素材。把 `"asset":"hero"` 和命令参数 `--image hero=photo.jpg` 一起提供，路径只由调用者传入。素材规范化为嵌入式 PNG，工程内按摘要复用。`fit` 可用 `cover` 等比铺满裁切、`contain` 等比完整放入或 `stretch` 拉伸。`focus` 默认为 `[0.5,0.5]`，每轴 0–1 决定剩余空间或裁切在两侧的分配。

## 补丁

下面的 `change.json` 可用于上面的卡片。`components` 修改现有组件的公共字段，`changes` 对单一实例覆盖颜色，`add` 把新对象添加到最上方。每次成功提交可整体撤销。

```json
{
  "label": "更新日期和品牌色",
  "components": {"caption":{"size":36}},
  "changes": {"date":{"text":"2027.05.01","fill":"#B7351C"}},
  "add": [{"id":"dot","type":"ellipse","box":[760,330,64,64],"fill":"#FF754A"}]
}
```

```powershell
$base = (pm-design info card.photomind | ConvertFrom-Json).revision
pm-design patch card.photomind change.json --base $base --strict
$head = (pm-design info card.photomind | ConvertFrom-Json).revision
pm-design undo card.photomind --base $head
$parent = (pm-design info card.photomind | ConvertFrom-Json).revision
pm-design redo card.photomind --base $parent
```

字段按整项替换，改 `pin` 或 `box` 时给出完整新值。后续补丁 `{"changes":{"date":{"fill":null}},"remove":["dot"]}` 会清除实例颜色覆盖并删除圆点。删除后必须仍有对象，不能留下悬空锚点。同一补丁不能既修改又删除同一 ID。不能用字段补丁更改 `id`、`type`、`board` 或 `component`。若多个对象共用一张图，只给目标对象指定新别名并传入对应的 `--image`。

## 预检与限制

- `new` 和 `patch` 都支持 `--strict`，发现 `overflow`、`missing-glyph`、`line-overlap` 或 `overlap` 时中止提交。重叠检查比较同画板对象框，边缘相接允许，透明区域也计入。`check --deep` 还检查图层、素材和重绘一致性。若出现 `native-edit`、`native-stack`、`source-drift` 或 `render-unavailable`，先保留原稿并核对手工图层和字体。矢量导出会拒绝可能漏掉的编辑。
- 命令输出 JSON。成功退出码为 0，`check` 有发现时为 1，参数或执行错误为 2。`pm-design edit card.photomind` 打开可选的人工表单。`preview` 默认第一块画板，长边默认 640，范围 1–8192。多画板 PNG 和 SVG 需指定 `--board`，PDF 默认包含全部画板，PSD 始终交付整张拼版的像素图层。SVG 和 PDF 中的文字转为轮廓。
- 每份模板或补丁输入最多 2 MiB。保存时含图层索引的设计元数据也限 2 MiB。1–32 块画板，单边 1–8192 像素，拼版宽度不超过 8192，拼版面积不超过 1600 万像素。最多 128 个组件、1–512 个对象，对象框面积合计不超过 6400 万像素。
- 每个文字对象最多 4096 字符，字号 1–2048，行距 1–8192，字距增量 ±2048，回退字体最多 8 个。每条路径最多 4096 条命令。单张静态 PNG、JPEG 或 WebP 的输入和规范化结果各不超过 16 MiB，单边最多 16384 像素，总面积最多 3200 万像素。
- 工程内所有插件共享宿主附件预算。每个修订最多 256 项、合计 64 MiB，全历史按内容去重后最多 256 MiB。使用支持附件的宿主保存可编辑原稿，旧版重新保存可能丢失插件数据。

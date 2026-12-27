# HTML 与原生笔迹

HTML 负责一层内部的排版。PhotoMind 负责各层之间的合成。每层是完整 HTML 文档，浏览器按透明背景渲染一次，结果和源码一起保存进工程。需要在两段文字之间插画时，把两段文字拆为两层。同一文档里的 `z-index` 只在文档内部生效。

## 直接给现有画稿加字

下面以 PowerShell 和已有的 `drawing.photomind` 为例。先看原生图层列表，选择一个图层作锚点。图层 ID 在重命名后仍然可用。

```powershell
$s = pm-design html info drawing.photomind --stack | ConvertFrom-Json
$s.stack | Format-Table id,name
$anchor = $s.stack[-1].id
pm-design html put drawing.photomind title examples/ink/type.html --base $s.revision --above $anchor
```

Windows 管道中的 JSON 用 `\u` 转义非 ASCII 字符，避免终端和 Python 编码不同造成乱码。用 `ConvertFrom-Json` 或 `json.loads` 还原图层名。要编辑完整 HTML，用 `source --output` 直接写入 UTF-8 文件。

- 新建用 `--new 1200 1600` 代替 `--base`，保留一层原生空画层。已有工程必须使用精确修订号。每次保存后重新读取修订，不自动合并过期修改。
- 插入时用 `--above` 或 `--below` 指定原生图层名或 ID，沿用锚点所在的组，遵循宿主剪贴规则。未指定时插入根组顶部。重复使用 HTML ID 会原位换稿。ID 以英文字母开头，后面可用英文字母、数字、下划线和短横线，总长最多 64。图层面板允许另起中文名称。
- `--box X Y WIDTH HEIGHT` 指定画布内矩形，缺省为整张画布，更新时默认沿用原矩形。浏览器视口大小等于矩形的宽高，1 CSS px 对应一个画布像素。单边最多 8192 px，总计不超过 1600 万像素。HTML 源码最多 16 MiB，使用 UTF-8。
- `pm-design html info drawing.photomind --only title` 只读取索引和上次检查结果。加 `--stack` 才打开画稿查看当前原生层序。用 `pm-design html source drawing.photomind title --output title.html` 读源码并拿到同一版本号。输出路径必须是新文件。
- 对改过的 HTML 先 `put ... --dry-run --proof trial.png` 生成最长边 800 px 的合成预览。去掉这两个参数即可提交。内容、矩形和执行选项相同会跳过渲染。字体或浏览器改变后可用 `--refresh` 重绘。
- `pm-design html remove drawing.photomind title --base $rev` 移除关联及原生层。加 `--detach` 只解除关联，保留画面和补笔。要保留源码单独副本，请先用 `source` 导出。用宿主撤销或重做，图层和源码一起回退或恢复。

## 置入照片并导出全尺寸 PNG

从仓库根目录运行，准备一张自己的 `cover.jpg`。把照片单独放在原生底层，后续改字无需重新加载或编码照片。下面按拍摄方向校正，居中裁满 1200 × 1600 画布，再叠一层透明文字。

```python
from PIL import Image, ImageOps
from impasto import Canvas
from photomind_design import html_layers as html

c = Canvas(1200, 1600)
photo = c.active
c.configure(photo, name="封面照片")
with Image.open("cover.jpg") as image:
    rgb = ImageOps.exif_transpose(image).convert("RGB")
    c.write(ImageOps.fit(rgb, c.size, method=Image.Resampling.LANCZOS), (0, 0))
title = """<!doctype html><meta charset="utf-8">
<style>body{margin:0} h1{margin:0;padding:60px;background:#0009;
color:white;font:700 96px/1.2 sans-serif}</style>
<h1 id="headline">地球升起</h1>"""
html.put(c, "type", title, base=c.version, above=photo, strict=True)
c.save("cover.photomind")
c.export("cover.png")
```

`export` 输出全尺寸合成图，会覆盖同名 PNG。工程保留置入后的像素，另存相机原片方便重新裁切。已有工程也可直接导出，无需浏览器或 Design 插件。

印刷前用像素数除以成品英寸数核对有效 PPI。例如 1200 px 宽印成 100 mm，分辨率为 304.8 PPI。工程的 `c.resize(ppi=305)` 接受整数，只改密度不会增加细节。需要精确的 PNG 元数据时，可在预览成品大小并核对像素后用 `c.image().save("print.png", dpi=(304.8, 304.8))`，另与印厂确认色彩和出血。

```powershell
python -c "from impasto import Canvas; Canvas.open('cover.photomind').export('cover-final.png')"
```

## 在一张图中交替绘画

```python
from pathlib import Path
from impasto import Canvas
from photomind_design import html_layers as html

c = Canvas(1200, 1600)
ink = c.active
paper = Path("examples/ink/paper.html").read_text(encoding="utf-8")
text = Path("examples/ink/type.html").read_text(encoding="utf-8")
html.put(c, "paper", paper, base=c.version, below=ink)
c.stroke([(120, 440), (680, 1230)], "#1a1916", 70, brush="dry")
title = html.put(c, "type", text, base=c.version, above=ink)
c.layer("点睛", above=title["layer"])
c.stroke([(640, 1220), (850, 990)], "#1a1916", 12, brush="dry")
c.save("study.photomind")
```

插入 HTML 会恢复原来的绘画目标。用 `c.move_layer(layer_id, index=0)` 移到根组底部，或在宿主内调整层序、蒙版、透明度和混合模式。更新时保留这些设置。直接在 HTML 层补笔、变换原生像素或锁定图层后，重绘会拒绝覆盖。可先撤销操作，或用 `--detach` 保留原生内容并用另一个 ID 新建 HTML 层。

## 桌面补笔与跨进程接稿

> Windows 0.21.2 便携版 [bd1595a](https://github.com/WanX609/PhotoMind/commit/bd1595a4e8e8a745f7f7333d5e80b41b118e47fd) 修改后保存会丢失源码附件，即使画面正常。请只查看或操作独立副本。桌面端和 SDK 都需要[版本附件支持](https://github.com/WanX609/PhotoMind/commit/f1ebfa951b46fb572f22e9480f8b9775b08237d4)，单看版本号或检查 Python 环境无法确认桌面构建。

1. 交出前保存工程，暂停写入。用 `pm-design html info study.photomind --stack` 对照 `layers` 中的 HTML ID、`layer` 和 `stack` 中的原生 ID。首次交接先用副本走完流程。
2. 桌面端在合适位置**新建原生图层**补笔，保存后交回。新版图层面板的 HTML 标记只说明来源，直接在该层落笔仍会阻止重绘。
3. 接手方重新运行 `info --stack`，核对绑定，再用新进程读取交回的源码和同一修订号。以下接续上面的 `study.photomind`。

```python
from impasto import Canvas
from photomind_design import html_layers as html

path = "study.photomind"
rev, source = html.read_source(path, "type")
c = Canvas.open(path)
html.put(c, "type", source.replace("05.16", "05.23"), base=rev, strict=True)
c.save()
c.export("study-final.png")
```

若预期的 ID 消失或源码读取失败，先保留交回件并找回完好备份。**不要直接用相同 ID 重建**，缺少绑定时可能新增一层，旧字仍在。遇到 `ConflictError` 先检查是否有新修订、补笔或锁定。若其他人已保存，重新读取工程与源码，核对差异再改，别只换修订号提交旧文稿。

## 素材、脚本和运行环境

从 0.2.1 起，静态层使用 Chromium 的 CPU 栅格化，减少连续重绘时细描边的像素波动。升级本身不改旧工程。第一次重新渲染旧稿可能产生字缘差异，先预览再提交。脚本和 WebGL 仍走浏览器默认路径。

默认使用离线 Chromium，禁用网页脚本。CSS 和 SVG 可直接内联。图片与自带字体使用 `data:`，或把照片作为普通原生图层插入。不会代为读取 HTML 旁边的文件或下载远程素材。依赖本机字体的 HTML 重绘效果受字体和浏览器版本影响。可通过 `PHOTOMIND_BROWSER` 指定浏览器可执行文件。

仅为已审阅的可信代码添加 `--scripts`。异步绘制先设 `window.ready = false`，完成后改为 `true`。CSS 和 SVG 动画取起始帧，脚本动画请自行固定时间和随机种子。[Paper Shaders 的 CLI 和 Python 示例](PAPER.md)需要额外启用 `--paper` 并支持 WebGL2。

在普通用户终端进入已安装插件的环境，先用不含脚本的页面试跑。下面只渲染和预检，不写工程。

```powershell
pm-design html put check.photomind paper examples/ink/paper.html --new 600 800 --dry-run
```

超时消息会标出等待阶段。普通页面默认上限 15 秒，启用 Paper 时为 60 秒。用 `--timeout-ms 90000` 或 Python 的 `timeout_ms=90000` 可调整总上限，范围为 1000–120000 毫秒。

- 若卡在启动浏览器或创建页面，核对浏览器安装和 `PHOTOMIND_BROWSER` 路径。受限环境可能禁止启动子进程或写入临时目录，请在允许这些操作的普通用户环境中重试，保留浏览器沙箱。
- Windows 提示 `low integrity Python` 时，检查报错中的解释器路径。即使终端是普通权限，工作区里的虚拟环境也可能以低完整性运行。请在允许的普通用户目录中使用独立虚拟环境，确认 `python` 和 `pm-design` 来自同一个环境。只改超时时间、切换 Chrome 和 Edge 或修改临时目录都不能改变解释器的完整性级别。不要关闭浏览器沙箱。
- 若卡在页面就绪、预检或截图，先检查内联脚本是否完成、`window.ready` 是否一直为 `false`，Paper 还需确认 WebGL2 可用。一次超时不足以判断原因。

## 预检和交付

为标题、日期等设置 DOM `id`。先用 `--dry-run --proof trial.png` 查看合成图和 JSON 的 `issues`，每次选新文件名。正式写入时加 `--strict`，有问题就拒绝提交。Python 可在草稿中试排，直接读取异常明细。

```python
from impasto import Canvas
from photomind_design import html_layers as html
from photomind_design.common import PreflightError

trial = Canvas.open("study.photomind").draft()
rev, source = html.read_source(trial, "type")
try:
    html.put(trial, "type", source.replace("飞白", "水墨中的飞白与留白"), base=rev, strict=True)
except PreflightError as exc:
    for issue in exc.issues:
        print(issue)
```

这个例子会把标题加长。若看到 `id=title-zh`、`direction=right`，就检查中文标题的右边缘。

| 报告 | 排查方法 |
|---|---|
| `overflow` / `viewport-overflow` | 定位 `id`，查看越出容器或视口的方向 `direction` 与距离 `px`。检查内边距、行高和 `white-space`，长标题可主动断行。 |
| `overlap` | 对照 `id` 和 `other`。两者相同时，检查同一元素内的负字距、行距、换行和生成文字。`width_px`、`height_px` 是相交外框的宽高。 |
| `missing-asset` | 检查外部路径和损坏的内嵌图片，包括 CSS 背景、遮罩、边框图、生成内容和 SVG 中的图片。隐藏的图片变体应在切换为显示状态后再检查。 |

距离和宽高是像素数字字符串，同一对象可能有多个越界方向。检查旧稿时给 `html put` 加 `--refresh --dry-run`，避免沿用上次结果。容器裁切通常从边框内侧算起。矩形裁切也会检查常见的 `clip-path:inset()` 像素或百分比值，以及定位元素的 `clip:rect()`。`white-space:nowrap` 的文字即使允许溢出也会检查横向越界。

预检按浏览器实际换行检查文字，包括 `::before` 和 `::after` 生成的文字。生成文字用所属元素的 ID，容器裁切用容器的 ID。对于能测量的水平文字，预检会在相交区域比对笔画。普通水平标题使用负字距时，还会检查同一行里的字形碰撞。

字标里刻意连接的笔画也会触发 `overlap`。确认是设计需要时，先用 `--dry-run --proof` 检查合成图和其余提示，再省略 `--strict` 写入。`--strict` 会拒绝所有带提示的稿件。

竖排、从右向左的排版、字形测量与浏览器布局不一致或相交区域过多时，可能只按外框估算。每层按字形检查负字距的预算为 4096 个 UTF-16 码元，超出后按整段文字检查。小于或等于 1 px 的越界或相交、复杂变换、阴影和非矩形裁剪需要看图确认。

预检最多报告 512 项，只检查当前 HTML 层，无法判断跨层遮挡、Canvas 或 SVG 内的文字冲突、字体替换和美观度。交付前按实际投放宽度再看合成图。比如 1440 px 宽的海报缩到 390 px，18 px 的时段文字只有约 4.9 px，需要单独适配。

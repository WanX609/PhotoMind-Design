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

- 新建用 `--new 1200 1600` 代替 `--base`，保留一层原生空画层。已有工程必须使用精确修订号。每次保存后重新读取修订，不自动合并过期修改。
- 插入时用 `--above` 或 `--below` 指定原生图层名或 ID，沿用锚点所在的组，遵循宿主剪贴规则。未指定时插入根组顶部。重复使用 HTML ID 会原位换稿。ID 以英文字母开头，后面可用英文字母、数字、下划线和短横线，总长最多 64。图层面板允许另起中文名称。
- `--box X Y WIDTH HEIGHT` 指定画布内矩形，缺省为整张画布，更新时默认沿用原矩形。浏览器视口大小等于矩形的宽高，1 CSS px 对应一个画布像素。单边最多 8192 px，总计不超过 1600 万像素。HTML 源码最多 16 MiB，使用 UTF-8。
- `pm-design html info drawing.photomind --only title` 只读取索引和上次检查结果。加 `--stack` 才打开画稿查看当前原生层序。用 `pm-design html source drawing.photomind title --output title.html` 读源码并拿到同一版本号。输出路径必须是新文件。
- 对改过的 HTML 先 `put ... --dry-run --proof trial.png` 生成最长边 800 px 的合成预览。去掉这两个参数即可提交。内容、矩形和执行选项相同会跳过渲染。字体或浏览器改变后可用 `--refresh` 重绘。
- `pm-design html remove drawing.photomind title --base $rev` 移除关联及原生层。加 `--detach` 只解除关联，保留画面和补笔。要保留源码单独副本，请先用 `source` 导出。用宿主撤销或重做，图层和源码一起回退或恢复。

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

```python
rev, source = html.read_source("study.photomind", "type")
c = Canvas.open("study.photomind")
html.put(c, "type", source.replace("05.16", "05.23"), base=rev, strict=True)
c.save()
```

每次提交把原生像素、源码和 `studio.design.html` 索引写入同一修订。工程由宿主独立显示，浏览器仅在明确调用渲染时启动。只在支持版本附件的 SDK 上保存，旧宿主重存可能丢失源码。

## 素材、脚本和检查

从 0.2.1 起，静态层使用 Chromium 的 CPU 栅格化，减少连续重绘时细描边的像素波动。升级本身不改旧工程。第一次重新渲染旧稿可能产生字缘差异，先预览再提交。脚本和 WebGL 仍走浏览器默认路径。

默认使用离线 Chromium，禁用网页脚本。CSS 和 SVG 可直接内联。图片与自带字体使用 `data:`，或把照片作为普通原生图层插入。不会代为读取 HTML 旁边的文件或下载远程素材。依赖本机字体的 HTML 重绘效果受字体和浏览器版本影响。可通过 `PHOTOMIND_BROWSER` 指定浏览器可执行文件。

```powershell
pm-design html put dots.photomind texture examples/dots.html --new 720 480 --scripts --paper --strict
```

仅为已审阅的可信代码添加 `--scripts`。`--paper` 同时需要 `--scripts`，按需注入离线的 [Paper Shaders](../photomind_design/vendor/paper/README.md) 到 `window.Paper`，着色器需要 WebGL2。更新已启用脚本或 Paper 的图层时必须再次明确传入相关开关。要关闭它们需显式使用 `--no-scripts --no-paper`。异步绘制先设 `window.ready = false`，完成后改为 `true`。默认总超时 15 秒，`--timeout-ms` 可设 1000–120000。CSS 和 SVG 动画取起始帧，脚本动画请自行固定时间和随机种子。

`--strict` 遇到预检问题时不提交。报告包含文字裁切或溢出、视口越界、部分缺失资源和可见文字行之间的重叠，建议给重要文字设置 DOM ID 便于定位。检查依据当前层的 DOM 几何信息，最多报告 512 项。不会判断跨层遮挡、Canvas 或 SVG 内的文字冲突、字体替换或美观度。带旋转和刻意叠字的作品需要复核合成预览。

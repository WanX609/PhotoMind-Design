# Paper Shaders 离线图层

给海报铺一层暮色渐变，再把半透明波纹限制在底部。两层都能单独换色、调整位置或隐藏。工程保存的是 HTML 和渲染好的像素，打开工程时不会播放动画。

使用[安装说明](../README.md#安装)中的 HTML 环境和支持 WebGL2 的浏览器。从仓库根目录运行，示例使用[随包附带的库](../photomind_design/vendor/paper/README.md)，无需 npm、CDN 或素材下载。仅对审阅过的 HTML 启用脚本。

## 用命令行叠两层

以下 PowerShell 命令新建 `dusk.photomind` 并导出 960 × 640 PNG。请使用新工程名，重复运行时不要覆盖原稿。

```powershell
pm-design html put dusk.photomind sky examples/dusk.html --new 960 640 --scripts --paper --strict
if ($LASTEXITCODE) { throw "请先确认新工程已创建" }
$base = (pm-design html info dusk.photomind | ConvertFrom-Json).revision
pm-design html put dusk.photomind trim examples/waves.html --base $base --box 0 416 960 224 --scripts --paper --strict
if ($LASTEXITCODE) { throw "请先检查波纹图层" }
python -c "from impasto import Canvas; Canvas.open('dusk.photomind').export('dusk.png')"
```

| 图层 | 可直接调整的参数 |
|---|---|
| [暮色海报底图](../examples/dusk.html) · `staticMeshGradientFragmentShader` | `colors` 是 RGBA 数组，每个通道取 0 到 1。改 `u_positions` 会移动色块，调大 `u_mixing` 让颜色融合得更柔和。`u_grainOverlay` 控制表面颗粒。 |
| [透明波纹饰边](../examples/waves.html) · `wavesFragmentShader` | `u_colorBack` 末位为 0，缝隙透出底图。改 `u_colorFront` 换线色，调大 `u_spacing` 拉开行距，`u_amplitude` 控制起伏，`u_rotation` 用角度。 |
| [朱红网点](../examples/dots.html) · `dotGridFragmentShader` | 在第二条 `put` 命令中用它替换 `waves.html`。`u_dotSize` 控制点大小，`u_gapX` 和 `u_gapY` 控制横纵间距。 |

## 用 Python 改参数

下面读取保存的波纹层，增大行距并原位更新，沿用原来的矩形和层序。着色器的参数写在 HTML 内的 `Paper.ShaderMount` 第三个参数里。Python 的 `scripts=True, paper=True` 允许执行内联代码并注入 `window.Paper`。

```python
from impasto import Canvas
from photomind_design import html_layers as html

path = "dusk.photomind"
rev, source = html.read_source(path, "trim")
edited = source.replace("u_spacing: .26", "u_spacing: .48")
if edited == source:
    raise ValueError("请核对当前波纹层的 u_spacing")
c = Canvas.open(path)
html.put(c, "trim", edited, base=rev, scripts=True, paper=True, strict=True)
c.save()
c.export("dusk-wide.png")
```

更新时需要再次指定 `--scripts --paper`，换成纯静态内容时显式传 `--no-scripts --no-paper` 或 `scripts=False, paper=False`。这些示例采用静态图案。更换浏览器或显卡后如需重绘，用 `--refresh --dry-run --proof trial.png` 检查效果，跨设备像素可能有差异。遇到超时请先[检查运行环境](HTML.md#素材脚本和运行环境)。

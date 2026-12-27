# PhotoMind Design

**按对象改海报。** Agent 可以试换标题、日期和主图，检查溢出和重叠，再把确认的变化保存为一次可撤销的编辑。人可以用本地表单接手同一份工程。

[下载插件和可编辑示例](https://github.com/WanX609/PhotoMind-Design/releases/latest) · [模板与命令](docs/FORMAT.md) · [架构研究](docs/RESEARCH.md) · [验收证据](docs/ACCEPTANCE.md)

<img src="examples/earthrise.png" alt="地球升起双语展览海报，右下角为二维码预留区" width="435">

[地球升起](examples/earthrise.json)是虚构展览的交接示例。随版本发布的原稿含四轮改稿历史。下方 [ATLAS](examples/atlas.json) 把品牌封面和社交信息图放在同一工程，数据为演示用途。

![ATLAS 双画板设计](examples/atlas.png)

## 安装

设计引擎是独立 Python 插件，无头命令、SDK 和可选的 Tk 表单共用一套操作。支持 Python 3.10+，已在 Windows x64、Python 3.12 验收。表单需要 Tk。源码安装宿主需要 Git、Rust 和平台 C/C++ 构建工具。请在独立虚拟环境执行。

```powershell
git clone https://github.com/WanX609/PhotoMind-Design.git
Set-Location PhotoMind-Design
python -m pip install "impasto-paint @ git+https://github.com/WanX609/PhotoMind.git@f1ebfa951b46fb572f22e9480f8b9775b08237d4"
python -m pip install .
python -c "from impasto import Canvas; assert hasattr(Canvas, 'peek_attachment')"
```

已有支持版本附件的 SDK 可跳过宿主安装。旧版也可能显示 0.9.2，请用上面的能力检查确认。当前桌面版安装 [wanx609.design.pmpack](plugins/wanx609.design.pmpack) 可获得画布尺寸、色板和提示词。这个可选数据包没有代码执行权限，不能单独提供排版和对象编辑。

## 试改一次

示例模板使用 Windows 的 Arial Bold 和微软雅黑，`pm-design fonts` 可列出本机字体。其他平台请改用已安装且覆盖所需文字的字体。以下命令不启动图形界面。

```powershell
pm-design new atlas.photomind examples/atlas.json --strict
$base = (pm-design info atlas.photomind | ConvertFrom-Json).revision
pm-design patch atlas.photomind examples/atlas.patch.json --base $base --dry-run --proof trial.png
pm-design patch atlas.photomind examples/atlas.patch.json --base $base --strict
pm-design diff atlas.photomind $base
pm-design check atlas.photomind --deep
pm-design export atlas.photomind report.pdf
```

用 `pm-design edit atlas.photomind` 打开独立表单。点选对象、试改并保存后，再让下一位编辑者重新读取修订号。过期提交会被拒绝。当前采用顺序交接，未实现多人实时合并。

```python
from photomind_design import Design

doc = Design.open("earthrise.photomind")
base = doc.version
changes = {"title": {"text": "月球来信"}}
trial = doc.draft()
trial.apply(changes, base=base)
print(trial.diff(base), trial.check())
if not trial.check():
    doc.apply(changes, base=base, strict=True)
```

## 交付与保留

- **继续改稿**用 `.photomind`。原稿包含普通像素图层、源对象、置入图片和历史。没有插件也可看图。旧版宿主重存会丢失附件索引，请只查看或使用可替换的副本。
- **对外交付**可选 PNG、逐画板 SVG、多页 PDF 和分层 PSD。SVG、PDF 的文字转轮廓。PSD 是分对象像素图层。检查到原生补笔或字体重排使源对象和画面不符时，矢量交付会停止，保留原生画面可选 PNG 或 PSD。
- 图片置入接受 JPEG、PNG 和静态 WebP。PSD 可由宿主按图层读入。插件没有实现从 PSD、PDF 或 SVG 反推设计对象，也没有提供 CMYK、专色或 PDF/X 印前流程。

## 许可和素材

[插件源码采用 MIT](LICENSE)。宿主及其 Python SDK [另按 AGPL-3.0-only 发布](https://github.com/WanX609/PhotoMind/blob/main/LICENSING.md)。插件 wheel 不捆绑宿主、字体或照片。

EARTHRISE 照片来自 NASA，[Apollo 11 原图](https://images-assets.nasa.gov/image/as11-44-6551/as11-44-6551~orig.jpg) 和 [Apollo 8 终稿照片，William Anders](https://science.nasa.gov/resource/apollo-8s-iconic-earthrise/)。展览、品牌、日期和场馆为示例，NASA 与活动无关联。再使用素材请查阅 [NASA 媒体使用说明](https://www.nasa.gov/nasa-brand-center/images-and-media/)。

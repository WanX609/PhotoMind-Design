# PhotoMind Design

**在同一张画布上穿插原生 HTML 和 PhotoMind 笔迹。** 用 HTML、CSS、SVG 做版式，在任意两层之间画画。Agent 可直接读取和修改源码。没有插件的读者仍能打开工程，看到保存时的画面。

[下载插件和可编辑示例](https://github.com/WanX609/PhotoMind-Design/releases/latest) · [HTML 图层与命令](docs/HTML.md) · [Paper Shaders](docs/PAPER.md) · [模板](docs/FORMAT.md) · [验收记录](docs/ACCEPTANCE.md) · [架构研究](docs/RESEARCH.md)

<img src="examples/ink/ink.png" alt="飞白水墨展海报。墨羽从字后穿出，飞白笔触从字前扫过" width="435">

《飞白》从底到顶有四层，分别为 [HTML 纸张和红日](examples/ink/paper.html)、原生丹顶鹤、[透明 HTML 文字](examples/ink/type.html)、原生飞白笔触。[复现脚本](tools/verify_ink.py)画出 100 笔，保存重开后把展期从 05.16 改到 05.23，再核对框外像素、撤销、重做和无插件导出。

> **请勿用旧版桌面端覆盖原稿。** Windows 0.21.2 便携版 [bd1595a](https://github.com/WanX609/PhotoMind/commit/bd1595a4e8e8a745f7f7333d5e80b41b118e47fd) 保存后会丢失 HTML 源码附件，画面和图层名仍在。相同版本号的构建可能不同。无法确认附件支持时请只查看，或用独立副本[验证接稿](docs/HTML.md#桌面补笔与跨进程接稿)。

## 安装

独立 Python 插件，支持 Python 3.10+，已在 Windows x64、Python 3.12 验收。建议使用独立虚拟环境。已有支持版本附件的 PhotoMind SDK 可跳过宿主安装。源码安装宿主需要 Git、Rust 和平台 C/C++ 构建工具。

```powershell
git clone https://github.com/WanX609/PhotoMind-Design.git
Set-Location PhotoMind-Design
python -m pip install "impasto-paint @ git+https://github.com/WanX609/PhotoMind.git@f1ebfa951b46fb572f22e9480f8b9775b08237d4"
python -m pip install ".[html]"
python -c "from impasto import Canvas; assert hasattr(Canvas, 'peek_attachment')"
```

旧 SDK 也可能显示 0.9.2，请用上面的能力检查确认。首次渲染需 Playwright Chromium、本机 Chrome 或 Edge，缺浏览器时可运行 `python -m playwright install chromium`。打开工程、读取源码和撤销不启动浏览器。桌面端 [pmpack 数据包](plugins/wanx609.design.pmpack)只提供色板、画布尺寸和提示词。

## 试一张海报

```powershell
python tools/verify_ink.py demo
pm-design html info demo/ink.photomind --stack
$read = pm-design html source demo/ink.photomind type --output type.html | ConvertFrom-Json
# 在编辑器里改 type.html，再预览和提交
pm-design html put demo/ink.photomind type type.html --base $read.revision --dry-run --proof trial.png
pm-design html put demo/ink.photomind type type.html --base $read.revision --strict
```

一个 HTML 文档对应一层。要让笔画从字后穿到字前，可在同一个文字层的上下各画一层。所有图层共用 PhotoMind 的顺序、蒙版、混合模式和历史。直接给 HTML 层补笔后，插件会拒绝覆盖。

用[照片做底图并导出原尺寸 PNG](docs/HTML.md#置入照片并导出全尺寸-png)，或用 [Paper Shaders 做渐变底色、透明波纹和网点](docs/PAPER.md)。试稿图最长边 800 px，交付前请核对[预检结果与实际投放尺寸](docs/HTML.md#预检和交付)。

## 旧版对象模板

继续使用 JSON 模板、对象补丁和矢量交付时运行 `python -m pip install ".[templates]"`。旧版表单另需 Tk。两套功能可用 `".[html,templates]"` 一起安装。HTML 图层不依赖模板引擎。

[地球升起](examples/earthrise.json)是虚构展览的交接示例。[ATLAS](examples/atlas.json) 把品牌封面和社交信息图放在同一工程，数据为演示用途。

![ATLAS 双画板设计](examples/atlas.png)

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
- **模板交付**可选 PNG、逐画板 SVG、多页 PDF 和分层 PSD。SVG、PDF 的文字转轮廓。PSD 是分对象像素图层。检查到原生补笔或字体重排使源对象和画面不符时，矢量交付会停止，保留原生画面可选 PNG 或 PSD。
- 图片置入接受 JPEG、PNG 和静态 WebP。PSD 可由宿主按图层读入。插件没有实现从 PSD、PDF 或 SVG 反推设计对象，也没有提供 CMYK、专色或 PDF/X 印前流程。

混合工程以原生画面为准。HTML 层以像素参与合成，HTML 源码保存在 `.photomind` 中。浏览器的 DOM 和着色器不会随 PSD 导出。

## 许可和素材

[插件源码采用 MIT](LICENSE)。宿主及其 Python SDK [另按 AGPL-3.0-only 发布](https://github.com/WanX609/PhotoMind/blob/main/LICENSING.md)。插件 wheel 不捆绑宿主、字体或照片。随包提供的 [Paper Shaders](photomind_design/vendor/paper/README.md) 遵循 Apache-2.0，按需加载。

EARTHRISE 照片来自 NASA，[Apollo 11 原图](https://images-assets.nasa.gov/image/as11-44-6551/as11-44-6551~orig.jpg) 和 [Apollo 8 终稿照片，William Anders](https://science.nasa.gov/resource/apollo-8s-iconic-earthrise/)。展览、品牌、日期和场馆为示例，NASA 与活动无关联。再使用素材请查阅 [NASA 媒体使用说明](https://www.nasa.gov/nasa-brand-center/images-and-media/)。

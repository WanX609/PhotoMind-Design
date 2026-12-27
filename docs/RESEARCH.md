# PhotoMind Design 架构研究

设想一张双语活动海报。编辑把日期改到下周，Agent 换一张主图，另一位 Agent 再把标题扩成两行。每一步都要能回答三个问题。改的是哪个对象？哪些对象应该跟着移动？重开工程后，能否只撤销最后一步？这些问题决定了原稿的结构，也决定了交付格式各自承担的任务。

## 六款工具提供的依据

下表区分产品行为、公开接口和实现说明。PSD 规范描述磁盘格式。Figma 工程文章记录作者当时的实现。Inkscape 的开发文档直接描述代码结构。其余产品只依据公开文档讨论可观察的行为。

| 产品 | 可核实的设计 | 对本插件的影响 |
| --- | --- | --- |
| Photoshop | [替换智能对象内容](https://helpx.adobe.com/photoshop/desktop/create-manage-layers/smart-objects/replace-the-contents-of-a-smart-object.html)保留已有变换。[PSD 规范](https://www.adobe.com/devnet-apps/photoshop/fileformatashtml/)分别定义图层像素、蒙版和文字等附加信息。 | 图片框保存尺寸、适配方式与焦点，素材另存。换图只改引用。像素图层和可编辑文字要分开验收。 |
| Illustrator | [符号定义](https://helpx.adobe.com/illustrator/desktop/manage-objects/traces-mockups-symbols/symbols-panel-options.html)可联动多个实例，实例也能解除关联。[数据合并接口](https://developer.adobe.com/firefly-services/docs/illustrator/guides/template-setup/)把变量绑定到文字、图片等对象，[导出](https://helpx.adobe.com/illustrator/desktop/save-and-export/export-files-to-different-formats/export-artwork-from-illustrator.html)可按画板拆分。 | 品牌样式放进组件，日期和地区留给实例覆盖。印刷版和社交版共享定义，分别交付。 |
| Figma | [多人编辑技术说明](https://www.figma.com/blog/how-figmas-multiplayer-technology-works/)以对象 ID、属性和值解释同步粒度，由服务器协调各客户端的变化。 | 采用按 ID 修改指定属性的接口。对于离线单文件，冲突时让调用者重读当前版本，避免后台自动覆盖。 |
| Affinity Designer | [约束文档](https://s3-eu-west-1.amazonaws.com/affinity-docs/help/designer/English.lproj/pages/DesignAids/constraints.html)把子对象的边缘锚定与缩放分开控制，父容器改变时可保持边距。 | 为跨尺寸设计提供明确的对齐关系。用栏网格控制跨度，用锚点描述位置。 |
| Canva | [品牌模板数据接口](https://www.canva.dev/docs/apps/rest-apis/reference/brand-templates/get-brand-template-dataset/)能先列出模板字段及其类型。 | Agent 先读取对象角色、类型和 ID，再决定改哪些字段。文案相同的两个标题也能分别定位。 |
| Inkscape | [SPDocument](https://inkscape.gitlab.io/inkscape/doxygen/classSPDocument.html)同时容纳通用 XML 树和有类型的对象树。 | 持久化模板与解析后的对象各有职责。只保存改稿所需的语义，布局结果可以重新计算。 |

## 工程保留哪些数据

外置 JSON 容易单独编辑，却可能在复制工程、崩溃恢复或回退版本时与画面失去对应。只放一张合成预览最省图层，但接手人无法隔离主图，换日期也要重新生成整版。把文字、排版和字体库直接放进绘画引擎，则所有绘画用户都要承担相关依赖的维护。

这里采用**原生工程中的普通图层和随版本保存的附件**。每个设计对象对应一个局部栅格图层。模板、对象与图层的关联以及素材字节随同一次 `Canvas.edit` 提交。宿主按内容去重、限制附件大小并校验摘要，把附件当作不可执行的数据。插件按需加载，负责解释结构和校验引用。未安装插件的用户仍可在支持附件的宿主中查看、导出、撤销和保存。更早的宿主可以显示普通图层，用它重新保存可能丢失附件索引。

桌面数据包可提供画布预设与提示词。无头编辑和可选表单由单独安装的 Python 包提供，打开工程不会启动程序或按附件中的路径访问本机。通用附件接口也可用于其他插件的批注或生成参数。名称用来区分数据用途，不能充当权限边界或存放密钥。

JSON 模板中的对象 ID 在整份设计中唯一。组件定义给出公共字段，实例逐字段覆盖，类型固定。例如两块画板共享同一种日期字样，单独改手机端日期保留其余实例。修改公共字号后，显式覆盖字号的实例仍保留自己的值。按解析前后的对象差异决定重绘范围，避免换一张图时重排无关文字。

## 版面求解和低成本检查

各画板使用局部坐标，在宿主画布上水平拼版。一个工程即可预览多种尺寸，也能共用撤销记录。代价是总宽度和整张拼版的像素面积都受限。画板很多或尺寸差异很大时，宜按交付批次拆分工程。

[布局模块](../photomind_design/layout.py)先合并组件属性，再按依赖顺序解算锚点。例如日期的位置可依据标题框底边加固定间距。要给两行标题留空间，需同时增大标题框高度。文字溢出本身不会推开下方内容。单向依赖形成有向无环图，循环、跨画板引用和越界会被拒绝。通用约束求解器能处理更多双向关系，但还需定义冲突优先级和松弛规则，改稿影响范围也更难预测。

Agent 可用 `Canvas.peek_attachment` 在一次只读事务里取当前修订与对象清单，无需解码整幅绘画。预检按画板和左边界排序，用扫线维护仍可能相交的对象，再比较纵向区间。相接的边允许共用，背景和有意叠放的装饰可显式豁免。密集重叠时最坏仍需两两比较。包围盒会把透明区域也算进去，疑似冲突还需看局部图。

## 排版与渲染选择

[Pillow](https://pillow.readthedocs.io/en/stable/reference/ImageFont.html)方便生成位图和测量文字，高级排版依赖可用的 RAQM 构建。[Pango](https://docs.gtk.org/Pango/class.Layout.html)提供完整段落布局，采用常见的 [PyGObject 绑定](https://pygobject.gnome.org/getting_started.html#windows)会增加 Windows 运行环境的部署工作。[Skia 的简单绘字接口](https://skia-python.github.io/skia-python/reference/skia.Canvas.html)本身缺少字体回退与完整塑形。

[排版模块](../photomind_design/typography.py)面向横排中英文。它按 [Unicode 字素边界](https://www.unicode.org/reports/tr29/)选择回退字体，用 [HarfBuzz](https://harfbuzz.github.io/what-is-harfbuzz.html)计算字形和位置，再从 [Unicode 断行机会](https://www.unicode.org/reports/tr14/)中选择容得下的行，按实际行重新塑形。首行可见字形顶边对齐，后续行使用基线间距。检查同时考虑前进宽度、实际轮廓和描边，在裁切前报告缺字与溢出。

工程只接受已安装字体的文件名，可记录主字体指纹。不同机器的回退字体仍可能改变排版。已保存的图层保留上次外观，重新排版或导出前应核对字体。当前范围不涵盖竖排、完整双向段落和印刷级中文标点挤压。

## 人机交接和交付

Tk 表单、CLI、Python SDK 共用 `apply`。各方基于读到的修订提交局部修改，保存时再检查磁盘版本。两人同时打开同一版本，后提交的一方需要重读变更，哪怕双方改了不同字段。这个代价换来了无需协调服务器的顺序交接和明确的撤销边界。

[渲染模块](../photomind_design/render.py)让图层、逐画板 SVG 和多页 PDF 共用 Skia 路径。文字转成轮廓，接收方无需安装同一套字体，但无法直接搜索或编辑文字。SVG 内嵌图片，PDF 按画板像素和 PPI 换算物理尺寸。PSD 复用宿主的分层输出，保留可分别处理的像素图层，不提供 Photoshop 原生文字和智能对象。需要继续改稿时一并交付 `.photomind` 原稿。

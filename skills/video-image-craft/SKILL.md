---
name: video-image-craft
description: >-
  当进行任何图像生成、图生图、海报/封面设计、代码化动效视频（HyperFrames/Remotion/AE）、
  AI 视频生成提示词编写、AI 音乐 MV 制作、放大超分或后处理调色时使用此技能，不论用户是否要求美化或调优。
  Use when generating images, writing image/video prompts, designing posters or covers,
  building programmatic motion videos, producing AI music MVs, upscaling, or color grading.
---

# 视频与生图制作规则

## 1. 场景路由

| 任务场景 | 推荐管线 | 关键要点 |
| :--- | :--- | :--- |
| 写实摄影 / 质感人像 | SDXL 写实底模（如 `RealVisXL_V4.0`） | 双通道分层词、摄影布光词、防蜡像/防拉丝负面词、二阶段 1.5x 重绘 + `SwinIR_4x` |
| 二次元 / 插画 / 赛璐璐 | 二次元底模（如 `animagine-xl-4.0`） | 避复杂建筑与写实脸；远景用雾遮盖；`4x-AnimeSharp`（硬边平涂用 `LANCZOS 2x`） |
| 概念海报 / 封面 / 高遵循度文字图 | 自然语言生图模型（Nano Banana / FLUX） | 自然语言五段式或 JSON 结构化描述；禁空洞废词；参考图锁特征 |
| 动效短片 / 片头片尾 / 产品宣传 | HyperFrames / Remotion / AE | 联动 `frontend-design-rules` 表面美学；动量矢量守恒；禁空闲呼吸；抽帧检查 |
| AI 首尾帧图生视频 | FL2VA 类视频模型 | 首尾帧等比同透视；首行声明时间对齐；只写帧间动态；禁用项内联文末 |
| AI 多镜生成视频 | 按镜头强项分模 | 9 块电影镜头词序；单镜 1 主运镜 1 主动作；天气光影自洽 |

## 2. 生图去 AI 味、去蜡像与放大选型

- **禁空洞废词**：在自然语言模型中禁用 `stunning, breathtaking, masterpiece, best quality, hyperrealistic, 8k, award-winning` 等无效词，改写物理材质、光学与微瑕疵细节；多主体一致性场景优先用 JSON 结构化描述。
- **SDXL 五段式与分层**：`[主体与材质微细节] + [动作姿态与景别构图] + [物理环境与表面质感] + [明确光源方向与色温] + [镜头焦段/胶片纹理]`；`CLIP-G` 放风格/气氛/媒介，`CLIP-L` 放局部材质/服饰/纹理；布光写具体术语（如 `side window light`、`rembrandt lighting`、`rim light`、`negative fill`、`golden hour`）。
- **分辨率与细节增强**：维持 1024 面积量级基准分辨率，不硬插值低分图；细节不足走二阶段潜空间 1.5x 重绘（`denoise 0.34~0.45`）或动态 sigma 节点（SDXL 下 `detail_amount < 0.25`，过高必过锐化伪 HDR）；CFG 控制在合理区间防烤焦。
- **防糊脸 / 防拉丝**：去掉引发模糊的 `shallow depth of field`，改用 `deep focus, everything in sharp focus, frozen motion, no motion blur, every detail crisp`；负面词标配 `motion blur, panning blur, motion smear, streaking, ghosting, plastic skin, waxy skin, airbrushed, doll, mannequin, 3d render, cgi, dead eyes`；密集小元素易拉丝，改为近景少量主体、远景人群用雾隐去。
- **放大选型表**：

| 画风 / 题材 | 推荐放大方案 | 禁用项 |
| :--- | :--- | :--- |
| 写实 / 半写实 / 厚涂 | `SwinIR_4x`（再 LANCZOS 回缩至 2x） | 禁 `4x-AnimeSharp`（易刷刮痕） |
| 二次元 / 赛璐璐（柔线/含噪点） | `4x-AnimeSharp` | 禁用于写实照片 |
| 平面版画 / 水墨 / 硬边平涂 | `LANCZOS 2x`（禁 `UnsharpMask`） | 禁照片级 ESRGAN（易出划痕噪声） |
| 像素风 | 下采样到 `grid x grid` 后 `NEAREST` 放大 | 禁直接对高分糊边图 `NEAREST` 放大 |

- **调色防蜡像与验收**：过重 `duotone` + 暗角 + 颗粒会压平局部对比导致发灰发蜡像；写实风可从 `duotone 0.10` / 暗角 `0.24` / 颗粒 `0.045` + `UnsharpMask(1.2, 60, 3)` 起步（平涂/版画禁加 `UnsharpMask`）。**禁用缩略图或单靠 Laplacian 方差判好坏**，必做 **1:1 原像素局部裁切目检**与同 seed 成对 A/B 对比。

## 3. 代码化动效视频规则（HyperFrames / AE / Remotion）

- **开工前锁定**：画幅、时长、帧率（30/60fps）与色彩表面（亮底网格 / 暖纸编辑 / 深空暗底），避免默认黑底加发光圆晕。
- **绝对禁令（命中即重做）**：
  - 角落 HUD 或装饰编号徽章（`01/02`、BPM/FPS、角标、无意义进度条）；
  - PPT 幻灯片版式（平色块底 + 孤立卡片、页眉正文页脚）；
  - 假数据统计墙、口号三连句、用 emoji 当正式图标；
  - 刺眼紫蓝霓虹渐变与大面积泛光粒子；
  - 网页页脚式结尾定格超过 `1.4s`；未抽帧查看渲染画面就自证合格。
- **动量矢量守恒（转场规则）**：
  - 全片固定 **1 个主方向（默认 `LEFT`）**，转场只保留 2~3 种；**禁交叉溶解 Crossfade**。
  - A 退场决定 B 入场：同轴、同向、匹配速度（退 `power4.in` + 进 `power4.out`，入场从路径 `>= 50%` 处切入），双侧运动中切换。
  - Z 轴缩放符号不反向镜像（缩小退场不接放大入场）。
  - 舞台根元素必须设不透明底色，防止重叠转场窗口透明度之和 `< 1` 出现白闪。
- **曲线与错峰**：入场 `ease-out`（约 `12f / 0.40s`），退场 `ease-in`（约 `13~17f`），CTA 结尾节奏减半（约 `6f`，定格 `0.6~1.4s`）；禁纯 `opacity` 淡入（至少叠加位移/缩放/模糊 2 个通道）；禁等距 `40~80ms` stagger，改用非均匀错峰（相邻重叠约 50%，总时长 `< 500ms`）；禁 `bounce.out` / `elastic.out`，显著过冲全片最多 1 次；仅驱动 `transform` / `opacity` / `clip-path`。
- **禁空闲呼吸与戏剧停顿**：禁用 `breathe / float / glow pulse` 正弦循环充当持续动画；大动作与结果之间留 `0.3~0.75s` 静止停顿。
- **Slide Test 与抽帧**：遮住文字若超过一半帧只剩平色块和卡片即判 PPT 重做；代码化渲染使用暂停可寻址确定性时间轴（禁 `Date.now()` 与无种子 `Math.random()`）；抽检首帧、入场、转场切点、高潮与尾帧；封装常用 `libx264 -crf 17 -pix_fmt yuv420p -movflags +faststart`。

## 4. AI 生成视频提示词与音乐 MV 骨架

- **9 块电影镜头词序（英文，每块 1~2 词）**：`[景别+机位], [主体与外观], [具体动作], [环境+天气], [光线], [运镜], [风格+色调], [情绪], [光学/胶片]`；天气与光线自洽；单镜 1 主运镜 1 主动作；多镜保持角色特征锚定一致。
- **FL2V 首尾帧约束**：首尾帧宽高比与透视一致；提示词首行写时间对齐声明（说明图 1 对齐 `0.00s`、图 2 对齐 `S.SSs`）；正文只写帧间动作轨迹、物理交互与光影变化，不复述静态外观；无负面框时文末内联排除 `No text, subtitles, or watermarks. Same objects, same lighting, no cuts.`。
- **AI 音乐 MV 流程骨架**：
  - 开工确认风格/角色/叙事/镜数/字体/规格/响度 → 音频解构 → 分镜 JSON → 参考图锁角色生图 → 编译确定性引擎 → 渲染前停占显存重服务 → 审计与混音封装。
  - **节拍检查**：BPM 注意防倍频/半频误判（需提示基准 BPM 并人工复核），切点吸附节拍网格。
  - **每镜有动态**：分镜均长 ≤ 5s，避免纯静态原画配慢速平移冻结画面；图生视频片段按 3 帧（开头/中点/末尾）核对有无换装、变色、背景篡改或多余文字；i2v 分辨率对齐模型步长倍数（如 32 倍数）。
  - **字幕规范**：一屏 ≤ 2 行、每行 ≤ 12 汉字；双行按断句逐行揭示；位移+模糊+透明度入场；绝对定位固定高度容器（禁 flex 堆叠全部字幕 cue 把当前行顶出视口）；混合音轨 ASR 仅校验词序不直接当字幕精确时轴。
  - **混音与验收**：`aac -b:a 320k -ar 48000 -movflags +faststart`，结合冻结段/切点对齐/首 3 秒亮度/响度检测与单张全尺寸抽帧目检，不用文件体积判合格。

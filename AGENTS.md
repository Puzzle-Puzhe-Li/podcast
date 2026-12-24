# 每日神经科学英语听力 — 生成流水线

每日新闻完全在本机生成：Windows 计划任务每天 07:30 调 `daily_news.py`，由 DeepSeek API 选材写稿、`tts.py` 合成音频，并把英文稿推到飞书文档。GitHub Actions 已弃用（`cloud/` 仅作历史归档），Trae 内不再用大模型做每日生成。

## 运行方式（现行：本地 Windows 计划任务 + DeepSeek API）
- 定时：Windows 计划任务「每日神经科学英语听力」，每天 07:30 以当前用户（Interactive）运行
  `D:\Softwares\anaconda3\envs\edge-tts\python.exe "f:\podcast\daily_news.py"`，工作目录 `f:\podcast`。
  只在本机开机且用户已登录时触发；漏跑不自动补跑，需要时手动执行下面的命令。
- 手动执行：
  ```
  D:\Softwares\anaconda3\envs\edge-tts\python.exe f:\podcast\daily_news.py
  ```
  可选参数：`--no-feishu`（只出 txt + 音频）、`--no-tts`（只出 txt）。
- 密钥配置：`f:\podcast\.env`（含密钥，不要提交到任何仓库）
  - `DEEPSEEK_API_KEY`：DeepSeek 开放平台 key，模型默认 `deepseek-chat`。
  - `FEISHU_APP_ID` / `FEISHU_APP_SECRET`：飞书自建应用，需开通 `docx:document`（创建及编辑新版文档）与 `drive:drive`（云空间文件管理，用于设置链接分享）。
  - 可选 `FEISHU_FOLDER_TOKEN`（应用自己创建的文件夹）、`FEISHU_DOMAIN`（企业域名，用于拼文档链接）。
- 日志：`f:\podcast\logs\daily-YYYY-MM.log`。

## 流程（daily_news.py）
1. 抓取 RSS（Nature / Nature Neuroscience / Nature Biotechnology / Nature 神经科学专题 / Science / ScienceDaily / MedicalXpress），只保留 7 天内条目；不用 Google News，避免聚合跳转链接和无摘要条目。
2. 先按标题词重合度与 `sources.json` 已用链接预筛，再把根目录历史 `.txt` 的「标题 + 正文开头」清单和候选一起交给 DeepSeek，让它自查重复（发现重复返回 `duplicate` 并换选）。
3. 校验英文词数（≥130）与段数（≥3），不达标时保持同一标题改稿（不重新选材，避免触发查重）。
4. 保存 `YYYY-MM-DD 标题.txt` 到 `f:\podcast\news` 目录，并把所选新闻的原文链接记入 `sources.json`；再调 `tts.py` 生成 mp3/lrc。
5. 调飞书 OpenAPI：新建以英文标题命名的文档，正文只放英文段落，文末附「References」1~3 条可点击参考链接，并设为「组织内获得链接的人可阅读」。

## 判重数据源
- 判重清单 = `f:\podcast\news` 目录下**最近 7 天**的 `YYYY-MM-DD *.txt`（取标题 + 首段英文片段）；更早的 txt 不参与判重但仍保留归档。
- `f:\podcast\sources.json`：已用过的新闻原文链接，命中的候选直接剔除（确定性判重）。

## 产物位置
- txt：`f:\podcast\news\YYYY-MM-DD 标题.txt`（中英对照，供听力与判重，不含参考链接）。
- mp3 / lrc：`f:\podcast\神经科学脑机接口英语新闻\标题.mp3|.lrc`（文件名去掉日期前缀），由百度网盘客户端同步备份。
- 飞书文档：每天一篇，标题与正文只用英文；文末固定「References」，最多 3 条（新闻源 / 期刊或机构官网原文链接），链接必须来自抓取列表，禁止模型编造。

## 历史归档（不再使用）
- `cloud/`：早期 GitHub Actions + DeepSeek 云端流水线（含百度上传、站点生成），workflow 已删除，仅作参考。

## 选材规则（优先级从高到低）
1. 时效性：只考虑 7 天内的材料，越近越优先。
2. 领域排序（从高到低）：
   a. 脑机接口（brain-computer / brain-machine interface、神经接口、脑植入、神经解码、ECoG、运动想象、Neuralink、Synchron、Blackrock 等）—— 最优先
   b. 运动神经科学（运动皮层、运动控制、脊髓、假肢、运动学习）
   c. 认知 / 系统神经科学（记忆、注意、决策、前额叶、海马）
   d. 环路 / 分子神经科学（突触、离子通道、基因、蛋白、连接组、转录组）
   e. 一般生物学
   f. 人工智能
3. 话题热度：高影响力期刊、被多家报道、有明确应用前景的话题优先。

## 去重规则（必须与"已报道清单"比对后执行）
- 比对方式：从文件名中去掉日期前缀（`YYYY-MM-DD `）得到标题，再逐条比对新选题与历史 `.txt` 的标题关键词与正文内容（研究机构、论文主题、设备名、关键数据）。
- 新文章报道的是同一篇论文 / 同一研究 / 同一实验（主题与关键事实高度重合）→ "同一事件重复报道"，跳过，换下一条。
- 标题或摘要出现更新信号词（correction / retraction / reply / response / follow-up / update / phase 2 / later / new data / previously / additional 等）→ "事件后续进展"，不算重复，可单独成篇。
- 同一家公司 / 设备（如 Neuralink、Synchron、Paradromics）但属于全新研究、新试验、新里程碑（与历史稿内容不同）→ "新事件"，可写。
- 一句话原则：同论文 + 内容重合 = 重复（跳过）；带更新词 = 后续（可写）；同公司但新事件 = 可写。

## 文本要求
1. 语言：美式英语，口语化、自然，适合"听"。
2. 难度：面向有专业背景的听众，约 CEFR C1；用词与概念可较深。脑机接口、运动神经科学等领域的常见概念（如 BCI、ALS、脊髓损伤、运动皮层、神经元、电极、解码、自由度等）不再加通俗解释；仅对罕见或全新的术语作简短说明。
3. 篇幅：正文 130~150 词，目标约 140 词（120~160 词/分钟 × 约 60 秒，约 1 分钟朗读）。
4. 结构：开场引入 → 主体（背景、方法、关键发现）→ 意义与展望。
5. 句子：每句完整、以清晰的句末标点（. ! ?）结尾，便于 tts.py 切句并在 .lrc 中逐句显示。

## 输出格式
- 文件名：`YYYY-MM-DD title.txt`（日期 + 标题，如 `2026-12-23 Science Names Brain-Computer Interfaces a Top Breakthrough of 2026.txt`）。日期用于排序与判重，标题用于生成 mp3/lrc 文件名（去掉日期前缀）。
- 文件内容：按"段落"组织，每段两段式——先一整段英文，空一行后接整段中文译文；段与段之间再空一行。不写标题、日期、来源、生词表。
- 英文段内句子用空格连写（不换行）；中文段内句子直接连写（不换行）。
- 示例：
    This is the first English sentence. This is the second English sentence.

    这是第一句中文。这是第二句中文。

    This is the third English sentence.

    这是第三句中文。

## 音频与字幕输出规则
- tts.py 为同一 `.txt` 生成 `.mp3` 与 `.lrc`，直接输出到 `f:\podcast\神经科学脑机接口英语新闻`（由百度网盘客户端同步备份）。
- 输出文件名 = txt 文件名去掉 `YYYY-MM-DD ` 日期前缀后的标题部分（如 `2026-12-23 Title.txt` → `Title.mp3` / `Title.lrc`），不带日期。
- 不打包 zip，不删除中间产物；`.mp3` 与 `.lrc` 即最终交付文件。
- `.lrc` 仍逐句分行：每句「时间戳 + 英文句」一行、其下一行是中文译文。

## 完成后回复用户
脚本结束时会打印摘要（标题、txt/mp3/lrc 路径、英文词数、音频时长、飞书文档链接）；需要汇报时按这段摘要转述。

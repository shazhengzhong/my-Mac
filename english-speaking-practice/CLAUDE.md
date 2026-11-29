# 英语口语练习 · 项目交接

## 项目位置与用途

- 目录：`/Users/shazhengzhong/Downloads/diary-pronunciation-coach`
- 家庭内部使用的英语日记 / 口语练习应用，不公开注册。
- 技术栈：Django 5.2 + Python 3.14 + SQLite + 服务端模板 + 原生 JS + PWA。
- 当前应用名：**英语口语练习**；PWA 短名称：**口语练习**。
- 这个目录不是 git 仓库。不要假设有版本控制；不要删除日记、录音、`private_media`、`.env`、`.bak` 或旧的 APK，除非用户明确要求。

## 当前实际状态（2026-11-16）

### 界面

- 新主题在 `static/css/theme.css`，基础样式在 `static/css/app.css`。
- 视觉方向：近白底 + 轻蓝/轻粉/薄荷渐变，白卡片，蓝色主色，珊瑚/琥珀/薄荷/紫色点缀；按钮小而简洁，间距紧凑。
- 手机端顶部导航隐藏重复的「首页 / 邀请家人 / 成员」入口，这些入口仍在首页卡片中。
- 当前图标：方案 **08 双语气泡**（白底，蓝色大气泡 + 珊瑚色小气泡）。
- 日记详情页：上方“阅读”卡片（默认全英文、可切换全中文/全英文，可收起；全英文按空行分段，同一段内自动折行，全文正常/慢速朗读、逐词高亮、单词可点）；下方“中英对照”卡片（每句正常/慢读 + 整句录音 + 录音历史，单词可点）。
- 正文不显示音标；点击单词从底部弹出半屏单词卡，卡内显示彩色分词、音标、中文词性/释义、单词发音/循环、单分数录音测评 + 录音回放、拼写音节卡片、音标音节、音素卡片、自然拼读 + 音节拼读，支持向下滑关闭。
- **音标显示体系：美音 KK，英音 DJ，不再把 IPA 直接显示给用户。** 内部仍保存 IPA 供音频、音节切分和音素索引使用，只在 `word_card`、查词页、拼读页和音标校对表单的显示层转换。例：美音 water `/'wɔtɚ/`、named `/nemd/`、every `/'ɛv·ri/`；英音 water `/ˈwɔːtə/`、named `/neɪmd/`、every `/ˈev·ri/`。单词卡右上角显示 `KK 美音` / `DJ 英音`；音标校对表单输入 KK/DJ，保存前再转回内部 IPA。
- 单音节词显示时不带重音符号：CMUdict/Britfone 源数据也会给单音节词标 `ˈ`，内部用 `display_ipa()` 去掉，再转 KK/DJ；例如 named 美音 `/nemd/`、thought 美音 `/θɔt/`、bed 美音 `/bɛd/`。旧 `WordToken`/`WordLookup` 里已存的重音标记也会在显示层修正。
- 旧的独立练习弹层、正文音标、中文释义朗读按钮、`view-mode` 切换均已移除。
- 单词卡不显示“播放中/播放完毕”文字；底部状态区预留高度，避免上下闪跳。
- 朗读中的当前词用蓝色高亮，已读过的词变蓝色字、不变暗；句子和全文 TTS 时间戳统一由 `static/js/tts-timings.js` 对齐。Azure SDK 提供逐词时间戳；旧 CosyVoice 时间戳曾出现重复词、跨句合并词（如 `freshI`）和省略号标点，时间轴脚本会去重、把合并词按字符比例拆开、跳过无法匹配的碎片，并在词与词之间补间，不再整段回退到按长度估算。
- 图标预览页：`static/icon-options/index.html`。
- PWA / 苹果主屏 / favicon / Android 图标都在 `static/icons/`，Android 壳图标在 `android-shell/res/mipmap-xxxhdpi/ic_launcher.png`。

### 服务

- 翻译：DeepSeek（`TRANSLATION_PROVIDER=deepseek`，Key 只在 `.env`）。
- 句子/全文/单词/音节发音：Microsoft Azure AI Speech（`TTS_PROVIDER=azure`、`WORD_TTS_PROVIDER=azure`）；美音 `en-US-AriaNeural`，英音 `en-GB-SoniaNeural`。Key、区域和音色只在 `.env`；使用官方 `azure-cognitiveservices-speech` SDK，全文逐词时间戳来自 SDK `synthesis_word_boundary`。
- 单词卡/查词页的**单词**发音使用 Azure（`WORD_TTS_PROVIDER=azure`），音频缓存到 `WordTtsRender`；Edge 和 CosyVoice 的旧适配器仍保留在代码里，只用于临时回滚。
- 单词/句子/全文/查词都走 `get_tts_provider`，当前全部使用 Azure Speech。
- Azure 单独读单词时也可能有句末语调；如果某个词仍有问题，优先用 Azure SSML 的音素/韵律控制，而不是切回 CosyVoice。
- 单词测评：腾讯云 SOE；拍照 OCR：腾讯云 OCR；Key 只在 `.env`。
- 单词卡释义：DeepSeek 按需生成结构化 `senses`（多词性/多释义），缓存在 `WordLookup.senses`；第一次点新词可能等待 1–2 秒。查词使用独立的每日额度 `WORD_LOOKUP_DAILY_REQUEST_LIMIT`（默认 100），不再挤占日记翻译的 20 次额度；额度不足时单词卡会显示具体提示。
- 音节播放：单词卡同时显示**拼写音节**和**音标音节**。拼写切分优先使用 Moby 公有领域 hyphenation 数据，并把双写辅音边界移到后一音节（banana→ba·na·na、tabby→ta·bby、family→fa·mi·ly），OOV 才回退 pyphen。音标音节来自 CMU/syllabify，并做了 maximal-onset 调整（banana→bə·ˈnæ·nə、tabby→ˈtæ·bi）。**不要再用 CosyVoice 直接合成孤立音标音节**：`B AH0` 单独会读成 “Bye”、`N AE1` 会读成 “Nah”。单个音节按钮优先用 Azure IPA SSML 直接合成完整音节；失败才取 Azure 整词音频，用腾讯 SOE 返回的音素时间轴按 CMU 音节切分并缓存；**音节序列优先用 Azure IPA SSML 一次合成“各音节 + 短停顿 + 最后完整整词”**，失败才回退到切片拼接；单词卡底部提供「自然拼读」（整词 → 每个音节先读纯音素、再读该音节拼读 → 整词；音素不加 schwa，并截掉尾噪；回退播放时逐个高亮）和「音节拼读」两个按钮；「音节拼读」也是整词 → 各音节 → 整词。「自然拼读」优先前端逐段播放固定音素；连续音/元音按目标时长用浏览器 `preservesPitch` 放慢（连续音约 0.7s、元音约 0.65s、双元音/卷舌音约 0.75s、`ə` 约 0.6s），塞音/塞擦音保持原速短释放，避免循环拼接的震动感；整段一次合成的后端音频只作失败回退。「音节拼读」也优先逐段播放，后端整段作回退。所有音素仍是同一个 Azure 音色。单词卡词形和 IPA 行都在音节之间显示 `·`（单音节不显示）。英式音素/音节数据已经接入：Britfone 保留全部发音变体，按美式音节数选择最匹配的变体（family→/ˈfæməli/）；再用英式 IPA 的元音核做 maximal-onset 切分，与拼写音节对齐（comfortable→kʌm|fə|tə|bəl、vegetable→ˈvedʒ|tə|bəl）。英式音节数少于拼写音节数时，字母卡按最短相邻拼写音节合并（vege|ta|ble），音标音节按钮按实际音节高亮；-le 结尾按 /əl/ 处理，l 卡对应 /l/、末尾 e 卡静音；只有 Britfone 未收录且没有人工校对、或英式音节多于拼写音节时才回退美音音素卡（tabby 已加入 `_UK_MANUAL_IPA`），单词发音和 IPA 仍按英音。
- 单音素音频全部来自**同一个 Azure 音色**（美音 Aria / 英音 Sonia），不再混入 OLS/Lingua Libre/Commons 人声，避免拼读时突然换声。`words/us|uk/` 是从自然单词里按腾讯 SOE 音素时间轴切出的停音、塞擦音、双元音和卷舌音（如 eɪ 来自 "say"、ɜr 来自 "fur"、ər 来自 "water"，都是一段连续音，不是两个音拼接）；`fixed/us|uk/` 是单元音和 f/v/s/z/h/m/n/l/r/w/j/θ/ð/ʃ/ʒ/ŋ 的中性独立 IPA 固定 WAV。播放时只读本地文件，不调用 TTS；连续音由前端放慢播放，不用循环素材；音色是 AI 合成（CREDITS.md 已披露）。旧的 Yun-lab7/Commons/OLS/Lingua Libre 文件只保留追溯，不进入主映射。用 `scripts/build_fixed_phonemes.py` 和 `scripts/build_word_phonemes.py` 重建。需要服务器有 `ffmpeg`。切分失败（无 ffmpeg、SOE 无音素时间轴、OOV 数量不一致）才回退 CMU SSML。UK 无音标音节数据时回退到 Azure 拼写音节文本。
- 翻译/手动保存英文后，以及打开已有日记详情页时，会后台预生成当前口音的**每句正常朗读**和**每个唯一单词的 IPA 音频**（`diaries/audio_prewarm.py`，线程执行，不阻塞请求；单元测试关闭 `AUDIO_PREWARM_ENABLED`）。命令行可手动补：`.venv/bin/python manage.py prewarm_diary_audio --diary <id> --accent us|uk`。首次打开旧日记会触发后台预热；已有日记也可用命令一次性补齐。
- 播放延迟：单音素改由 `phonemes/<path>` 直接返回固定 WAV（`Cache-Control: private, max-age=31536000, immutable`），单词卡打开时前端立即 `fetch(..., {cache:"force-cache"})` 预取，点击字母卡直接播放，不再 POST 生成。单词发音在点开单词时用 `data-word-tts-url` 与卡片请求并行预取；句子朗读在页面加载后按 350ms 错峰预取并缓存音频。TTS/单词音频响应改为可私有缓存（录音仍 `no-store`）。首次出现的新词/新句仍可能需要合成；参考 APP 那种“点开即响”通常是内置真人录音/离线包，不是点击时才云端 TTS。
- `every` 使用人工校对的内部 IPA `/ˈɛvri/`（两音节，音素 `/ɛ/ /v/ /r/ /i/`），不采用 CMUdict 的三音节 `EH V ER IY`；美式优先走 `_US_IPA_OVERRIDES` / `_US_SYLLABLE_OVERRIDES`，英式为 `/ˈevri/`。界面显示：KK `/'ɛv·ri/`、DJ `/ˈev·ri/`。`/ər/` 来自 CMUdict 的 `ER0`，不是 KK。
- 字母卡按字形分组，不再逐字母硬套：`ur`（fur/curly）、`ll`（yellow）、`ow`（yellow）、`es`（doesn't 的 /z/）、`a-e`（named）、`'t`（doesn't）都作为一个卡；`doesn't` 不再误判 `o-e` 魔法 e。元音/辅音卡片和实际音素类型不匹配时标为静音，避免把 `/t/` 贴到 `e` 上。单词按钮的 Azure 单词语音改为 IPA SSML（`word_ipa`），减少孤立单词的句末重音。
- 录音测评：单词卡只显示一个分数，录音保留并可在分数旁点击回放；低于 70 分播放警示音，70 分及以上播放正确提示音。
- 测评提示音采用组合方案：高分（≥70）用试听页 **11 号美音语音 “Great!”**；低分（<70）用试听页 **1 号木琴的低分音**（G4→C4 下行）。`static/audio/assess-high.wav` / `assess-low.wav` 分别是这两段音频。浏览器只播放一份 HTML audio；Web Audio 只作后备。
- Android 壳 1.16 起通过 `FamilyFeedback.playAssessmentTone()` 用原生 `MediaPlayer` 播放 APK 内置的 `assets/assess_high.wav` / `assets/assess_low.wav`，走 `USAGE_ALARM` / `STREAM_ALARM` 音轨；壳内只播放原生音频，不叠加网页提示音。闹钟音量为 0 时回退到网页 WAV。
- 单词测评每日额度 `ASSESSMENT_DAILY_REQUEST_LIMIT` 默认 100 次（`.env` 和 `.env.example` 同步为 100）。
- 单词发音的语调问题：Azure 和 CosyVoice 对孤立单词都可能加句末/焦点音高重音；当前统一用 Azure Aria/Sonia。单词卡、查词、句子和全文都已切到 Azure，测评提示音仍是本地 WAV，不经过 Azure。

### 运行与验证

```bash
cd /Users/shazhengzhong/Downloads/diary-pronunciation-coach
source .venv/bin/activate
python manage.py test
```

- 目前测试数：254 个，全部通过。
- 音节切分依赖系统 `ffmpeg`（当前已安装在 `/opt/homebrew/bin/ffmpeg`）；缺失时自动回退 CMU SSML。
- HTTP 开发服务：`python manage.py runserver 0.0.0.0:8000`
- HTTPS 局域网服务：`.venv/bin/python manage.py runserver_plus 0.0.0.0:8443 --cert-file var/certs/lan-cert.pem --key-file var/certs/lan-key.pem`
- 家庭手机访问地址：`https://192.168.5.2:8443/`（Mac 当前 IP；证书同时覆盖 .2 和 .4）
- Android WebView 壳 APK：`static/family-diary-1.18.apk`（版本 1.18，versionCode 19；内置地址 `https://192.168.5.2:8443/`；WebView 内允许 `.2` 和 `.4` 同主机跳转，其余链接才交给系统浏览器；高分用 11 号美音 “Great!”，低分用 1 号木琴下行音）。最新下载副本：`static/family-diary.apk`；旧版 `1.8`–`1.17` 仍保留。

### 文档提醒

`README.md` 和 `FEATURE_LEDGER.md` 里仍有旧的火山引擎 / 拼读功能描述，部分内容已过时。以本文件、当前代码和 `.env` 配置为准；不要只根据旧 README 推断现状。

## GitHub 备份

- GitHub 仓库：`https://github.com/shazhengzhong/my-Mac`
- 这个仓库**根目录是另一个项目**（物流打印软件）；英语项目只放在子目录：
  `english-speaking-practice/`
- 本地镜像：`~/my-Mac`（不是主要开发目录；主要开发目录仍是本项目文件夹）
- 同步脚本：`scripts/sync_github.sh`
- 用户选择的是「任务完成后提交」，不装后台定时器。**完成一个代码改动并验证通过后**，运行：
  ```bash
  ./scripts/sync_github.sh "说明这次改了什么"
  ```
- 脚本会先拉取远端、同步到镜像子目录、检查敏感/超大文件，再提交并推送。
- 不要用 `git push` 从本项目根目录直接推；它没有配置 remote。
- 不要覆盖或强推 `my-Mac` 的 `main`；仓库根目录的物流项目必须保留。
- 该仓库是公开仓库。`.env`、数据库、家庭录音、签名文件、Android 工具链、APK、测试音频都不能进入仓库；不要削弱 `scripts/sync_github.sh` 和 `.gitignore` 的排除规则。
- 纯问答、讨论和预览不提交；只有代码/资源改动并验证通过后才同步。

## 工作约定

1. **先理解需求，再改代码。** 用户明确要求先讨论时，先给方案和影响范围，得到确认后才执行。
2. **不要擅自增加功能。** 不做用户没有要求的新功能、新入口、自动恢复、自动提醒、额外页面等。
3. **不要擅自注册、购买、充值或开通付费服务。** 不引出国际信用卡方案；国内账号/支付优先。
4. **API Key / 密码 / 私密音色 ID 只放 `.env`。** 不要询问、打印、提交或在聊天中展示真实密钥；需要用户填写时，指导用户自己编辑 `.env`。
5. **隐私优先。** 日记、录音、翻译和音标仅本人可见；管理员也看不到成员内容。不要把家庭数据发到外部服务，除非是现有功能明确需要的提供商。
6. **改完要验证。** 跑测试；涉及页面就检查桌面和手机尺寸；涉及 Android 就重新打包并核对版本/名称/图标。
7. **UI 偏好：** 用户不喜欢深青绿和米色底；喜欢干净的白底、简洁的彩色点缀、小按钮和紧凑间距。改版先遵守这个方向。
8. **图标：** 当前选择是方案 08；要换图标先给预览，不要直接覆盖生产图标。

## 用户以后可以这样开场

```text
继续「英语口语练习」项目：
/Users/shazhengzhong/Downloads/diary-pronunciation-coach

先读 CLAUDE.md，检查当前代码状态。
这次我想改：……
验收标准：……

先告诉我方案和会改哪些文件，不要直接改代码。
```

如果要沿用上次对话，在同一目录运行 `claude --continue`；要重新开始新会话也可以，直接复制上面的开场白即可。新会话不需要重复项目历史，先让 Claude 读这个文件和代码。

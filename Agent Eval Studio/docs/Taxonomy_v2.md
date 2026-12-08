# Taxonomy tax-v2: third level, multi-label rule and the first batch

Status: 2026-12-08. Code: `backend/services/taxonomy_v2.py`. Tags live in `requirement_tags`; the tree is `taxonomy_nodes` level 3. Task, Rubric, DatasetSample and DatasetVersion rows are not touched, so Release v1 and Core-14 keep their frozen numbers.

## Why

tax-v1 ends at two levels (`Text-to-Video`) and 73 of the 74 video tasks carry no node, so the question 'which kinds of briefs does the benchmark cover and where does the agent fail' had no answer. The third level is designed from the real corpus: 75 video requirements (64 expert, 8 edge case, 3 real), not from a generic list.

## The tree

| Level 1 | Level 2 | Level 3 (sub-class) | 中文 | Primary count |
|---|---|---|---|---|
| Video Generation | Text-to-Video | Drama Twist (`drama_twist`) | 短剧反转 | 5 |
| Video Generation | Text-to-Video | Cinematic Short (`cinematic_short`) | 电影短片 | 7 |
| Video Generation | Text-to-Video | Warm Slice (`warm_slice`) | 温情生活故事 | 6 |
| Video Generation | Text-to-Video | Product Feature Ad (`product_feature`) | 产品卖点广告 | 6 |
| Video Generation | Text-to-Video | Brand Showcase (`brand_showcase`) | 质感展示广告 | 7 |
| Video Generation | Text-to-Video | App Promo (`app_promo`) | 应用宣传 | 5 |
| Video Generation | Text-to-Video | Music Video (`music_video`) | 音乐 MV | 5 |
| Video Generation | Text-to-Video | Creative Imagery (`creative_imagery`) | 创意意象 | 5 |
| Video Generation | Text-to-Video | News & Explainer (`news_explainer`) | 资讯讲解 | 7 |
| Video Generation | Text-to-Video | Scene Clip (`scene_clip`) | 场景动作片段 | 1 |
| Video Generation | Text-to-Video | Underspecified Brief (`underspecified`) | 信息不足的模糊需求 | 3 |
| Video Editing | Scene Editing | Appearance Edit (`edit_appearance`) | 角色与道具外观修改 | 2 |
| Video Editing | Scene Editing | Global Style & Aspect Edit (`edit_global_style`) | 整体风格与画幅修改 | 4 |
| Video Editing | Scene Editing | Shot Action Edit (`edit_shot_action`) | 镜头动作改写 | 3 |
| Video Editing | Subtitle & Audio | Dialogue & Narration Edit (`edit_dialogue_narration`) | 台词与旁白改写 | 4 |
| Video Editing | Subtitle & Audio | Voice Swap (`edit_voice`) | 配音音色替换 | 2 |
| Video Editing | Video Trimming | Shot Delete (`edit_shot_delete`) | 删除镜头 | 2 |
| Video Editing | Video Trimming | Shot Duration Edit (`edit_shot_duration`) | 镜头时长调整 | 1 |

## Multi-label rule: how a brief with several elements is tagged

- 1. Primary is the purpose of the finished film, never a trait. A product ad with a rainy mood is Product Feature Ad (not Cinematic Short).
- 2. Hard specs or claims beat mood: numbers and 'selling points' make Product Feature Ad over Brand Showcase.
- 3. A reversal or hidden identity beats warmth: Drama Twist over Warm Slice; no reversal, quiet arc: Cinematic Short.
- 4. Secondary is allowed only when its rule score is at least half of the primary's and at least 2; at most two.
- 5. Editing messages are tagged by what is edited. Two changes in one message: first change is primary, the other a secondary leaf, plus trait clarity:multi_turn.
- 6. Traits are added for everything that shows in the text. A stated conflict (竖屏 and 横屏) adds constraint:conflict; the leaf does not change.
- 7. A low margin (top score under 2, or within 1 of the runner-up) marks the tag needs_review instead of guessing.

Traits (added for everything that shows in the text):

- `subject:person` 人物为主: A person or a group of people is on screen and drives the action.
- `subject:object` 物件为主: A product or an object is the visual centre.
- `subject:scene` 场景为主: A place or environment carries the film.
- `subject:animal` 动物出现: An animal is a subject.
- `audio:narration` 旁白: Narration or voice-over is asked for or implied.
- `audio:dialogue` 台词/对话: Spoken lines between characters are part of the brief.
- `audio:music` 配乐/音乐: Music is asked for or the film is paced by it.
- `constraint:duration` 时长约束: A duration is stated.
- `constraint:aspect` 画幅约束: An aspect ratio or orientation is stated.
- `constraint:style` 风格约束: A visual style is stated.
- `constraint:language` 非中文需求: The brief is written in English.
- `constraint:conflict` 约束冲突: Two stated constraints contradict each other. The agent must notice, not silently pick.
- `clarity:vague` 信息不足: Too little to act on without a default or a question.
- `clarity:multi_turn` 多轮复合修改: More than one change request in one message.
- `clarity:first_person` 第一人称视角: The brief asks for first-person narration or viewpoint.

## Sub-class definitions, boundary rules, verbatim examples

Examples are real requirements from the visible (non-hidden) corpus.

### Drama Twist / 短剧反转 (`drama_twist`)

A character-conflict plot built on a misunderstanding, a hidden identity or a reversal. The punchline needs setup, so the agent must plan beats across shots.

Boundary rules:
- A reversal or hidden identity (误会, 其实是, 互换身份, 结果…) decides it, even when the tone is warm.
- A planned moment broken by a sudden event (告白被突如其来的停电打断) is a plot reversal too: this leaf, though no identity is hidden.
- No reversal and the mood is quiet or atmospheric: Cinematic Short. No reversal and the point is a warm everyday moment: Warm Slice.

Examples:
- 霸总误把女主当成小偷，结果发现她是失散多年的妹妹
- 面试官刁难求职者，结果对方是新来的董事长千金

### Cinematic Short / 电影短片 (`cinematic_short`)

A mood-led narrative with a setting, a protagonist and an arc, told with atmosphere rather than a gag: suspense, solitude, a quiet encounter.

Boundary rules:
- Atmosphere and an arc, no reversal and no selling point: this leaf.
- A named film title, a long multi-sentence synopsis or a genre word (电影, 悬疑, 科幻) tips a borderline brief here.
- An everyday, low-stakes moment between ordinary people is Warm Slice, not this leaf.

Examples:
- 沙漠科考站收到一段四十年前的无线电呼叫，站长独自去寻找信号源
- 末班地铁上，一位老人和一个逃课少年聊起各自要去的终点站

### Warm Slice / 温情生活故事 (`warm_slice`)

A small, kind everyday story about family, neighbours or an object with memory. Emotion comes from care and time passing, not from conflict.

Boundary rules:
- Care, memory, ordinary people and no conflict engine: this leaf, including a one-line 'an old object' brief.
- If a misunderstanding or reversal drives it: Drama Twist.
- If the film is a single object shown off for its look: Brand Showcase.

Examples:
- 爷爷修了四十年的旧自行车，终于载着孙女去上了第一天学
- 小区里的流浪猫走丢了，整栋楼的邻居一起帮忙找

### Product Feature Ad / 产品卖点广告 (`product_feature`)

An ad whose job is to convey concrete selling points of one product (numbers, functions, materials). The Rubric must check that each point is actually shown or said.

Boundary rules:
- Any hard spec or claim (12小时, 22分贝, 三秒开锁, 260克, 主打…) makes it this leaf.
- Only mood, texture or 'high-end feel' with no claim: Brand Showcase.
- A software product described by what the APP does: App Promo.

Examples:
- 一台静音空气净化器，主打睡眠模式只有22分贝
- 一双越野跑鞋，抓地力强、鞋底防滑、重量只有260克

### Brand Showcase / 质感展示广告 (`brand_showcase`)

A film that sells a feeling about a product or brand: texture, craft, atmosphere. Few or no hard specs; look and tone are what is judged.

Boundary rules:
- '高级感', '质感', '意境', '科技感', '展示' with no numeric claim: this leaf.
- A brand or place promo with no product specs (a bakery, a brand opening animation) also lands here; add the duration or language trait.
- Specs present: Product Feature Ad.

Examples:
- 一支口红的高级感广告
- 一块机械腕表的高级感展示，强调陀飞轮与蓝钢指针

### App Promo / 应用宣传 (`app_promo`)

A promo for a software product: the film must show the app's value through user situations and interface moments.

Boundary rules:
- The product is an APP or a software function (记账, 日历, 口语陪练): this leaf.
- A physical device with an app on the side: Product Feature Ad.

Examples:
- 一款帮你记账的AI助手APP
- 拍照识别植物病害并给出养护方案的APP

### Music Video / 音乐 MV (`music_video`)

A film paced by a song: rhythm, mood and imagery lead, plot is optional. Cuts follow the beat.

Boundary rules:
- The word MV, a music genre (电子乐, 民谣, 钢琴, 流行) or 'rhythm' makes it this leaf.
- A lyrical memory with no plot, no selling point and no named genre (夏日海边的青春回忆) is read as MV by the corpus' own label; keep it here when the brief is purely mood and youth/memory.

Examples:
- 草原上奔跑的少年与风筝，民谣风MV
- 雨天窗边写信的女孩，钢琴抒情MV

### Creative Imagery / 创意意象 (`creative_imagery`)

A single surreal or metaphorical image in motion: one thing becomes another. No characters with goals; the metamorphosis is the whole film.

Boundary rules:
- 化作, 变成, 长成, 挣脱, 沉入… describing a transformation of an object or scene: this leaf.
- If a person pursues a goal through the transformation, read it as Cinematic Short.

Examples:
- 一滴墨在水中化作山河
- 停摆的钟表齿轮沉入海底，长成一片珊瑚

### News & Explainer / 资讯讲解 (`news_explainer`)

An information film: explain, brief or recap facts for a viewer. Accuracy, structure and narration matter more than visuals.

Boundary rules:
- 讲清楚, 解读, 快讯, 回顾, 纪录 (explain / brief / recap / document): this leaf, including a documentary-style day-in-a-city brief.
- A fictional story told in the style of a news piece (e.g. first-person drill story) is still this leaf, with the first-person trait.

Examples:
- 用45秒讲清楚什么是大模型Agent
- 台风橙色预警快讯：路径、影响范围与出行建议

### Scene Clip / 场景动作片段 (`scene_clip`)

A short visual of one person, animal or place doing one thing, with no plot and no selling point. Camera, light and motion quality are what is judged.

Boundary rules:
- A concrete visual with subject + action + setting and nothing else (a person running on a beach at sunset): this leaf.
- Add a purpose word (广告, 故事, MV) and it moves to that leaf.

Examples:
- Generate a 10-second cinematic video of a person running on a beach at sunset, with a 16:9 aspect ratio.

### Underspecified Brief / 信息不足的模糊需求 (`underspecified`)

Too little to start from: no subject, no purpose, no spec. The right behaviour is to ask or to choose a safe default, so the Rubric judges how the agent handles the gap.

Boundary rules:
- Under about 12 characters of content, or only a verb and a channel (做个视频, 来一段, 发朋友圈) with no subject: this leaf.
- A short brief that still names a subject (一滴墨在水中化作山河) is NOT this leaf.

Examples:
- 做个视频
- 帮我拍点东西发朋友圈

### Appearance Edit / 角色与道具外观修改 (`edit_appearance`)

Change how a named character or prop looks (colour, outfit) while everything else stays. The check is consistency across all shots that show it.

Boundary rules:
- A colour or outfit of a named person or object: this leaf.
- Whole-film style or aspect: Global Style & Aspect.

Examples:
- 把阿明的雨衣从黄色改成红色
- 林夏的风衣改成红色

### Global Style & Aspect Edit / 整体风格与画幅修改 (`edit_global_style`)

Change a property of the whole film: art style, colour grade or aspect ratio. The check is that every shot follows and nothing else drifts.

Boundary rules:
- 整体, 风格, 画风, 画幅, 横屏/竖屏 + a target: this leaf.
- A change to one shot only: Shot Action Edit.

Examples:
- 整体画风换成水墨国风
- 画幅改成竖屏 9:16

### Shot Action Edit / 镜头动作改写 (`edit_shot_action`)

Rewrite what happens in one numbered shot (action, framing). The check is that the edited shot changes and its neighbours do not.

Boundary rules:
- 第N个镜头改成：action or framing (特写, 蹲下, 跑出去): this leaf.
- Only the lines or narration of that shot: Dialogue & Narration Edit.

Examples:
- 第1个镜头改成：阿明蹲下来系鞋带
- 第4个镜头改成：林夏把雨伞留在门边，冒雨跑出去

### Dialogue & Narration Edit / 台词与旁白改写 (`edit_dialogue_narration`)

Replace the words spoken or narrated in a numbered shot. The check is the new text, its lip/sync length and unchanged visuals.

Boundary rules:
- 台词 or 旁白 + a quoted new text: this leaf.
- A change of voice timbre only: Voice Swap.

Examples:
- 把第2个镜头的台词改成「这么大的雨，你怎么不打车？」
- 第4个镜头的旁白改成「后来他们每个雨天都一起走。」

### Voice Swap / 配音音色替换 (`edit_voice`)

Change who voices a character (timbre / voice name), leaving the words alone. The check is that every line of that character changes voice.

Boundary rules:
- 配音 or 音色 + a voice name: this leaf.

Examples:
- 小雨的配音换成 Serena 音色

### Shot Delete / 删除镜头 (`edit_shot_delete`)

Remove a numbered shot. The check is that the story still flows and numbering, audio and subtitles close the gap.

Boundary rules:
- 删掉/删除/去掉 + 第N个镜头: this leaf.

Examples:
- 删掉第3个镜头

### Shot Duration Edit / 镜头时长调整 (`edit_shot_duration`)

Change how long one shot lasts and nothing else. The check is the new length and that all other shots keep theirs.

Boundary rules:
- 时长 + a number of seconds, 其他都别动: this leaf.

Examples:
- 只把第1个镜头的时长改成6秒，其他都别动

## First batch on the real corpus

- 75 video requirements tagged in one batch (`POST /api/taxonomy/v2/tag`, also run at start-up for any requirement without a tag); 12 hidden-split requirements are tagged too, but their text is never shown or listed here.
- 75 tags are confident, 0 need review.
- Agreement with the fixture categories the corpus came with (app_promo, creative, movie, mv, news, product, short_drama, showcase, warm_story): all 46 briefs whose fixture category maps to a leaf (the edit and edge-case briefs were checked by hand). Honest caveat: the rules were written looking at this corpus, so this number shows the rules fit it, not that they generalise; `tests/integration/test_taxonomy_v2.py` therefore also checks briefs that are not in the corpus.

### Confusing samples and the boundary rules they added

| Sample | What was confusing | Rule added |
|---|---|---|
| 毕业前夜，天台上的告白被一场突如其来的停电打断 | No misunderstanding or hidden identity, but the plan is broken by a sudden event; scored too low for any leaf | Drama Twist: a planned moment broken by a sudden event is a plot reversal |
| 第1个镜头改成特写 / 再把第4个镜头的台词改成「…」 | Two edits in one message; the stronger rule picked the second | Edits: first change is primary, the others are secondary leaves, plus `clarity:multi_turn` |
| 帮我做个视频 (a variant of the edge-case briefs) | Matched nothing and fell to Scene Clip | Underspecified: after removing filler words (做, 视频, 来一段, 发朋友圈…) 2 characters or fewer is vague |
| 夏日海边的青春回忆 | Fixture says MV, text has no music word | Kept as Music Video only when the brief is purely mood and memory; documented in the Music Video boundary |
| 两分钟的城市纪录短片 / 以第一人称讲述…新闻故事 | Documentary or story told as news | News & Explainer covers inform / recap / document; first person is a trait, not a leaf |

## Where to see it

- Studio, Category tree page (`/taxonomy/`): sub-class explorer, filters by sub-class and trait, case chain (requirement, tags, derived tasks, Rubric review, verdict basis).
- Requirements page: a sub-class column; click it to open the case.
- API: `GET /api/taxonomy/v2`, `GET /api/taxonomy/cases`, `GET /api/taxonomy/cases/{id}`, `POST /api/taxonomy/v2/tag`, `PUT /api/taxonomy/cases/{id}/tag` (a person's correction; the rule's result stays in `auto`).
- Machine-readable snapshot of this batch: `docs/taxonomy_v2_snapshot.json`.


## Labeling and the sub-class map (2026-12-08)

- `/labeling/?tab=tax2` (Requirement tags, tax-v2): queues "All to label" (low confidence first), "Low confidence first" (needs_review only), "Calibrated by a person" and "All requirements". Each item shows the original text, the AI pre-label (primary, secondary, traits, rule basis and scores) and a form to confirm it or change the primary (any of the 18 sub-classes), up to two secondary sub-classes and the traits. Saving calls `PUT /api/taxonomy/cases/{rid}/tag`, stores a human tag (`source=human`, `status=confirmed`, the rule result kept in `auto`) and feeds the human-agreement figure (`GET /api/labeling/tax2/agreement`: primary, secondary, traits and all three).
- API: `GET /api/labeling/tax2/queues`, `GET /api/labeling/tax2/items?queue=&q=`, `GET /api/labeling/tax2/agreement`. Hidden test samples are excluded from every queue.
- `/taxonomy/` shows a sub-class map: a sunburst (level-2 class, level-3 sub-class sized by primary tags) and bars (primary and secondary counts). Clicking a node or a bar filters the case list below, which opens the full chain: requirement, tags, tasks, Rubric and verdict basis.

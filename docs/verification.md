# 端到端验证报告（本地实跑）

- 验证时间：2026-12-11 20:12–20:17（本地 Windows）
- 解释器：`/d/user/study/Python/python/python.exe`（Python 3.13.7）
- 运行前置：`export HF_HUB_OFFLINE=1`；`unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy`
- 密钥：由 `.streamlit/secrets.toml` 经 `tomllib` 读入并注入 `os.environ`，未打印任何密钥字符
- 边界遵守：未修改任何 `.py`、未改 `secrets.toml`、未做 git 操作；仅新增本文件

## 一、总览

| # | 验证项 | 结论 | 关键证据 |
|---|---|---|---|
| 1 | 静态检查 `compileall` | PASS | exit=0（app/core/scripts/tests/streamlit_app.py） |
| 1 | 单元测试 `pytest -q` | PASS | `6 passed, 1 warning in 0.06s`（warning 来自 anyio 插件，非项目代码） |
| 2 | 数据就绪 | PASS | 10 政策 / 89 条款 / 154 实体 / 378 关系 / 59 待遇；向量集合 89 条 |
| 3 | 检索（5 题含拒答） | PASS（有质量隐患） | 4 题命中正确政策，1 题应拒答已拒答；见第三节 |
| 4 | 规则引擎 | PASS | 镇卫生院 800 元 → 报销 420 / 自付 380；县级 1500 元 → 650 / 850 |
| 5 | 生成（GLM） | PASS | 3/3 有内容、含条款引用；首字 2.24–12.75s，总耗时 6.15–14.02s |
| 6 | 服务可用性（8602） | PASS | `/_stcore/health` 第 1 次即 `ok`(200)；首页 200（6602 B）；停服后端口已释放 |

**结论：可以交付演示。** 主流程（检索→规则→生成→引用→拒答→UI 渲染）全部跑通，未出现空回答或崩溃。交付前建议顺手修 BUG-1（儿童起付线减半的分段起点），并在演示话术里避开 `低保申请材料` 这类跨政策材料题。

## 二、数据就绪明细

| 指标 | 数值 |
|---|---|
| policies | 10 |
| clauses | 89 |
| entities | 154 |
| relations | 378 |
| benefits（待遇条数） | 59 |
| clause_entities（条款-实体） | 289 |
| 向量库 collection `policy_clauses` | 89（与条款数一致，无缺漏） |

实体类型分布：`clause 89 / event 14 / agency 12 / population 11 / material 11 / policy 10 / facility 7`
关系类型分布：`covers_event 106 / has_clause 89 / applies_to 79 / handled_by 67 / requires 29 / at_facility 8`

> `bootstrap.ensure_ready()` 返回 `{'graph_built': False, 'index_built': False}`，说明本地图谱与索引已就绪、未触发重建。

## 三、检索验证（hybrid_graph，FINAL_TOP_K=5）

| 问题 | intent | top1 条款 | top1 距离 | 拒答 | 说明 |
|---|---|---|---|---|---|
| 低保户在镇卫生院住院花了800块钱能报多少 | amount | 01_医保政策.txt · 三、住院报销比例 | 0.2543 | 否 | 正确，bm25=35.94 |
| 低保怎么申请，要带什么材料 | material | 10_医疗救助.txt · 七、申请所需材料 | 0.4188 | 否 | **政策串味**：正确政策 `03_低保政策` 仅排第 3、4、5 |
| 80岁以上老人能领多少高龄津贴 | amount | 08_高龄津贴.txt · 八、注意事项 | 0.2958 | 否 | top1 无金额，`三、发放标准` 排第 4（仍在 top5 内） |
| 种粮补贴怎么申领 | general | 05_种地补贴.txt · 七、办理流程 | 0.2980 | 否 | 正确 |
| 今天天气怎么样 | general | —（无有效命中，bm25=0） | 0.6851 | **是** | 领域信号判定生效，`REFUSAL_TEXT` 正确输出 |

拒答阈值口径：`best_distance=0.6851 > SIMILARITY_THRESHOLD(0.52)` 且 bm25=0 → 拒绝。真实政策问题距离均 ≤0.42，拒答与召回区间分离良好。

## 四、规则引擎验证

| 输入 | 机构 | 账单 | 起付线 | 分段 | 报销 | 自付 |
|---|---|---|---|---|---|---|
| 低保户在镇卫生院住院花了800元能报多少 | 乡镇卫生院 | 800 | 200 | 201-800 元 × 70% = 420 | **420** | **380** |
| 在县级医院住院花了1500元能报销多少 | 县级医院 | 1500 | 500 | 501-1500 元 × 65% = 650 | **650** | **850** |
| 14岁儿童在乡镇卫生院住院花800元 | 乡镇卫生院 | 800 | 100（减半） | 202-800 元 × 70% = 419.3 | 419.3 | 380.7 |

前两行与条款口径完全一致（PASS）。第三行暴露逻辑缺陷，见 BUG-1。

## 五、生成验证（provider=glm，model=glm-4-flash-250414）

| 问题 | 首字延迟 | 总耗时 | 长度 | 条款引用 | 空回答 |
|---|---|---|---|---|---|
| 低保户在镇卫生院住院花了800元能报销多少 | 12.75s | 14.02s | 110 字 | 有（01_医保政策.txt · 三、住院报销比例） | 无 |
| 80岁以上老人每月能领多少高龄津贴 | 4.79s | 6.80s | 88 字 | 有（08_高龄津贴.txt · 三、发放标准） | 无 |
| 低保申请需要准备哪些材料 | 2.24s | 6.15s | 206 字 | 有（10_医疗救助.txt · 七、申请所需材料） | 无 |

- 首条 12.75s 偏高：同一进程内首次提问需加载 bge-small 编码模型（检索阶段 16.98s，其中模型加载约 17s），UI 由 `warm_up()` 的 spinner 覆盖；第 2、3 条检索仅 0.08s。
- 未触发 429/1305，降级链（`ZHIPU_FALLBACKS` 依次重试）本轮未被实际触发，仅代码路径存在，未验证到实际降级行为。
- 第 3 条回答内容为「医疗救助」材料清单（特困供养证、低保证明等），并非低保自有材料 —— 检索串味直接传导到答案，见 BUG-2。

## 六、服务可用性（端口 8602）

| 检查 | 结果 |
|---|---|
| 启动前端口占用 | 8602 free |
| `streamlit run streamlit_app.py --server.port 8602 --server.headless true` | 正常启动，`Uvicorn server started on 127.0.0.1:8602`，无异常栈 |
| 轮询 `/_stcore/health`（12 次上限 / 间隔 2s） | 第 1 次即 `http_code=200 body=ok` |
| 首页 `GET /` | HTTP 200，6602 字节，7ms |
| 停服后端口 | `no listener on 860x`，health 探测 `code=000`（连接拒绝）→ 无遗留后台服务 |

补充：用 `streamlit.testing.v1.AppTest` 做无头真实渲染（等价浏览器首屏 + 交互）：

| 检查 | 结果 |
|---|---|
| 首屏渲染 | 18.5s，`exceptions=0`，标题「政策问答助手」，引擎显示 `glm（GLM）`，5 个快捷按钮 |
| 输入「低保户在镇卫生院住院花800元能报多少」 | 7.5s，`exceptions=0`，先输出规则计算块（合计可报销 420 元）再输出 GLM 结论并带引用 |
| 输入「今天天气怎么样」 | 0.1s，走拒答分支，输出「当前政策文件中没有找到…」+ 免责声明 |

## 七、发现的问题（按严重度）

| 编号 | 严重度 | 问题 | 位置 | 影响 |
|---|---|---|---|---|
| BUG-1 | 中 | 儿童/中医减免起付线后，第一档分段起点仍取 `bracket_min`(201)，未随减免后的起付线下降 | `core/rules.py:compute`（`start = deductible if r["min"] <= deductible + 1 else r["min"]`） | 14 岁儿童 800 元算出 419.3 元，反而**低于**成人 420 元，逻辑自相矛盾 |
| BUG-2 | 中 | 材料类问题缺政策主题硬约束：`WEIGHT_INTENT`(material) 叠加 BM25 让跨政策材料条款压过本政策 | `core/retrieve.py:retrieve` 打分融合段 | 「低保申请要带什么材料」top1 命中医疗救助，答案给错材料清单 |
| ISSUE-3 | 低 | 金额类问题 top1 可能落在「注意事项」等无数字条款（`三、发放标准` 仅第 4） | 同上 | 依赖 top5 上下文才不出错；若只展示 top1（图谱面板用 top1）会偏差 |
| ISSUE-4 | 低 | 拒答时「您是不是想问」取自无关 top 结果，出现「停发与动态管理怎么规定的？」 | `core/generate.py:suggestions` | 拒答体验割裂 |
| ISSUE-5 | 低 | `retrieve()` 返回的 `best_distance` 是 top5 内最小距离，与 `results[0].distance` 不同口径 | `core/retrieve.py` 返回值 | 报告/评测易被误读为 top1 距离 |

以上均未修改代码（本次验证为只读）。BUG-1 为确定性算术偏差，建议交付前修；BUG-2 属检索策略调参，可在演示时明确说明边界或后续加「政策主题硬过滤」。

## 八、复现命令

```bash
cd "C:/Users/zly/Desktop/workbuddy/日常/policy-qa-kg"
export HF_HUB_OFFLINE=1
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY http_proxy https_proxy all_proxy
/d/user/study/Python/python/python.exe -m compileall -q app core scripts tests streamlit_app.py
/d/user/study/Python/python/python.exe -m pytest -q
/d/user/study/Python/python/python.exe -m streamlit run streamlit_app.py --server.port 8602 --server.headless true
curl -s http://127.0.0.1:8602/_stcore/health   # 期望 ok
```

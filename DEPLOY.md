# 部署指南（DEPLOY.md）

本项目是 Streamlit 单页应用，入口 `streamlit_app.py`（内部 `runpy` 拉起 `app/main.py`）。
首次启动会在容器内自动完成两件事：下载 embedding 模型 `BAAI/bge-small-zh-v1.5`（约 95MB）+ 重建知识图谱与向量索引（`core/bootstrap.py`），因此**首次打开会出现「首次启动：正在准备政策知识库…」转圈，实测 1–3 分钟**，属正常现象。

## 0. 密钥与配置约定

- 密钥**只**通过环境变量或平台 Secrets 注入，代码里只引用变量名，不硬编码。
- 本地开发：`.streamlit/secrets.toml`（已 gitignore，不会进仓库）。
- 云端：平台 Secrets 面板，键名与 `.streamlit/secrets.toml.example` 一致。

| 键名 | 必填 | 取值 | 作用 |
|---|---|---|---|
| `LLM_PROVIDER` | 建议 | `glm` / `local` / `deepseek` / `none` / `auto` | 回答引擎；不填=`auto`，按 glm→deepseek→local→none 取第一个可用 |
| `ZHIPU_API_KEY` | 用 glm 时必填 | `glm` 的 key | 智谱 GLM 免费接口（https://open.bigmodel.cn 注册，不绑卡） |
| `ZHIPU_MODEL` | 可选 | 默认 `glm-4-flash-250414` | 主型号；限流时自动降级到 `glm-4-flash` / `glm-4.7-flash` |
| `DEEPSEEK_API_KEY` | 可选 | DeepSeek key | `LLM_PROVIDER=deepseek` 时使用 |
| `LOCAL_MODEL` | 可选 | 默认 `Qwen/Qwen2.5-1.5B-Instruct` | `LLM_PROVIDER=local`，首次会下 3GB 级别模型 |

**没有 Secrets 也能跑**：`st.secrets` 缺失被 try/except 吞掉 → provider 退化为 `none` → 抽取式模板回答（只摘录条款原文 + 规则引擎算金额，不编造）。已实测：引擎标识显示 `none（模板抽取）`，提问「低保户在镇卫生院住院花800能报多少」正常返回「起付线 200 元，201-800 元按 70%，合计报销 420 元」。

---

## 1. 上线路径对比

| 路径 | 结论 | 是否需要人工 | 密钥处理 |
|---|---|---|---|
| A. Streamlit Community Cloud | **可行，推荐作为正式版** | 需要（GitHub 授权 + 网页点几下） | 填平台 Secrets 面板，不进仓库 |
| B. WorkBuddy「发布为应用」 | **可行，已实测发布成功**（现线上为模板模式，未注入 key） | 不需要 | 只能靠部署目录里的 secrets.toml 或启动命令内联，**存在密钥外流风险，不建议** |

实测线上地址（路径 B，当前 `none` 模式）：
`https://policy-qa-kg.app.workbuddy.host/?sharecode=53UPYUPAF3`

---

## 2. 路径 A：Streamlit Community Cloud（正式上线首选）

1. 确认代码已在 GitHub（当前 `anteIope/policy-qa-kg`，分支 `main`，最新提交 `42bcc2f`）。**确认 `git ls-files .streamlit` 只有 `secrets.toml.example`，没有 `secrets.toml`。**
2. 打开 https://share.streamlit.io → `Sign in with GitHub` → 授权（若仓库为 private，需在授权页勾选该仓库）。
3. `Create app` → `Deploy a public app from GitHub`：
   - Repository：`anteIope/policy-qa-kg`
   - Branch：`main`
   - **Main file path：`streamlit_app.py`**（不是 `app/main.py`；`streamlit_app.py` 会自动把仓库根目录加进 `sys.path`，直接指 `app/main.py` 会 ImportError）
   - App URL：自定，如 `policy-qa-kg`
4. `Advanced settings` → Python version 选 **3.12**（3.13 上 torch/chromadb 轮子较少，易装失败）。
5. `Secrets` 粘贴（TOML 语法，**不要加引号外的空格错误**）：

```toml
LLM_PROVIDER = "glm"
ZHIPU_API_KEY = "你的智谱key"
ZHIPU_MODEL = "glm-4-flash-250414"
```

6. 点 `Deploy`。首次构建要装 torch 等依赖（数百 MB，5–15 分钟）+ 首次打开再等模型下载与索引构建（1–3 分钟）。
7. 若首次打开时模型下载卡住/报 `ConnectionError`：App 右上 `⋮` → `Settings` → `Secrets` 追加一行
   `HF_ENDPOINT = "https://hf-mirror.com"`，再 `Rerun`（该变量需要在进程启动时生效，改完最好 `Reboot app`）。
8. 改代码后：`Manage app` → `Reboot app` 清缓存（`@st.cache_resource` 会缓存已加载的模型与图谱）。

---

## 3. 路径 B：WorkBuddy「发布为应用」（已实测，可作演示链接）

技术前提已逐一验证：

- Streamlit 可以用 `--server.port ${PORT:-8501} --server.address=0.0.0.0 --server.headless=true` 起在单一端口上；
- 依赖可在沙箱内装成功（建议先装 CPU 版 torch，避免拉 CUDA 依赖，约省 2GB）；
- 反向代理下页面与接口请求正常，实测浏览器首屏、「正在准备政策知识库」结束、提问得到答案全链路 OK。

**坑 1：`$PORT` 不会被展开。** 写成 `--server.port $PORT` 时 `$PORT` 变空，Streamlit 会把下一个参数当端口值，报
`Invalid value for '--server.port': '--server.address' is not a valid integer`。
必须写成 `--server.port=${PORT:-8501}`。

**坑 2：密钥只能靠目录内的 `.streamlit/secrets.toml` 或启动命令内联。**
发布工具会把**整个项目目录**打包上传（只排除 `.git` / `node_modules` / 构建产物），所以从项目根目录发布会把本地 `secrets.toml` 里的真实 key 一起传上去；写进 `startCmd`（如 `ZHIPU_API_KEY=xxx streamlit run ...`）则等于把 key 落进发布配置。两者都属于「密钥暴露到非预期位置」，**不建议这么做**。因此：演示链接可以用模板模式；要真实 GLM 回答，请走路径 A。

可用参数（本次实际使用，模板模式，无密钥）：

```
language   = python
port       = 8501
installCmd = pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch && pip install --no-cache-dir -r requirements.txt
startCmd   = export HF_ENDPOINT=https://hf-mirror.com; streamlit run streamlit_app.py --server.address=0.0.0.0 --server.headless=true --server.port=${PORT:-8501} --server.enableCORS=false --server.enableXsrfProtection=false
```

> 沙箱存活期内模型与索引可以留在磁盘；沙箱回收后下次冷启动会重新下载 + 重建，不要以为「打开很慢」是坏了。
> 下线：同一个 `directory` 调 `unpublish`，或「设置—数据管理—应用」右侧菜单。

---

## 4. 常见失败点与处理

| 现象 | 原因 | 处理 |
|---|---|---|
| 首屏一直转「正在准备政策知识库…」 | 正在下载 95MB 模型 + 编码全部条款 | 等 1–3 分钟；仍不动则看是否 `HF` 被墙 |
| `ConnectionError` / `Max retries exceeded` 指向 huggingface.co | 国内网络 | 设 `HF_ENDPOINT=https://hf-mirror.com`；缓存好后可加 `HF_HUB_OFFLINE=1` |
| `ModuleNotFoundError: sentence_transformers` / `torch` | 依赖没装完（torch 体积大，易超时） | 重装依赖；Python 用 3.12；先装 CPU 版 torch 再装其余 |
| 构建被 kill / 502 | 内存不足（torch + chromadb + 模型常驻约 600–900MB），社区免费版约 1GB | 去掉 `requirements.txt` 里的 `transformers`（仅 local 后端需要）；或换更大内存环境 |
| 回答开头出现「429 / 1305 / 访问量过大」 | GLM 免费额度限流 | 已内置型号降级链（`ZHIPU_MODEL` → `glm-4-flash-250414` → `glm-4-flash` → `glm-4.7-flash`），稍等重试即可 |
| `Invalid value for '--server.port'` | `$PORT` 未展开 | 改成 `--server.port=${PORT:-8501}` |
| 页面空白、控制台无报错 | 反向代理不支持 WebSocket | 该托管不适用 Streamlit，换路径 A |
| 改了代码但页面没变 | `@st.cache_resource` / `@st.cache_data` 缓存 | `Reboot app` 或 `Rerun` |
| 每次重启都很慢 | 索引目录 `data/kg/index` 被 gitignore，容器每次重建 | 正常设计；如需提速可在部署环境挂持久盘并把该目录留在盘上 |

---

## 5. 已知行为（界面层，未改代码）

- `LLM_PROVIDER=none` 时，金额类问题的规则计算结果会显示两次（`app/main.py` 先输出 `calc.to_text()`，`generate.extractive_answer` 又拼了一次）。不影响正确性，仅观感重复；在有模型（glm）时不会出现。
- 知识图谱为轻量垂直图谱，拒答对「邻村/外地标准」这类地域越界问题仍会误答（已知局限，见 README 第八节）。

---

## 6. 上线上线前自检清单

```bash
git ls-files .streamlit          # 只应有 secrets.toml.example
git check-ignore -v .streamlit/secrets.toml   # 应命中 .gitignore
python -c "import ast;ast.parse(open('streamlit_app.py',encoding='utf-8').read())"
```

- [x] 入口文件 `streamlit_app.py` 位于仓库根目录
- [x] `requirements.txt` 可在干净环境安装（已在 Linux 沙箱实测，含 torch CPU）
- [x] `.streamlit/config.toml` 已提交（主题 + headless），不含密钥
- [x] 无 Secrets 时不崩，自动降级 `none`（已实测）
- [x] 政策原文与规则 CSV 已入库，索引/图谱留待启动时自举

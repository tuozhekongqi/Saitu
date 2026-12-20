# 赛途 Saitu

[![验证](https://github.com/tuozhekongqi/Saitu/actions/workflows/verify.yml/badge.svg)](https://github.com/tuozhekongqi/Saitu/actions/workflows/verify.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-37536b)](LICENSE)
[![Python 3.12 / 3.13](https://img.shields.io/badge/Python-3.12%20%7C%203.13-37536b)](#快速启动)

赛途是面向软件比赛的本地工作台。把赛事公告整理成可回查的规则，把项目构想转成能在本机运行的 Python 应用，再用多个账号核对权限和数据变化。

Local-first workbench for software competitions. Trace rules to their source, export a runnable Python and SQLite prototype, and test how it behaves across user sessions.

[快速启动](#快速启动) · [设备借用示例](docs/V22.md) · [多账号验收](docs/V23.md) · [开发任务](https://github.com/tuozhekongqi/Saitu/issues) · [参与贡献](CONTRIBUTING.md)

![赛途根据学生任务管理需求提取隐私字段、注册角色和本人读写范围](docs/images/workbench.png)

## 快速启动

使用 Python 3.12 或 3.13。下面的任务管理示例只用 Python 标准库，无需 API Key、Node.js 或 Docker。工作台启动后会定时访问已启用的公开赛事来源。

**Windows** 可以[下载源码 ZIP](https://github.com/tuozhekongqi/Saitu/archive/refs/heads/main.zip)，解压后双击 `启动赛途.cmd`。也可以在 PowerShell 运行下列命令。

```powershell
git clone https://github.com/tuozhekongqi/Saitu.git
cd Saitu
py -3.13 -X utf8 -m contest --open-browser
```

**macOS / Linux** 使用以下命令。

```bash
git clone https://github.com/tuozhekongqi/Saitu.git
cd Saitu
python3 -X utf8 -m contest --open-browser
```

打开 [127.0.0.1:4180](http://127.0.0.1:4180/)。端口占用时加 `--port 4181`，用 Ctrl+C 停止。运行数据默认保存在 `data/`。升级前先停服务并备份整个数据目录。

## 试做一个学生任务应用

1. 在「研发项目」点击「新建参赛项目」，保留「自由命题」，项目名称填「学生任务管理」。把下面这句话粘贴到「参赛构想」，点击「创建待审核项目」。

   > 任务包含标题（必填）、数量、手机号。注册角色为学生。学生可创建、查询自己的任务。

2. 在「业务设计」核对标题必填、手机号为隐私字段，学生的操作范围为本人。点击「下载研发组件包」，在空目录解压。
3. 在解压目录运行 `py -3.13 saitu_app.py` 或 `python3 saitu_app.py`，打开终端显示的地址，默认端口为 8181。
4. 注册演示账号 A，新建一条任务。查询结果应隐藏手机号。换账号 B 登录，查询结果应看不到 A 的任务。只使用虚构数据。

解压包中的 `business.json` 保存需求和权限，`openapi.json` 描述接口。想验证并发编辑，按[双窗口操作步骤](docs/V23.md)为学生增加编辑权限。想验证库存扣减和事务回滚，试试[设备借用系统](docs/V22.md)。

## 从赛事公告到提交前检查

| 工作 | 在哪里操作 | 核对什么 |
| --- | --- | --- |
| 选赛 | 赛事雷达 → 加入备赛 | 打开主办方原文，区分报名、交件和决赛日期 |
| 读规则 | 赛事资料 → 保存正文 | 对照原文行号修正资格、平台限制与材料要求 |
| 做原型 | 研发项目 → 调整业务设计 | 注册身份、记录归属、状态变化、隐私列和联动条件 |
| 验证 | 多文件研发 → 检查并预览合同 | 分开准备开发用例和最终保留用例，批准前核对镜像、预算与次数 |
| 交付 | 研发版本与证据 → 下载候选包进行总审 | 对照同一版本的运行证据、演示步骤和清单，按赛事要求自行投稿 |

## 可选环境

在仓库根目录创建虚拟环境。Windows 用 `py -3.13 -m venv .venv` 后运行 `.\.venv\Scripts\Activate.ps1`，macOS 或 Linux 用 `python3 -m venv .venv` 后运行 `source .venv/bin/activate`。

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -r requirements-office.txt
npm ci
npx playwright install chromium
python -m contest --data data --doctor
python -m contest --data data --port 4180
```

- PDF 和 Office 材料处理使用上述 Python 依赖。浏览器验收需要 Node.js 22 和 Chromium，Linux 请安装中文字体。
- 多文件候选执行需要 Docker 和已审核的本地镜像。可用 `SAITU_RUNNER_IMAGE` 指定含 `@sha256:` 摘要的镜像引用。不要在宿主机直接运行来源不明的候选代码。
- 模型功能会向配置的服务发送相关输入，可能计费。使用前在「模型接入」核对服务、模型和凭据。检查已有环境变量和本机 CLI 配置。

### 启动与预算

首次启动会从 [配置样例](examples/deepseek/) 初始化空目录。模板的项目默认上限为 1,000 USD，共用月度上限为 10,000 USD，未绑定项目的调研上限为 1,000 USD。**启用付费功能前，请先调低限额并核对单价。** 首次创建项目时可通过 API 的 `budget_limit` 指定项目额度，月度和调研限额见 `data/model-budget.json`。建议同时在服务商端设置消费限额。切勿提交密钥和本机数据。

## 开发与验证

```bash
python -m unittest discover -s tests -p "test_v23_*.py" -v
python scripts/scan_secrets.py
python scripts/check.py
```

最后一条执行完整本地回归，需要可选环境和空闲的回环端口 18080。结果写入 `output/verification/`。试改恢复测试使用固定动作和模拟回执。真实付费模型联调、平台投稿和生产部署另行验证。

[架构与源码入口](ARCHITECTURE.md) · [参与贡献](CONTRIBUTING.md) · [安全反馈](SECURITY.md) · [版本记录](CHANGELOG.md)

## 许可与来源

赛途以 [Apache-2.0](LICENSE) 发布。开发和测试过程中使用了 AI 编程工具。导出包带有赛途运行模块的 [来源声明](NOTICE) 和许可证。字体、图标和外部依赖见[第三方说明](THIRD_PARTY_NOTICES.md)。

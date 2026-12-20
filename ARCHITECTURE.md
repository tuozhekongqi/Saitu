# 赛途的工作流程

本地浏览器访问 [WorkbenchServer](contest/server.py)，后端使用 Python 和 SQLite。工作台自身的项目数据库与下载后独立运行的应用数据库相互分开。

| 从哪里开始读 | 做什么 | 可复现的检查 |
| --- | --- | --- |
| [公告读取](contest/sources.py) → [事实提取](contest/notice_facts.py) → [资料存储](contest/research.py) | 把日期、资格和材料关联到原文行，保留待核对状态 | [来源处理](tests/test_sources.py) |
| [项目存储](contest/store.py) → [需求分析](contest/intent_plan.py) → [业务规格](contest/business_spec.py) | 把构想转成字段、关系、角色和操作，修改后重新核对版本 | [项目状态](tests/test_store.py) |
| [组件导出](contest/component_library.py) → [应用入口](contest/app_runtime.py) → [命令执行](contest/command_runtime.py) | 用同一份规格生成本机服务和接口文档，由服务端复核权限与事务 | [编译与回滚](tests/test_business_v22.py) |
| [工作空间](contest/workspace_agent.py) → [工作流](contest/p0_workflow.py) → [隔离执行](contest/isolated.py) | 保存操作和调用记录，为候选代码准备独立验收 | [暂停与继续](tests/test_v23_trial.py) |
| [会话绑定](contest/http_session.py) → [协议验收](contest/protocol_eval.py) | 让同一条用例按顺序切换账号，核对状态码、完整结果及退出后的权限 | [多账号测试](tests/test_v23_sessions.py) |

## 修改前先确定边界

- 页面位于 [apps/web](apps/web)。启动入口是 [contest/__main__.py](contest/__main__.py)。本机写请求要携带服务端颁发的令牌。
- 公告属于外部输入。保留出处和原文行，遇到日期冲突时交给使用者核对。外部文本不得决定是否批准执行。
- 业务示例由内置模块导出。模型生成的候选程序应走对应的隔离执行器。只在本机回环接口运行个人工作台。
- 变更规格后重新审批。开发样本与最终保留样本分开。若费用未知，先核对既有记录再恢复。参考 [多账号与试改恢复](docs/V23.md)。

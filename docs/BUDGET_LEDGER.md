# 独立预算账本增量

> 早期接口设计记录。当前接口和参数见 [服务实现](../contest/server.py) 和 [运行指南](../README.md)。

依据 SQLite 官方事务文档 https://www.sqlite.org/lang_transaction.html ，使用 BEGIN IMMEDIATE 串行化预算检查和预留。价格以每百万 token 的美元微单位配置，版本不可覆盖；结算使用同一版本。未知费用阻断后续预留，重启保留记录。实际超额如实入账。

新增 contest/budget_ledger.py 与专项测试。当前是独立后端组件，不改变现有 Provider 调用路径；尚需接入逐次 HTTP 请求、真实 usage、额外计费项目、价格配置界面、项目预算与旧账本迁移。崩溃遗留 reserved 仍占额度，尚需人工对账入口。不可把 standalone 测试视为全局预算强制执行。

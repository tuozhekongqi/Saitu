# 参与赛途

从 [适合首次贡献的任务](https://github.com/tuozhekongqi/Saitu/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22) 开始，或用最小示例开一个 Issue。准备改动多个模块时，先在任务里写清目标、范围和验收方式，方便其他人分工。

1. Fork 仓库，从最新的 `main` 建立自己的开发分支。使用本人已在 GitHub 验证的邮箱或 GitHub 提供的 noreply 邮箱。
2. 按 [README](README.md#可选环境) 准备依赖，参照[架构说明](ARCHITECTURE.md)找到代码和测试。Python 使用四个空格缩进，JavaScript 使用现有 ES 模块风格。
3. 修复问题时加入可复现的合成样例，先确认原行为，再运行受影响的测试。修改页面时检查桌面和窄屏、键盘操作以及错误提示。
4. 发起指向 `main` 的 Pull Request，关联任务，描述行为变化、实际执行的命令和结果。引用第三方代码时列出来源和许可。保留真实作者信息并说明重要的 AI 辅助工作。

## 常用检查

```bash
python -m unittest discover -s tests -p "test_business_v22.py" -v
python -m unittest discover -s tests -p "test_v23_*.py" -v
node --test tests/workbench-ui.mjs
python scripts/scan_secrets.py
```

常规检查使用合成输入。请勿提交真实参赛资料、手机号、账号凭据、运行数据库或含有身份信息的截图。涉及敏感问题时按 [安全说明](SECURITY.md) 私下报告。

提交贡献时，请确保有权按本项目的 [Apache-2.0 许可](LICENSE) 贡献这些内容。

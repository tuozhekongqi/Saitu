# 离线网页验收样例

本页保留课程时间冲突检查器的固定验收契约。当前工作台的安装和其他用法见 [README](../README.md)。

### 样本验收契约 schedule-conflicts-v1

产物仅允许 `index.html` 和 `README.md`，总计不超过 300 KB。HTML 自包含，中文可用，所有脚本和样式内联，无外部资源或网络调用。浏览器中公开 `window.analyzeCourses(input)` 同步函数。

- 输入是最多 200 项的数组；每项包含唯一非空字符串 `id`、字符串 `name`、整数 `day`（1—7）、`start`/`end`（严格 HH:MM，00:00—23:59，start < end）。额外字段忽略。
- 有效输入返回 `{valid:true,conflicts:[{a:string,b:string}],errors:[]}`。同一天、半开时间区间发生重叠的每对 id 恰好出现一次；每对按 id 排序，结果按 a、b 排序。排序使用 JavaScript 字符串 `<`/`>` 的 UTF-16 码元顺序，不使用 localeCompare 的本地化顺序。
- 无效输入返回 `{valid:false,conflicts:[],errors:[非空错误字符串,...]}`。不抛出未处理异常，不部分接受无效清单。空数组有效且无冲突；名称不作为代码或 HTML 执行。
- 界面有 `#courses-input` 文本框、`#analyze` 按钮和 `#results` 结果区域。输入 JSON 后能显示冲突对或无效输入说明；结果用文本安全呈现。提供可修改的示例。
- 独立验证器使用自有参考算法、固定边界样本与确定性随机样本比对，不采用生成器提供的测试或“通过”声明；并检查真实按钮流程、页面异常、桌面/窄屏布局，保存截图。

## 技术决定

独立验证器见 [verify-artifact.mjs](../tools/verify-artifact.mjs)。样例输入和模型输出由不同模块处理。

## 状态与验收

项目阶段：`draft → approved → queued → generating → verifying → ready → accepted`。失败进入 `blocked`，取消进入 `cancelled`。`ready/accepted` 均不代表投稿完成。最终总审绑定实际 manifest 的哈希，任何源文件改变均拒绝继续使用旧包。

任务执行使用持久 job/attempt 标识、租约与心跳；同一项目只能有一项活跃任务，重复启动返回同一任务。进程异常中断后的正在计费调用进入待对账，不自动重复收费。已保存的生成结果可继续验证，已完成尝试保留原始结果。恢复不能让旧 worker 覆盖新所有者。

# 运行本版业务组件

使用 Python 3.12 或 3.13。在新的个人目录解压后运行 `py -3.13 saitu_app.py`，打开终端显示的本机地址。应用默认使用当前目录的 business.sqlite3，可用 --db 指定路径。仅用于本机开发。关闭终端可停止服务。登录令牌仅驻留在当前页面内存，刷新后重新登录。

- 在 business.json 核对原文、版本、审批状态和 design.execution。registration 为空时关闭注册。注册者仅取得预设角色。没有 grants 的角色看不到业务数据。
- 已声明管理员角色时，可先在本机用 `py -3.13 saitu_app.py --provision admin 管理员` 创建账号，在提示后输入 12 到 128 位密码。按实际角色替换「管理员」。`--role 用户名 角色` 修改已有用户的角色，同时撤销其会话。
- 统一接口为 POST /api/操作名，JSON 参数和返回值见 openapi.json。注册和登录以外的操作需要 Authorization 头，值为 Bearer 加空格和登录令牌。saitu_domain.application(filename) 返回应用，app.dispatch(op, body, token) 返回状态码与字典。业务数据只经过该入口。
- 页面按角色显示查询、新建、编辑和状态操作。初始状态的记录可修改同时具备读写权限的非隐私字段，保存时仅发送改动列。若其他页面已更新同一条记录，保留窗口中的输入，复制想保留的内容后取消、重新查询再编辑。按 Esc 可取消。
- create、edit、change 使用 request_id。网络中断先查询，也可用相同账号、相同参数和相同请求号重放。遇到 409 先重新读取。links 以父实体名称为键，值为编号，多对多用编号数组。query 的 related 按一个或多个父编号筛选，filters 精确匹配，search 匹配可见列。勾选隐私的列不参加查询和展示。
- 升级前停止旧服务，把数据库连同日志备份，另在一致的副本上运行 `py -3.13 saitu_app.py --db 副本.sqlite3 --migrate`。支持添加可空列、新实体、兼容的角色和状态定义。若改变字段语义、已有关系或删除实体，请先写专用迁移。保留旧文件可回退。
- V1 仅支持同名 Repository 文档，旧 owner_id 原样保留。需要更换归属时由维护人员核验身份后在首次导入时传 application(filename, migrate=True, legacy_owners={旧编号:新编号})。不按用户名猜测身份。成功后原 documents 留作只读，不能与旧程序混写。

包内不含真实用户、数据库、口令或 API 密钥。请在本机核对设计、授权范围、联动条件和应用行为后再决定如何使用。

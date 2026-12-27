# Codex Prefix Rule Manager

`codex-prefix-rule.py` 提供本机 Web 界面、命令行和层级终端界面。三种方式共用同一份 Codex `prefix_rule` 文件，可以查看、添加、替换、删除和整理规则。

工具只修改目标 `prefix_rule`，会保留规则文件中的其他内容。写入采用原子替换，并保留原文件权限。

## 环境要求

- Python 3.10 或更高版本
- 使用 `tui` 时需要支持 `curses` 的终端
- 使用命令行 `check` 或网页的「命令检查」时需要已安装并可直接执行 `codex` 命令

脚本仅使用 Python 标准库，不需要安装第三方依赖。

## 在浏览器中管理授权

在仓库根目录运行以下命令，打开终端打印的地址，默认是 `http://127.0.0.1:8765/`。按 `Ctrl+C` 停止服务。

```bash
./codex-prefix-rule.py web
```

端口被占用时用 `--port 0` 自动选择空闲端口。想先体验编辑流程，可以指定独立的文件。文件第一次保存时创建。

```bash
./codex-prefix-rule.py --file ./demo.rules web --port 0
```

1. 核对顶部的文件路径。按 `/` 搜索命令或说明，按策略筛选，或切换到层级视图查看父子规则。底部的「仅程序名」可以找出匹配所有参数的前缀，「可整理」可以单独查看冗余规则。
2. 选中一条规则查看原文和行号。点击「检查此命令」或输入一条完整命令，例如 `git push --force`。检查只会把参数交给 `codex execpolicy check`，不会执行输入的命令。支持引号，不展开环境变量、管道或其他 Shell 语法。
3. 新建、编辑、删除或整理时，先核对预览中的增删明细，再确认写入。编辑和删除作用于相同前缀的所有条目。整理针对整个文件，即使当前列表有筛选也一样。如果文件在预览后发生变化，页面会提示重新加载。
4. 手动修改规则文件后重启 Codex，使新配置生效。网页顶部的刷新按钮仅重新读取文件。

**授权范围** 例如 `git status` 的允许规则只覆盖以这两个参数开头的命令，而 `git` 覆盖所有子命令。遇到沙箱外执行申请时，先核对命令和理由，按需批准单次请求或保存建议的前缀。多条规则同时命中时，`forbidden` 优先于 `prompt`，`prompt` 优先于 `allow`。网页仅检查当前文件。其他配置层、沙箱及审批策略也会影响实际执行。可以在 Codex CLI 中用 `/permissions` 查看和调整权限。

**本机使用** 服务只监听 `127.0.0.1`，只管理启动时指定的文件，不需要额外依赖或外部静态资源。请在可信的单用户环境中使用，用完关闭服务。服务没有用户登录，本机其他进程也能访问接口，请勿通过代理或端口转发对外开放。

**格式限制** 工具支持由字符串组成的前缀列表。省略 `decision` 时按 `allow` 处理。网页会拒绝直接编辑带 `match`、`not_match` 等附加字段的规则，以免丢失这些字段。删除或整理仍会整条移除，请展开预览核对原文。包含嵌套备选参数等不支持格式的文件需要手动编辑。

## 命令行快速开始

```bash
./codex-prefix-rule.py path
./codex-prefix-rule.py list
./codex-prefix-rule.py tui
```

默认规则文件为 `$CODEX_HOME/rules/default.rules`。未设置 `CODEX_HOME` 时使用 `~/.codex/rules/default.rules`。可以通过全局 `--file` 参数操作其他规则文件。

```bash
./codex-prefix-rule.py --file ./default.rules list
```

## 命令

| 命令 | 作用 |
| --- | --- |
| `path` | 输出当前规则文件路径 |
| `list` | 列出所有已配置的前缀规则 |
| `web [--port PORT]` | 启动本机 Web 服务 |
| `tui` | 打开层级终端界面 |
| `organize` | 删除已被同等或更严格父级规则覆盖的后代规则 |
| `add` | 添加规则，或配合 `--replace` 替换已有规则 |
| `remove` | 删除完全匹配的规则 |
| `check` | 调用 `codex execpolicy check` 查看命令的实际判定 |

规则判定支持 `allow`、`prompt` 和 `forbidden`，默认使用 `allow`。

```bash
# 添加允许规则
./codex-prefix-rule.py add --decision allow git status

# 添加需要确认的规则
./codex-prefix-rule.py add \
  --decision prompt \
  --justification "推送前确认目标仓库" \
  git push

# 替换已有的完全匹配规则
./codex-prefix-rule.py add --replace --decision forbidden -- git push --force

# 删除规则
./codex-prefix-rule.py remove git status

# 检查某条命令会如何判定
./codex-prefix-rule.py check -- git status

# 命令前缀包含选项时，用 -- 结束本工具的选项解析
./codex-prefix-rule.py add --decision allow -- git -C /workspace status

# 清理冗余后代规则
./codex-prefix-rule.py organize
```

添加父级规则时，工具会自动移除被该规则覆盖的冗余后代规则。如果已有同等或更严格的父级规则，新规则不会重复写入。

## TUI 按键

| 按键 | 作用 |
| --- | --- |
| `Enter` | 进入所选命令并查看子级 |
| `c` | 配置所选节点，或编辑现有规则 |
| `a` | 添加完整命令前缀，支持 shell 风格引号 |
| `d` | 删除所选节点上的规则 |
| `o` | 清理冗余后代规则 |
| `Backspace` | 返回父级命令 |
| `r` | 重新加载规则文件 |
| `?` | 查看界面帮助 |
| `q` | 退出 |

## 查看帮助

```bash
./codex-prefix-rule.py --help
./codex-prefix-rule.py add --help
```

## 本地验证

测试使用临时目录和本机随机端口。如果系统中找不到 `codex`，会跳过调用真实命令检查器的用例。Node.js 仅用于可选的 JavaScript 语法检查。

```bash
python3 -B -m unittest discover -s tests -v
node --check web/app.js
```

# Codex Prefix Rule Manager

`codex-prefix-rule.py` 是一个用于管理 Codex `prefix_rule` 的命令行工具。它可以查看、添加、替换和删除规则，也提供层级终端界面，并能清理已被父级规则覆盖的冗余规则。

工具只修改目标 `prefix_rule`，会保留规则文件中的其他内容。写入采用原子替换，并保留原文件权限。

## 环境要求

- Python 3.10 或更高版本
- 使用 `tui` 时需要支持 `curses` 的终端
- 使用 `check` 时需要已安装并可直接执行 `codex` 命令

脚本仅使用 Python 标准库，不需要安装第三方依赖。

## 快速开始

```bash
./codex-prefix-rule.py path
./codex-prefix-rule.py list
./codex-prefix-rule.py tui
```

默认规则文件为 `$CODEX_HOME/rules/default.rules`；未设置 `CODEX_HOME` 时使用 `~/.codex/rules/default.rules`。可以通过全局 `--file` 参数操作其他规则文件：

```bash
./codex-prefix-rule.py --file ./default.rules list
```

## 命令

| 命令 | 作用 |
| --- | --- |
| `path` | 输出当前规则文件路径 |
| `list` | 列出所有已配置的前缀规则 |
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

# 新 Mac 上配置 Ferret 与 Herdr

当用户要求配置新电脑、迁移启动入口或修复 Herdr 集成时，按下列步骤执行。只需本机文件和终端，管理 MCP 尚未启用也能完成。用户只要求检查时，跳过写入步骤。

## 1. 核对本机环境

以下命令在同一 shell 中执行。安装器和模板使用固定应用路径。如果路径不对，先说明需要将 Ferret 安装在「应用程序」目录。不要编辑签名应用包内的文件。

```sh
R=/Applications/Ferret.app/Contents/Resources
S="$R/skills/herdr-helper"
L="$R/codex_switch/agent_launcher.py"
test -f "$L" && test -f "$S/scripts/install.py" && test -f "$S/scripts/launch.py"
for tool in hc herdr-app codex agy mcode; do command -v "$tool"; done
test -x "$HOME/.local/bin/hc" && /usr/bin/python3 --version
```

核对 Herdr、Python 和用户需要的 CLI。派发脚本直接调用 `~/.local/bin/hc`。缺少依赖时明确列出受影响的入口。不要为凑齐清单安装未要求的软件。保留默认模型、权限和登录状态，不从旧电脑复制账号库、密钥或会话。

## 2. 安装技能与启动入口

在 Ferret 的「Agent 协作」顶部选择 Herdr 安装技能。若仅需桌面协作，选择「桌面端」并重开 Agent 会话即可，跳过下方 Herdr 步骤。也可以在目标目录不存在时执行以下命令。若已有本地修改或软链接，先核对差异，保留自定义内容。

```sh
D="$HOME/.agents/skills/herdr-helper"
if [ ! -e "$D" ] && [ ! -L "$D" ]; then
  mkdir -p "$HOME/.agents/skills" && /usr/bin/ditto "$S" "$D"
fi
diff -qr "$S" "$D"
```

核对 `~/.config/herdr-app/programs.json` 中的 codex、antigravity、mcode 和 `~/.config/herdr-core/templates/` 中的 codex.md、agy.md、mcode.md。以下安装器会一起配置三项，包括尚未安装的 CLI。若用户只要求单项或已有定制命令，不要直接覆盖其余入口。安装器会将变更前的文件备份至 `~/Library/Application Support/Ferret/SkillBackups/`。

```sh
/usr/bin/python3 -I -B "$S/scripts/install.py"
```

安装器报告更新 0 个文件表示配置已一致。原有进程保持不变。新建主终端使用 Herdr 菜单，派发任务遵循 [Herdr 协作技能](../skills/herdr-helper/SKILL.md)。新会话才会发现新装的技能。

## 3. 配置 Codex 切号恢复

仅在使用受管 Codex 时执行。安装器不写 Hook。检查 `$CODEX_HOME`，未设置时使用 `~/.codex`。在其 `hooks.json` 的 `hooks.SessionStart` 数组中合并下面这一项。已有相同命令时跳过。先备份已有文件，保留其他事件和命令，缺少的对象或数组按需创建。遇到格式冲突、软链接或客户端要求确认 Hook 信任时，说明具体情况，不绕过确认。

```json
{
  "hooks": [{
    "type": "command",
    "command": "/usr/bin/python3 -B /Applications/Ferret.app/Contents/Resources/codex_switch/session_hook.py",
    "timeout": 5
  }]
}
```

agy 和 MiniMax Code 只登记进程，不参与 Codex 切号恢复。需要管理 MCP 时，在「设置 → Agent 集成」为用户指定的可信客户端启用「本机管理」，重新加载客户端后用 `ferret_workspaces` 验证。远程工作区技能仅装在镜像目录。

## 4. 验收并报告

- 用 `hc templates --json` 核对三个模板，并检查菜单中的三个 run 数组。二者均应调用 `/usr/bin/python3 -I -B`、上述 `$L` 和对应的 `codex`、`agy`、`mcode`。只有模板命令末尾带 `--herdr-template`，用于读取本次派发的模型设置。
- 对已安装的 CLI 分别运行 `/usr/bin/python3 -I -B "$L" codex --version`，将 codex 替换为对应名称。只验证启动和退出，不派发真实任务或切换账号。
- 已有新启动的 Codex 对话时，首轮后运行 `/usr/bin/python3 -B "$R/codex_switch/cli.py" sessions list`，核对对应实例和会话是否登记。未实测的恢复能力单独标明。
- 报告配置变更、备份位置、验证结果和缺失依赖。更多步骤见[参考手册](FERRET_GUIDE.md)与[适配器说明](AGENT_ADAPTERS.md)。

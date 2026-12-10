"""Short notes for the owner on what changed in each version, shown inside the program (newest first).

A few plain lines per version: what can be used now and what manual work went away. Details stay in
CHANGELOG.md. Add an entry whenever the version number changes.
"""
NOTES = (
    ('0.6.1', '2026-12', (
        '新的 Codex 会话自动归到对应的水浒角色，不用再逐个手动关联。',
        '拿不准的会话（提到多个角色、没有图片）排在「指定 Codex 会话」窗口最前，等你确认，不会猜。',
        '自动关联的会话可以一键取消，它的意见随即从角色记录和风格库里消失；每台电脑可以单独关闭自动关联。',
        '角色的创作记录有变化后，风格库自动重新整理。',
        '几台电脑同时开着时不再互相覆盖角色的创作记录；各台电脑读到的修改意见合在一起显示。',
    )),
    ('0.6.0', '2026-12', (
        '新增「◈ 风格库」：直接读取你的真实作品、历史修改记录和修改前后对比，整理成设定集和美术规范。',
        '规范带适用条件和例外；只在有歧义时问你，其余自动整理。',
        '可生成给 Codex 的风格分析任务包，结果核对后自动回填规范。',
        '四层规则（个人 → 业务类型 → 系列 → 单个角色），可以直接用一句话补充规则。',
        'Skill 管理：每台电脑启用一次，之后 Codex 和 Claude Code 的风格技能自动保持最新。',
        '按角色生成创作任务包，供云端环境使用。',
        '程序、缓存和临时文件只放在本机非系统盘。',
        '原有作品、PSD 和创作记录不会被修改；可随时切回 0.5.1。',
    )),
    ('0.5.1', '2026-12', (
        '云端自动测试与打包；pCloud 启动器启动更稳定，失败时记录原因。',
    )),
)

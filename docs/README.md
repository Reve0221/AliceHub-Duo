# AliceHub-Duo 项目文档

本目录存放 **AliceHub-Duo**（基于 [TomorrowX6/AliceHub](https://github.com/TomorrowX6/AliceHub) 的 Android 双屏掌机专用分支）的技术说明、设计笔记与测试快照。

## AI 编程声明（AI-Assisted Development Notice）

本分支的双屏掌机伴侣控制台（`DualScreen*`）、非 Android 平台代码精简、构建/CI 适配以及上游更新合并等定制工作，均深度使用 AI 编程工具辅助开发与维护。

- 本仓库在合并与发布前会进行自动化构建与单元测试验证，但仍可能存在特定双屏机型、系统版本或边缘交互下的兼容性问题；
- 建议用户在升级版本或启用实验功能前提前备份游戏存档；
- 若遇到与本分支双屏功能、包名签名或定制构建相关的问题，请直接在本仓库反馈，请勿向上游 `TomorrowX6/AliceHub` 或底层引擎仓库提交本分支专属问题。

## 文档索引

- [项目总览与构建说明](../README.md)
- [开发规范与双屏架构约束](../AGENTS.md)
- [游戏排序规则与 VNDB 评分快照说明](game-sorting.md)（测试数据：[game-sort-vndb-snapshot.json](game-sort-vndb-snapshot.json)）
- [Android System 4 渲染基准测试说明](system4-render-benchmark.md)
- [手柄编辑器返回黑屏诊断记录](gamepad-editor-resume-diagnostics.md)
- [在线下载协议](online-download-terms.md)

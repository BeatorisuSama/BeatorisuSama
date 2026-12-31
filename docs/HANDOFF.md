# GitHub 个人主页维护手册

## 两个展示入口

[个人主页说明](../README.md) 决定 GitHub 上的内容。独立页面的发布入口为 [Publish Folio Pages](../.github/workflows/publish-folio-pages.yml)。先从工作流确认来源、输出目录与触发条件。不要把工作流已运行当作页面已更新。

## 本地检查

    git rev-parse HEAD
    git ls-files --error-unmatch README.md
    git ls-files '.github/workflows/*' 'folio-*' '*.svg' '*.html' '*lock*' 'package.json'
    git diff --check HEAD

检查依赖 Git。根目录的 `folio-pages.html`、`folio-*.mjs`、`folio-*.py` 与 `folio-tiles.zip` 属于独立展示及生成资源，以当前工作流中的引用为准。仅检查文档不需发布凭据。

1. 检查 Markdown 相对图片、替代文本与公开项目链接。
2. 分别检查窄屏、宽屏和明暗背景，确认统计缺失时没有把未知显示成零。
3. 对照发布源与实际展示。若资源过期，先区分源内容、生成任务和发布结果，不重复推送触发刷新。

## 回退

由维护人通过评审还原上一版源文件。若需恢复已发布页面，先确认成功构建对应的提交和产物，再另行按发布流程处理。

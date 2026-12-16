# draw-erp-blueprint-flowchart

按 ERP 实施蓝图规范画带泳道的业务流程图。产出不止一张图，还包括配套的改善点分析与业务说明表。

## 能做什么

1. 9 符号体系：矩形（粉红=人工，白=系统）、波浪底平行四边形（单据）、胶囊（起止）、菱形（判定，慎用）、实线箭头（业务流）、虚线箭头（引用核销）、矩形加两侧竖线（预定义进程或状态卡）。
2. 8 类画法模式：主干型、单平台型、多平台型、数据驱动分支型、财务链型、售后异常型、子流程引用型、状态捕捉型。
3. 配套文档五件套：流程目标、改善点 4 段式（As-is / Gap / To-be / Roadmap）、图后流程描述、9 列业务说明表（流程编号、输入、输出、是否 KCP、风险控制要素）、关键业务点说明。
4. 数据指标和报表：指标表按原子、衍生、复合三态写，报表表写清行列粒度与样表。
5. 整份蓝图文档骨架：封面、图例页、项目整体介绍、范围界定表、总体解决方案、每流程五小节，含交付前自检。
6. 防穿框规则：跨泳道箭头显式写 path，平行水平线间距不小于 35px，标签避让节点与箭头线。
7. 渲染后自检：分段裁切目检加几何扫描脚本，几何层面零穿框才算交付。

## 适用场景

- 给甲方或老板画业务流程图
- ERP 实施、业财一体化、跨境电商的单据流与协作流
- 产品看板的状态字段捕捉图（字段从哪个系统来、自动抓还是人工录）
- 把多张流程图装进一份完整的业务蓝图文档

不适用：技术架构图、UI 原型、营销配图。

## 安装

把整个目录放进技能目录即可：

```bash
# Codex 用户级
git clone https://github.com/jes614753-sketch/draw-erp-blueprint-flowchart.git ~/.codex/skills/draw-erp-blueprint-flowchart

# WorkBuddy 用户级
git clone https://github.com/jes614753-sketch/draw-erp-blueprint-flowchart.git ~/.workbuddy/skills/draw-erp-blueprint-flowchart

# 或项目级
git clone https://github.com/jes614753-sketch/draw-erp-blueprint-flowchart.git .workbuddy/skills/draw-erp-blueprint-flowchart
```

## v1.6.0 快速验证

进入技能根目录。安装 Python 3.10+ 和中文字体后运行以下命令。仓库已包含独立渲染与检查脚本。

```bash
python -m pip install "Pillow>=10"
python scripts/swimlane.py templates/swimlane_spec_template.json -o preview.png
python scripts/_geometry_self_check.py templates/swimlane_spec_template.json preview.png
python scripts/test_swimlane.py
```

自检通过显示 GEOMETRY_OK。出现 REVIEW_REQUIRED 表示仍有交叉，需要复核。脚本会尝试改道。要固定某条折线，可同时提供 path 与 lock_path=true。字体路径可在 config.font_candidates 中指定。

## 目录

```
scripts/swimlane.py                   渲染泳道图
scripts/_geometry_self_check.py       检查布局与原图
scripts/test_swimlane.py              回归测试
SKILL.md                              主流程：目的确认、画前必答、模式选择、落图、渲染、自检、配套文档、成册
references/symbols.md                 9 符号体系、流程编号与 KCP 标注、图例页要求
references/patterns.md                8 类画法模式与异常分支画法
references/companion-docs.md          流程目标、改善点两种排法、图后描述、9 列与 5 列说明表
references/metrics-and-reports.md     指标表与报表表
references/blueprint-doc-skeleton.md  整份蓝图文档骨架、范围界定表、交付前自检
templates/swimlane_spec_template.json 泳道图 JSON 规格模板
```

## 使用示例

```
画一张跨境电商货件交付的泳道图，泳道按电商平台、业务 ERP、物流部、财务 ERP、财务部分
```

## 说明

仓库内容为方法论与画法规范，示例中的客户、系统与平台名称均已做通用化处理，不指向任何具体企业。版本记录见 SKILL.md 末尾。

# 三例已求解模型的透明展示副本

仅后处理，不重新求解；原始 solved.mph 的 SHA-256 在处理前后相同，目标应力和位移逐例精确相同。
新副本保留原绘图组，并增加：

- `pg_cage_transparent`：保持架 92% 透明，外圈不透明；
- `pg_internal_visible`：保持架 92% 透明、外圈 88% 透明，便于查看整圈滚子。

透明结构用灰色，内圈和滚子保留目标解的 von Mises 应力颜色，单一色标范围为原目标最大应力。
COMSOL 打开新副本后，选择“结果”中的上述绘图组并绘制即可。原始验收与记忆引用不变，
这些文件是显示衍生物，不构成新的求解或严格物理验证。

| 案例 | 新 MPH | 清晰内部视图 | 显示校验记录 |
|---|---|---|---|
| medium-10-neg-x | [MPH](../../reports/bearing_transparent_views/medium-10-neg-x/66fa5f07/solved_transparent.mph) | [PNG](../../reports/bearing_transparent_views/medium-10-neg-x/66fa5f07/pg_internal_visible.png) | [JSON](../../reports/bearing_transparent_views/medium-10-neg-x/66fa5f07/display_manifest.json) |
| small-8-pos-y | [MPH](../../reports/bearing_transparent_views/small-8-pos-y/bcba4802/solved_transparent.mph) | [PNG](../../reports/bearing_transparent_views/small-8-pos-y/bcba4802/pg_internal_visible.png) | [JSON](../../reports/bearing_transparent_views/small-8-pos-y/bcba4802/display_manifest.json) |
| baseline-12-candidate | [MPH](../../reports/bearing_transparent_views/baseline-12-candidate/7b0f3622/solved_transparent.mph) | [PNG](../../reports/bearing_transparent_views/baseline-12-candidate/7b0f3622/pg_internal_visible.png) | [JSON](../../reports/bearing_transparent_views/baseline-12-candidate/7b0f3622/display_manifest.json) |

复现入口：`scripts/export_bearing_transparent_views.py --case <案例ID>`，每次使用独立目录。
未修改几何、材料、边界条件、网格、求解器或现有审计门槛。

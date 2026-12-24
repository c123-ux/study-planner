# 数据库设计说明（MySQL 8）

库名：`study_planner`（可在 `backend/.env` 的 `DB_NAME` 改）
字符集：`utf8mb4` / `utf8mb4_unicode_ci`
表前缀：`sp_`
ORM：SQLAlchemy 2.0（`backend/models.py`）

## 一、表清单

| 序号 | 表名 | 作用 | 关键字段 |
|---|---|---|---|
| 1 | `sp_user` | 用户与角色 | `username` 唯一、`password_hash`(bcrypt)、`role`(admin/user) |
| 2 | `sp_goal` | 学习目标（整条链的根） | `user_id`、`title`、`start_date`、`end_date`、`daily_minutes`、`status` |
| 3 | `sp_material` | 上传的资料 | `goal_id`、`filename`、`file_type`、`file_path`、`content_text`、`parsed` |
| 4 | `sp_knowledge_point` | AI 提取的知识点 | `material_id`、`goal_id`、`title`、`summary`、`importance`(1-5)、`source_excerpt` |
| 5 | `sp_plan` | 一次生成的计划 | `goal_id`、`title`、`source_summary`、`ai_model` |
| 6 | `sp_task` | 按天拆的任务 | `plan_id`、`goal_id`、`day_index`、`task_date`、`content`、`acceptance`、`est_minutes`、`status` |
| 7 | `sp_checkin` | 打卡记录 | `task_id`、`user_id`、`checkin_at`、`note` |
| 8 | `sp_review` | AI 阶段复盘 | `goal_id`、`period_start`、`period_end`、`content`、`suggestions` |

## 二、关系图

```
sp_user (1)
   │
   ├──< sp_goal (N)
   │        │
   │        ├──< sp_material (N)
   │        │        │
   │        │        └──< sp_knowledge_point (N)
   │        │
   │        ├──< sp_plan (N)
   │        │        │
   │        │        └──< sp_task (N)
   │        │                 │
   │        │                 └──< sp_checkin (N)
   │        │
   │        └──< sp_review (N)
   │
   └──< sp_material / sp_knowledge_point / sp_plan / sp_task / sp_checkin / sp_review
        （每张业务表都冗余存 user_id，方便按用户直接过滤，防止越权查询）
```

一句话：**user → goal → material / knowledge_point → plan → task → checkin → review**。

## 三、外键与索引

所有 `*_id` 外键都建了普通索引（`index=True`），外键约束 `ON DELETE CASCADE` 作为数据库层兜底。

| 表 | 外键 | 指向 |
|---|---|---|
| `sp_goal` | `user_id` | `sp_user.id` |
| `sp_material` | `user_id` → `sp_user.id`，`goal_id` → `sp_goal.id` | |
| `sp_knowledge_point` | `user_id`、`material_id`、`goal_id` | |
| `sp_plan` | `user_id`、`goal_id` | |
| `sp_task` | `plan_id`、`goal_id`、`user_id` | |
| `sp_checkin` | `task_id`、`user_id` | |
| `sp_review` | `user_id`、`goal_id` | |

## 四、删除目标的级联顺序（重要）

目标是整条链的根，删目标必须先预览、再按**叶子到根**顺序删：

```
1. sp_review          （最叶子）
2. sp_checkin
3. sp_task
4. sp_plan
5. sp_knowledge_point
6. sp_material
7. sp_goal            （最后删根）
```

预览接口要返回每一层将删除的条数，其中 `sp_checkin` 要**单独标出已打卡条数**，让用户看清楚再确认。
应用层按上面顺序显式删除；数据库外键 `CASCADE` 只是第二道保险。

## 五、权限原则

- 每张业务表都带 `user_id`。
- 查询一律 `WHERE user_id = 当前 Token 解析出的 user_id`。
- 请求体里就算带了 `userId` / `user_id` 也**一律忽略**，只信 JWT。
- `role=admin` 也只在自己的数据范围内操作（第一版不做跨用户管理台）。

## 六、时间与状态字段约定

- `created_at` / `checkin_at`：`DATETIME`，数据库默认 `CURRENT_TIMESTAMP`。
- `sp_goal.status`：`active` 进行中 / `done` 已完成 / `archived` 已归档。
- `sp_task.status`：`pending` 待办 / `done` 已完成 / `skipped` 已跳过。
- `sp_material.parsed`：解析成功为 `1`，失败或未解析为 `0`。

"""数据库连接层。

- ensure_database(): 库不存在就先建（只建库，不建表）
- migrate(): 轻量补列（create_all 只建新表，不改已存在的表结构）
- engine / SessionLocal / Base: SQLAlchemy 2.0 标准三件套
- get_db(): FastAPI 依赖注入用的会话生成器
"""

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

import pymysql

from config import settings
import keyvault


def ensure_database() -> None:
    """连到 MySQL 实例（不指定库），确保目标库存在。

    第一次启动时自动建库，省得新手手动敲 CREATE DATABASE。
    连接失败会抛出原始异常，main.py 里会转成中文提示。
    """
    conn = pymysql.connect(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        charset="utf8mb4",
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{settings.db_name}` "
                "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        conn.close()


def _has_fk(conn, table: str, constraint: str) -> bool:
    """外键是否已存在于数据库（information_schema，不看 ORM 声明）。"""
    n = conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS "
        "WHERE CONSTRAINT_SCHEMA = DATABASE() AND TABLE_NAME = :t "
        "AND CONSTRAINT_NAME = :c AND CONSTRAINT_TYPE = 'FOREIGN KEY'"
    ), {"t": table, "c": constraint}).scalar()
    return bool(n)


def _orphan_count(conn, table: str, col: str, ref_table: str) -> int:
    """统计指向不存在字典项的脏引用数量（非破坏性检查，只 SELECT）。"""
    # 表名/列名均为本函数内的硬编码常量，非外部输入，拼接安全
    return int(conn.execute(text(
        f"SELECT COUNT(*) FROM `{table}` t "
        f"LEFT JOIN `{ref_table}` r ON t.`{col}` = r.id "
        f"WHERE t.`{col}` IS NOT NULL AND r.id IS NULL"
    )).scalar())


# 表 / 列 / 被引用字典表 / 外键名 —— 与 models.py 的 ForeignKey(name=...) 声明一致
_DICT_FKS = (
    ("sp_goal", "direction_id", "sp_direction", "fk_sp_goal_direction"),
    ("sp_material", "category_id", "sp_material_category", "fk_sp_material_category"),
)

# 存 API Key 的表（表名, 列注释）——与 models.py 的 ProtectedText 列一一对应
_KEY_COLUMNS = (
    ("sp_ai_model_config", "密钥（DPAPI 加密存储，接口只回打码）"),
    ("sp_user_model_config", "密钥（DPAPI 加密存储，接口只回打码）"),
)


def _key_column_type(conn, table: str):
    row = conn.execute(text(
        "SELECT data_type FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND table_name = :t AND column_name = 'api_key'"
    ), {"t": table}).first()
    return row[0] if row else None


def _upgrade_key_rows(conn, table: str, protect_fn) -> tuple[int, int, str | None]:
    """把一张表里还是明文的 Key 升级为密文。返回 (成功条数, 失败条数, 失败类别)。

    - 先在内存里完成加密，成功才 UPDATE：加密失败的那一行**原样保留**，
      绝不会写成空值或半截内容；失败只计数并带出错误类别名。
    - 已是 enc: 开头的行不碰（含损坏的：读取侧会按不可用 Key 处理），可重复执行。
    - protect_fn 返回值若仍是明文（开发模式），同样不改写。
    - 全部 UPDATE 之后回读校验：任何一行回读对不上就整体抛错，由事务回滚。
    - 返回值和任何打印都不含 Key 内容。
    """
    rows = conn.execute(text(
        f"SELECT id, api_key FROM `{table}` WHERE api_key IS NOT NULL AND api_key <> ''"
    )).all()
    done = 0
    failed = 0
    category = None
    pending: list[tuple[int, str, str]] = []
    for rid, stored in rows:
        if keyvault.is_protected(stored):
            continue
        try:
            new_value = protect_fn(stored)
        except keyvault.KeyProtectError as exc:
            failed += 1
            category = exc.category or type(exc).__name__
            continue
        if not keyvault.is_protected(new_value):
            # 开发模式：不加密，也不动原值
            continue
        pending.append((rid, stored, new_value))
    for rid, _stored, new_value in pending:
        conn.execute(
            text(f"UPDATE `{table}` SET api_key = :v WHERE id = :i"),
            {"v": new_value, "i": rid},
        )
    if pending:
        ids = [rid for rid, _s, _n in pending]
        placeholders = ", ".join(f":i{n}" for n in range(len(ids)))
        again = dict(conn.execute(text(
            f"SELECT id, api_key FROM `{table}` WHERE id IN ({placeholders})"
        ), {f"i{n}": rid for n, rid in enumerate(ids)}).all())
        for rid, stored, _new in pending:
            if keyvault.inspect(again.get(rid)) != (stored, keyvault.STATE_OK):
                raise RuntimeError("密文回读校验失败")
        done = len(pending)
    return done, failed, category


def _migrate_key_columns(conn) -> None:
    """API Key 列：varchar(255) → text（放得下 DPAPI 密文），历史明文幂等升级为密文。

    - 表不存在（全新库由 create_all 建）直接跳过。
    - 开发模式（本地密钥未加密）不做升级，只提示。
    - 某行加密失败：保留原值、报告条数和错误类别，下次启动重试；绝不写空值。
    - 只改 api_key 一列的存储形态，不动任何其他数据；失败只报告，不阻断启动。
    """
    if not keyvault.keystore_mode()["encrypted"]:
        print("[migrate] 提示：本地密钥未加密（开发模式 KEYSTORE_DEV_PLAINTEXT=1），"
              "历史 Key 保持明文，本次不做升级")
        return
    for table, comment in _KEY_COLUMNS:
        exists = conn.execute(text(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_name = :t"
        ), {"t": table}).scalar()
        if not exists:
            continue
        if _key_column_type(conn, table) != "text":
            conn.execute(text(
                f"ALTER TABLE `{table}` MODIFY `api_key` TEXT NULL COMMENT '{comment}'"
            ))
        done, failed, category = _upgrade_key_rows(conn, table, keyvault.protect)
        if done:
            print(f"[migrate] {table}.api_key：{done} 条历史明文 Key 已升级为 DPAPI 密文")
        if failed:
            print(f"[migrate] 警告：{table}.api_key 有 {failed} 条历史 Key 加密失败"
                  f"（{category}），已保留原值，下次启动重试")


def _migrate_checkin_unique(conn) -> bool:
    """sp_checkin(task_id) 唯一索引：老库靠应用层防重复，这里补数据库兜底。

    - 已有重复打卡（老数据或并发残留）时**不删任何数据**，只报告并跳过；
      人工清理后下次启动自动补上。
    - 已存在索引则跳过，可重复执行。
    """
    exists = conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.statistics "
        "WHERE table_schema = DATABASE() AND table_name = 'sp_checkin' "
        "AND column_name = 'task_id' AND non_unique = 0"
    )).scalar()
    if exists:
        return True
    dups = conn.execute(text(
        "SELECT COUNT(*) FROM ("
        "  SELECT task_id FROM sp_checkin GROUP BY task_id HAVING COUNT(*) > 1"
        ") d"
    )).scalar()
    if dups:
        print(f"[migrate] 警告：sp_checkin 有 {dups} 个任务存在重复打卡，"
              "跳过唯一索引；未删除任何数据，请人工清理后重启。")
        return False
    conn.execute(text("ALTER TABLE sp_checkin ADD UNIQUE INDEX uq_sp_checkin_task (task_id)"))
    print("[migrate] sp_checkin.task_id 唯一索引已补齐")
    return True


# ---------------------------------------------------------------- 版本化迁移
# 账本表 sp_migration 记录「哪条迁移已经成功执行」。老库第一次升级时，
# 历史步骤会以幂等方式各跑一次并补记账，之后不再重复执行。
# 不自动回滚：多数步骤只是加列/加索引，回滚语句见各步骤 docstring；
# 涉及数据改写（Key 加密）的步骤只前滚，失败保留原值下次重试。


def _migration_table(conn) -> None:
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS sp_migration ("
        "  version INT PRIMARY KEY,"
        "  name VARCHAR(120) NOT NULL,"
        "  applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
    ))


def _applied_versions(conn) -> set[int]:
    return {row[0] for row in conn.execute(text("SELECT version FROM sp_migration")).all()}


def _record_migration(conn, version: int, name: str) -> None:
    conn.execute(
        text("INSERT IGNORE INTO sp_migration (version, name) VALUES (:v, :n)"),
        {"v": version, "n": name},
    )


def _has_table(conn, table: str) -> bool:
    return bool(conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_schema = DATABASE() AND table_name = :t"
    ), {"t": table}).scalar())


def _has_column(conn, table: str, column: str) -> bool:
    return bool(conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND table_name = :t AND column_name = :c"
    ), {"t": table, "c": column}).scalar())


def _mig_user_is_active(conn) -> None:
    """v1 sp_user.is_active 启用/停用。回滚：ALTER TABLE sp_user DROP COLUMN is_active。"""
    if _has_column(conn, "sp_user", "is_active"):
        return
    conn.execute(text(
        "ALTER TABLE sp_user ADD COLUMN is_active TINYINT(1) NOT NULL DEFAULT 1 "
        "COMMENT '启用/停用' AFTER role"
    ))


def _mig_goal_direction(conn) -> None:
    """v2 sp_goal.direction_id 学习方向。回滚需先删外键与索引再删列。"""
    if not _has_column(conn, "sp_goal", "direction_id"):
        conn.execute(text(
            "ALTER TABLE sp_goal ADD COLUMN direction_id INT NULL "
            "COMMENT '学习方向（可选）' AFTER status"
        ))
        conn.execute(text(
            "ALTER TABLE sp_goal ADD INDEX ix_sp_goal_direction (direction_id)"
        ))


def _mig_material_category(conn) -> None:
    """v3 sp_material.category_id 资料分类。回滚同 v2。"""
    if not _has_column(conn, "sp_material", "category_id"):
        conn.execute(text(
            "ALTER TABLE sp_material ADD COLUMN category_id INT NULL "
            "COMMENT '资料分类（可选）' AFTER goal_id"
        ))
        conn.execute(text(
            "ALTER TABLE sp_material ADD INDEX ix_sp_material_category (category_id)"
        ))


def _mig_goal_direction_name(conn) -> None:
    """v10 sp_goal.direction_name 用户自填的学习方向。回滚：ALTER TABLE sp_goal DROP COLUMN direction_name。"""
    if _has_column(conn, "sp_goal", "direction_name"):
        return
    conn.execute(text(
        "ALTER TABLE sp_goal ADD COLUMN direction_name VARCHAR(64) NULL "
        "COMMENT '学习方向名称（用户自由填写）' AFTER status"
    ))


def _mig_goal_weekdays(conn) -> None:
    """v11 sp_goal.weekdays 学习日。回滚：ALTER TABLE sp_goal DROP COLUMN weekdays。"""
    if _has_column(conn, "sp_goal", "weekdays"):
        return
    conn.execute(text(
        "ALTER TABLE sp_goal ADD COLUMN weekdays VARCHAR(20) NULL "
        "COMMENT '学习日（1-7 逗号分隔，空=每天）' AFTER direction_name"
    ))


def _mig_goal_acceptance(conn) -> None:
    """v12 sp_goal.acceptance 完成标准。回滚：ALTER TABLE sp_goal DROP COLUMN acceptance。"""
    if _has_column(conn, "sp_goal", "acceptance"):
        return
    conn.execute(text(
        "ALTER TABLE sp_goal ADD COLUMN acceptance TEXT NULL "
        "COMMENT '完成标准：怎样才算学会' AFTER description"
    ))


def _mig_chat_session_model_key(conn) -> None:
    """v4 sp_chat_session.model_key 会话选用的模型键。回滚：删列。"""
    if not _has_column(conn, "sp_chat_session", "model_key"):
        conn.execute(text(
            "ALTER TABLE sp_chat_session ADD COLUMN model_key VARCHAR(40) NULL "
            "COMMENT '会话选用的模型键（user:N/db:N/env），NULL=用默认解析链' AFTER title"
        ))


def _mig_chat_message_model_name(conn) -> None:
    """v5 sp_chat_message.model_name 生成该消息的模型显示名。回滚：删列。"""
    if not _has_column(conn, "sp_chat_message", "model_name"):
        conn.execute(text(
            "ALTER TABLE sp_chat_message ADD COLUMN model_name VARCHAR(160) NULL "
            "COMMENT '生成这条消息用的模型显示名' AFTER tool_calls"
        ))


def _mig_model_config_columns(conn) -> None:
    """v6 模型配置：context_length / supports_vision / reasoning_level。回滚：逐列 DROP。"""
    for model_table in ("sp_ai_model_config", "sp_user_model_config"):
        if not _has_column(conn, model_table, "context_length"):
            conn.execute(text(
                f"ALTER TABLE {model_table} ADD COLUMN context_length INT NOT NULL "
                "DEFAULT 32768 COMMENT '上下文长度（token 上限，用于裁剪历史消息）' "
                "AFTER max_tokens"
            ))
        if not _has_column(conn, model_table, "supports_vision"):
            conn.execute(text(
                f"ALTER TABLE {model_table} ADD COLUMN supports_vision TINYINT(1) NOT NULL "
                "DEFAULT 0 COMMENT '是否支持图片输入' AFTER context_length"
            ))
        if not _has_column(conn, model_table, "reasoning_level"):
            conn.execute(text(
                f"ALTER TABLE {model_table} ADD COLUMN reasoning_level VARCHAR(16) NOT NULL "
                "DEFAULT 'medium' COMMENT '推理等级：low/medium/high' AFTER supports_vision"
            ))


def _mig_log_token_columns(conn) -> None:
    """v7 sp_ai_call_log token 用量列。回滚：逐列 DROP。"""
    for col, after, comment in (
        ("prompt_tokens", "duration_ms", "输入token（真实调用读API usage，演示模式为估算）"),
        ("completion_tokens", "prompt_tokens", "输出token"),
        ("total_tokens", "completion_tokens", "token合计"),
    ):
        if not _has_column(conn, "sp_ai_call_log", col):
            conn.execute(text(
                f"ALTER TABLE sp_ai_call_log ADD COLUMN {col} INT NULL "
                f"COMMENT '{comment}' AFTER {after}"
            ))


def _mig_dict_fks(conn) -> bool:
    """v8 字典外键：幂等 + 脏引用非破坏性处理。

    返回 False 表示有外键因脏引用被跳过（不记账，人工清理后下次启动重试）。
    """
    all_done = True
    for table, col, ref_table, fk_name in _DICT_FKS:
        if _has_fk(conn, table, fk_name):
            continue
        orphans = _orphan_count(conn, table, col, ref_table)
        if orphans:
            # 非破坏性：不删除、不改写任何业务数据，只报告
            print(
                f"[migrate] 警告：{table}.{col} 存在 {orphans} 条脏引用，"
                f"跳过外键 {fk_name}；未删除任何数据，请人工核对后重试。"
            )
            all_done = False
            continue
        conn.execute(text(
            f"ALTER TABLE `{table}` ADD CONSTRAINT `{fk_name}` "
            f"FOREIGN KEY (`{col}`) REFERENCES `{ref_table}`(`id`) "
            "ON DELETE RESTRICT ON UPDATE CASCADE"
        ))
    return all_done


def _mig_checkin_unique(conn) -> bool:
    """v9 打卡唯一索引。有重复数据时跳过并返回 False（不记账，清理后重试）。"""
    return _migrate_checkin_unique(conn)


def _mig_knowledge_builtin(conn) -> None:
    """v13 知识点支持系统内置资料作为来源。

    - sp_knowledge_point.material_id 放宽为可空（纯内置资料提取时没有用户资料 id）；
    - 新增 sp_knowledge_point.builtin_material_id（外键 → sp_builtin_material.id，级联删除）。
    回滚：先删外键 fk_sp_kp_builtin_material 与列，再把 material_id 改回 NOT NULL（需先清理空值）。
    """
    if not _has_column(conn, "sp_knowledge_point", "material_id"):
        return
    nullable = conn.execute(text(
        "SELECT IS_NULLABLE FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND table_name = 'sp_knowledge_point' "
        "AND column_name = 'material_id'"
    )).scalar()
    if nullable != "YES":
        conn.execute(text(
            "ALTER TABLE sp_knowledge_point MODIFY material_id INT NULL COMMENT '来源用户资料（可选，内置资料来源时为空）'"
        ))
    if not _has_column(conn, "sp_knowledge_point", "builtin_material_id"):
        conn.execute(text(
            "ALTER TABLE sp_knowledge_point ADD COLUMN builtin_material_id INT NULL "
            "COMMENT '来源系统内置资料（可选）' AFTER material_id"
        ))
        conn.execute(text(
            "ALTER TABLE sp_knowledge_point ADD INDEX ix_sp_knowledge_point_builtin_material_id (builtin_material_id)"
        ))
    if not _has_fk(conn, "sp_knowledge_point", "fk_sp_kp_builtin_material"):
        conn.execute(text(
            "ALTER TABLE sp_knowledge_point ADD CONSTRAINT fk_sp_kp_builtin_material "
            "FOREIGN KEY (builtin_material_id) REFERENCES sp_builtin_material(id) "
            "ON DELETE CASCADE ON UPDATE CASCADE"
        ))


# (版本, 名称, 步骤函数)。步骤函数返回 False 时不记账，下次启动重试。
def _mig_knowledge_progress_snapshot(conn) -> None:
    """v14 知识点学习快照：记录最近一次 AI 讲解结果，重开学习卡可直接继续。回滚：逐列 DROP。"""
    if not _has_column(conn, "sp_knowledge_progress", "last_explain"):
        conn.execute(text(
            "ALTER TABLE sp_knowledge_progress ADD COLUMN last_explain LONGTEXT NULL "
            "COMMENT '最近一次 AI 讲解快照（JSON）' AFTER note"
        ))
    if not _has_column(conn, "sp_knowledge_progress", "last_explain_at"):
        conn.execute(text(
            "ALTER TABLE sp_knowledge_progress ADD COLUMN last_explain_at DATETIME NULL "
            "COMMENT '最近一次生成讲解的时间' AFTER last_explain"
        ))


def _mig_chat_session_is_pinned(conn) -> None:
    """v15 会话置顶：sp_chat_session 增加 is_pinned 列。回滚：DROP COLUMN。"""
    if not _has_column(conn, "sp_chat_session", "is_pinned"):
        conn.execute(text(
            "ALTER TABLE sp_chat_session ADD COLUMN is_pinned TINYINT(1) NOT NULL DEFAULT 0 "
            "COMMENT '是否置顶会话' AFTER model_key"
        ))


def _mig_study_timer(conn) -> None:
    """v16 真实学习计时：新建 sp_study_session 表，进度表加 total_study_seconds。"""
    if not _has_table(conn, "sp_study_session"):
        conn.execute(text(
            "CREATE TABLE sp_study_session ("
            "id INT NOT NULL AUTO_INCREMENT PRIMARY KEY, "
            "user_id INT NOT NULL, "
            "task_id INT NULL, "
            "knowledge_point_id INT NULL, "
            "status VARCHAR(16) NOT NULL DEFAULT 'running', "
            "started_at DATETIME NULL, "
            "ended_at DATETIME NULL, "
            "accum_seconds INT NOT NULL DEFAULT 0, "
            "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, "
            "updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, "
            "KEY ix_sp_study_session_user (user_id), "
            "CONSTRAINT fk_sp_study_user FOREIGN KEY (user_id) REFERENCES sp_user(id) ON DELETE CASCADE, "
            "CONSTRAINT fk_sp_study_task FOREIGN KEY (task_id) REFERENCES sp_task(id) ON DELETE SET NULL, "
            "CONSTRAINT fk_sp_study_kp FOREIGN KEY (knowledge_point_id) REFERENCES sp_knowledge_point(id) ON DELETE SET NULL"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='真实学习计时会话'"
        ))
    if not _has_column(conn, "sp_knowledge_progress", "total_study_seconds"):
        conn.execute(text(
            "ALTER TABLE sp_knowledge_progress ADD COLUMN total_study_seconds INT NOT NULL DEFAULT 0 "
            "COMMENT '累计真实学习秒数' AFTER last_review_at"
        ))


_MIGRATION_STEPS = (
    (1, "sp_user.is_active", _mig_user_is_active),
    (2, "sp_goal.direction_id", _mig_goal_direction),
    (3, "sp_material.category_id", _mig_material_category),
    (4, "sp_chat_session.model_key", _mig_chat_session_model_key),
    (5, "sp_chat_message.model_name", _mig_chat_message_model_name),
    (6, "model_config context/vision/reasoning", _mig_model_config_columns),
    (7, "ai_call_log token columns", _mig_log_token_columns),
    (8, "dictionary foreign keys", _mig_dict_fks),
    (9, "sp_checkin unique index", _mig_checkin_unique),
    (10, "sp_goal.direction_name", _mig_goal_direction_name),
    (11, "sp_goal.weekdays", _mig_goal_weekdays),
    (12, "sp_goal.acceptance", _mig_goal_acceptance),
    (13, "sp_knowledge_point builtin source", _mig_knowledge_builtin),
    (14, "knowledge_progress explain snapshot", _mig_knowledge_progress_snapshot),
    (15, "sp_chat_session.is_pinned", _mig_chat_session_is_pinned),
    (16, "study timer session", _mig_study_timer),
)


def _baseline_versions(conn) -> set[int]:
    """老库首次接入账本时，判断哪些历史迁移其实早就生效过。

    以 sp_user.is_active 是否存在作为「这个库已经跑过老版 migrate()」的标记：
    老版 migrate 每次启动都会把全部步骤跑一遍，所以列在 = 步骤都已生效。
    不这样做的话，老库第一次启动时 v6 会拿不到支持 vision/reasoning 的列状态而误判。
    """
    if not _has_column(conn, "sp_user", "is_active"):
        return set()  # 全新库：从 v1 开始正常执行
    # 只把「老库已有」的历史版本打基线，新加的迁移不在此列，照常执行。
    return set(_LEGACY_VERSIONS)


# 接入账本之前就存在过的迁移版本；之后新增的迁移从它们之后继续编号。
_LEGACY_VERSIONS = {1, 2, 3, 4, 5, 6, 7, 8, 9}


def migrate() -> None:
    """幂等、带版本记账的轻量迁移。

    - 每条迁移在独立事务里执行，成功后记入 sp_migration，不会重复执行。
    - 单条失败只告警、不阻断启动，下次启动自动重试。
    - 不自动回滚；回滚说明见各步骤 docstring。
    - 正式项目建议转 Alembic，账本表让现状可观测、可审计，是过渡方案。
    """
    done = 0
    for version, name, step in _MIGRATION_STEPS:
        try:
            with engine.begin() as conn:
                _migration_table(conn)
                if version in _applied_versions(conn) or version in _baseline_versions(conn):
                    continue
                result = step(conn)
                if result is False:
                    continue
                _record_migration(conn, version, name)
                done += 1
        except Exception as exc:  # noqa: BLE001
            print(f"[migrate] 警告：迁移 v{version}（{name}）失败"
                  f"（{type(exc).__name__}），本次跳过，下次启动重试")
    # 老库基线：标记为已生效，避免每次启动都重复判断
    try:
        with engine.begin() as conn:
            _migration_table(conn)
            for version in _baseline_versions(conn) - _applied_versions(conn):
                name = next(n for v, n, _s in _MIGRATION_STEPS if v == version)
                _record_migration(conn, version, name)
    except Exception as exc:  # noqa: BLE001
        print(f"[migrate] 警告：迁移账本初始化失败（{type(exc).__name__}），不影响业务")
    if done:
        print(f"[migrate] 本次执行 {done} 条迁移")

    # --- API Key 列：放宽为 text + 历史明文升级为 DPAPI 密文 ---
    # 不放进账本：开发模式下它有意跳过升级，记账会让之后的正式运行不再重试。
    # 失败只报告、不阻断启动；加密失败的行原值保留（不写空值），下次启动会再试。
    try:
        with engine.begin() as conn:
            _migrate_key_columns(conn)
    except Exception as exc:  # noqa: BLE001
        print(f"[migrate] 警告：API Key 列升级失败（{type(exc).__name__}），本次跳过，下次启动重试")


engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,     # 断线自动重连，长时间挂机不掉
    pool_recycle=3600,
    pool_size=10,           # 线程池并发上限，防止 40 个请求线程同时开 40 条连接
    max_overflow=10,
    pool_timeout=30,
    echo=False,             # 调 SQL 时临时改 True
    hide_parameters=True,  # SQL 出错时的异常文本不带参数值：API Key 等不会随报错进日志
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


def get_db():
    """FastAPI 依赖：每个请求一个会话，用完必关。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

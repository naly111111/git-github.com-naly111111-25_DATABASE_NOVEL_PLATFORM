# 触发器和存储过程部署指南

## 概述
本指南说明如何在生产环境中部署触发器和存储过程优化方案。

## 部署前准备

### 1. 环境检查
- MySQL版本 >= 5.7 (支持JSON函数)
- 确保有数据库管理员权限
- 备份当前数据库

### 2. 权限要求
- CREATE TRIGGER 权限
- CREATE PROCEDURE 权限
- INSERT, UPDATE, DELETE 权限
- ALTER TABLE 权限

### 3. 备份数据库
```bash
mysqldump -u username -p database_name > backup_before_triggers_$(date +%Y%m%d_%H%M%S).sql
```

## 部署步骤

### 步骤1: 执行触发器脚本
```bash
# 连接到数据库
mysql -u username -p database_name

# 执行触发器脚本
source database_scripts/01_triggers.sql;
```

**验证触发器创建:**
```sql
SELECT TRIGGER_NAME, EVENT_MANIPULATION, EVENT_OBJECT_TABLE, ACTION_TIMING
FROM information_schema.TRIGGERS 
WHERE TRIGGER_SCHEMA = DATABASE() AND TRIGGER_NAME LIKE 'tr_%';
```

### 步骤2: 执行存储过程脚本
```sql
-- 执行存储过程脚本
source database_scripts/02_procedures.sql;
```

**验证存储过程创建:**
```sql
SELECT ROUTINE_NAME, ROUTINE_TYPE
FROM information_schema.ROUTINES 
WHERE ROUTINE_SCHEMA = DATABASE() AND ROUTINE_TYPE = 'PROCEDURE' AND ROUTINE_NAME LIKE 'sp_%';
```

### 步骤3: 执行数据迁移脚本
```sql
-- 执行数据迁移脚本（可能在大型数据库上需要较长时间）
source database_scripts/03_migration.sql;
```

**注意:** 此步骤可能需要较长时间，建议在低峰期执行。

### 步骤4: 执行验证脚本
```sql
-- 执行验证脚本
source database_scripts/04_validation.sql;
```

## 验证清单

### 触发器验证
- [ ] 所有12个触发器创建成功
- [ ] 触发器在数据操作时正确执行
- [ ] 用户行为日志正确记录

### 存储过程验证
- [ ] 所有8个存储过程创建成功
- [ ] 用户偏好计算返回正确结果
- [ ] 作品统计更新功能正常
- [ ] 作者收入更新功能正常
- [ ] 排行榜生成功能正常

### 数据一致性验证
- [ ] 作品统计数据准确
- [ ] 作者收入数据准确
- [ ] 历史数据迁移完整

## 性能监控

### 关键指标
1. **写入性能**: 触发器可能影响写入速度
2. **查询性能**: 统计数据查询应该更快
3. **存储空间**: 新增表和索引的存储开销

### 监控查询
```sql
-- 监控触发器执行时间
SHOW PROFILE FOR QUERY 1;

-- 监控慢查询
SELECT * FROM mysql.slow_log WHERE start_time > DATE_SUB(NOW(), INTERVAL 1 HOUR);

-- 检查表大小
SELECT 
    TABLE_NAME,
    ROUND(((DATA_LENGTH + INDEX_LENGTH) / 1024 / 1024), 2) AS 'Size (MB)'
FROM information_schema.TABLES 
WHERE TABLE_SCHEMA = DATABASE()
ORDER BY (DATA_LENGTH + INDEX_LENGTH) DESC;
```

## 定期维护

### 每日任务
```sql
-- 更新作者收入统计
CALL sp_batch_update_author_income();

-- 生成日排行榜
CALL sp_generate_ranking('daily', NULL, 100);
```

### 每周任务
```sql
-- 生成周排行榜
CALL sp_generate_ranking('weekly', NULL, 100);

-- 分析用户行为（可选）
CALL sp_analyze_user_behavior(1, 7); -- 为指定用户分析
```

### 每月任务
```sql
-- 生成月排行榜
CALL sp_generate_ranking('monthly', NULL, 100);

-- 清理过期数据
CALL sp_cleanup_expired_data(180);
```

## 故障排除

### 常见问题

#### 1. 触发器创建失败
**错误**: `ERROR 1142 (42000): TRIGGER command denied to user`
**解决**: 检查用户是否有TRIGGER权限

#### 2. 存储过程执行失败
**错误**: `ERROR 1305 (42000): PROCEDURE xxx does not exist`
**解决**: 确认存储过程已创建，检查数据库名称

#### 3. 数据迁移超时
**错误**: `ERROR 1205 (HY000): Lock wait timeout exceeded`
**解决**: 增加超时时间或分批执行

#### 4. 性能下降
**症状**: 写入操作变慢
**解决**: 检查触发器逻辑，考虑异步处理

### 回滚方案

如果需要回滚，执行以下操作：

```sql
-- 删除所有触发器
DROP TRIGGER IF EXISTS tr_reading_record_insert;
DROP TRIGGER IF EXISTS tr_collection_insert;
DROP TRIGGER IF EXISTS tr_collection_delete;
DROP TRIGGER IF EXISTS tr_vote_insert;
DROP TRIGGER IF EXISTS tr_vote_update;
DROP TRIGGER IF EXISTS tr_vote_delete;
DROP TRIGGER IF EXISTS tr_chapter_insert;
DROP TRIGGER IF EXISTS tr_chapter_update;
DROP TRIGGER IF EXISTS tr_comment_like_insert;
DROP TRIGGER IF EXISTS tr_comment_like_delete;
DROP TRIGGER IF EXISTS tr_subscription_insert;
DROP TRIGGER IF EXISTS tr_work_insert;

-- 删除所有存储过程
DROP PROCEDURE IF EXISTS sp_calculate_user_preferences;
DROP PROCEDURE IF EXISTS sp_update_work_statistics;
DROP PROCEDURE IF EXISTS sp_update_author_income;
DROP PROCEDURE IF EXISTS sp_generate_ranking;
DROP PROCEDURE IF EXISTS sp_analyze_user_behavior;
DROP PROCEDURE IF EXISTS sp_initialize_work_statistics;
DROP PROCEDURE IF EXISTS sp_batch_update_author_income;
DROP PROCEDURE IF EXISTS sp_cleanup_expired_data;

-- 恢复应用层统计逻辑（需要修改Python代码）
```

## 联系支持

如果遇到问题，请：
1. 检查错误日志
2. 查看TRIGGER_IMPLEMENTATION_LOG.md中的记录
3. 联系数据库管理员

## 更新日志

- **2025-12-23**: 初始版本创建
- 包含12个触发器和8个存储过程
- 完整的验证和回滚方案

-- =====================================================
-- 验证和测试脚本
-- 创建时间: 2025-12-23 17:57
-- 描述: 验证触发器和存储过程功能
-- =====================================================

-- 1. 验证触发器是否创建成功
SELECT 'Triggers Validation' AS validation_type;
SELECT 
    TRIGGER_NAME,
    EVENT_MANIPULATION,
    EVENT_OBJECT_TABLE,
    ACTION_TIMING,
    ACTION_ORDER
FROM information_schema.TRIGGERS 
WHERE TRIGGER_SCHEMA = DATABASE()
AND TRIGGER_NAME LIKE 'tr_%'
ORDER BY TRIGGER_NAME;

-- 2. 验证存储过程是否创建成功
SELECT 'Procedures Validation' AS validation_type;
SELECT 
    ROUTINE_NAME,
    ROUTINE_TYPE,
    DTD_IDENTIFIER
FROM information_schema.ROUTINES 
WHERE ROUTINE_SCHEMA = DATABASE()
AND ROUTINE_TYPE = 'PROCEDURE'
AND ROUTINE_NAME LIKE 'sp_%'
ORDER BY ROUTINE_NAME;

-- 3. 验证新增表是否创建成功
SELECT 'New Tables Validation' AS validation_type;
SELECT 
    TABLE_NAME,
    TABLE_COMMENT,
    TABLE_ROWS
FROM information_schema.TABLES 
WHERE TABLE_SCHEMA = DATABASE()
AND TABLE_NAME IN (
    'user_recommendation_feedback',
    'comment_likes', 
    'search_records',
    'point_transactions',
    'user_tickets',
    'user_behavior_analysis',
    'maintenance_schedule'
)
ORDER BY TABLE_NAME;

-- 4. 测试用户偏好计算存储过程
SELECT 'Testing User Preferences Procedure' AS validation_type;
SET @test_user_id = 1; -- 使用测试用户ID
SET @retention_days = 30;

CALL sp_calculate_user_preferences(
    @test_user_id, 
    @retention_days, 
    @category_scores, 
    @tag_scores, 
    @has_personal_signal
);

SELECT 
    @test_user_id AS test_user_id,
    @category_scores AS category_scores,
    @tag_scores AS tag_scores,
    @has_personal_signal AS has_personal_signal;

-- 5. 测试作品统计更新存储过程
SELECT 'Testing Work Statistics Procedure' AS validation_type;
SET @test_work_id = 1; -- 使用测试作品ID

-- 更新前记录统计数据
SELECT 
    work_id,
    read_count,
    collect_count,
    vote_count,
    chapter_count,
    word_count
FROM works 
WHERE work_id = @test_work_id;

-- 执行存储过程
CALL sp_update_work_statistics(@test_work_id);

-- 更新后记录统计数据
SELECT 
    work_id,
    read_count,
    collect_count,
    vote_count,
    chapter_count,
    word_count
FROM works 
WHERE work_id = @test_work_id;

-- 6. 测试作者收入更新存储过程
SELECT 'Testing Author Income Procedure' AS validation_type;
SET @test_author_id = 1; -- 使用测试作者ID

-- 更新前记录作者收入
SELECT 
    author_id,
    total_income
FROM authors 
WHERE author_id = @test_author_id;

-- 执行存储过程
CALL sp_update_author_income(@test_author_id);

-- 更新后记录作者收入
SELECT 
    author_id,
    total_income
FROM authors 
WHERE author_id = @test_author_id;

-- 7. 测试排行榜生成存储过程
SELECT 'Testing Ranking Generation Procedure' AS validation_type;

-- 生成日排行榜
CALL sp_generate_ranking('daily', NULL, 10);

-- 查看生成的排行榜
SELECT 
    r.name,
    r.category_id,
    r.start_time,
    r.end_time,
    COUNT(rd.work_id) as work_count
FROM rankings r
LEFT JOIN ranking_details rd ON r.ranking_id = rd.ranking_id
WHERE r.name = 'daily_ranking'
GROUP BY r.ranking_id, r.name, r.category_id, r.start_time, r.end_time;

-- 8. 测试用户行为分析存储过程
SELECT 'Testing User Behavior Analysis Procedure' AS validation_type;

-- 执行用户行为分析
CALL sp_analyze_user_behavior(@test_user_id, 30);

-- 查看分析结果
SELECT 
    user_id,
    analysis_date,
    active_days,
    total_actions,
    reading_frequency,
    preferred_category
FROM user_behavior_analysis 
WHERE user_id = @test_user_id 
ORDER BY analysis_date DESC 
LIMIT 5;

-- 9. 验证触发器功能 - 模拟数据操作
SELECT 'Testing Triggers Functionality' AS validation_type;

-- 创建临时测试数据（如果不存在）
SET @temp_user_id = IFNULL((SELECT MAX(user_id) FROM users LIMIT 1), 0) + 1;
SET @temp_author_id = IFNULL((SELECT MAX(author_id) FROM authors LIMIT 1), 0) + 1;
SET @temp_work_id = IFNULL((SELECT MAX(work_id) FROM works LIMIT 1), 0) + 1;
SET @temp_chapter_id = IFNULL((SELECT MAX(chapter_id) FROM chapters LIMIT 1), 0) + 1;

-- 测试作品插入触发器
INSERT IGNORE INTO users (user_id, username, password, role, create_time, update_time)
VALUES (@temp_user_id, 'trigger_test_user', 'hashed_password', 2, NOW(), NOW());

INSERT IGNORE INTO authors (author_id, user_id, pen_name, create_time, update_time)
VALUES (@temp_author_id, @temp_user_id, 'Trigger Test Author', NOW(), NOW());

INSERT IGNORE INTO works (work_id, author_id, title, intro, status, create_time, update_time)
VALUES (@temp_work_id, @temp_author_id, 'Trigger Test Work', 'Test work for trigger validation', 1, NOW(), NOW());

-- 验证作品创建触发器是否自动创建了相关记录
SELECT 
    'Work Creation Trigger Test' as test_type,
    (SELECT COUNT(*) FROM user_permissions WHERE user_id = @temp_user_id) as permissions_created,
    (SELECT COUNT(*) FROM work_moderations WHERE work_id = @temp_work_id) as moderation_created,
    (SELECT COUNT(*) FROM user_action_logs WHERE user_id = @temp_author_id AND action = 'create_work') as action_logged;

-- 测试章节插入触发器
INSERT IGNORE INTO chapters (chapter_id, work_id, title, content, word_count, status, create_time, update_time)
VALUES (@temp_chapter_id, @temp_work_id, 'Test Chapter', 'Test content for chapter', 100, 1, NOW(), NOW());

-- 验证章节创建触发器是否更新了作品统计
SELECT 
    'Chapter Creation Trigger Test' as test_type,
    chapter_count,
    word_count
FROM works 
WHERE work_id = @temp_work_id;

-- 测试收藏触发器
INSERT IGNORE INTO collections (reader_id, work_id, collect_time)
VALUES (@temp_user_id, @temp_work_id, NOW());

-- 验证收藏触发器是否更新了作品收藏数
SELECT 
    'Collection Trigger Test' as test_type,
    collect_count
FROM works 
WHERE work_id = @temp_work_id;

-- 验证收藏触发器是否记录了用户行为
SELECT 
    'Collection Action Log Test' as test_type,
    COUNT(*) as action_count
FROM user_action_logs 
WHERE user_id = @temp_user_id 
AND action = 'collect_work' 
AND target_id = @temp_work_id;

-- 测试投票触发器
INSERT IGNORE INTO votes (reader_id, work_id, vote_type, count, vote_time)
VALUES (@temp_user_id, @temp_work_id, 1, 5, NOW());

-- 验证投票触发器是否更新了作品投票数
SELECT 
    'Vote Trigger Test' as test_type,
    vote_count
FROM works 
WHERE work_id = @temp_work_id;

-- 清理测试数据
DELETE FROM votes WHERE reader_id = @temp_user_id AND work_id = @temp_work_id;
DELETE FROM collections WHERE reader_id = @temp_user_id AND work_id = @temp_work_id;
DELETE FROM chapters WHERE chapter_id = @temp_chapter_id;
DELETE FROM work_moderations WHERE work_id = @temp_work_id;
DELETE FROM user_permissions WHERE user_id = @temp_user_id;
DELETE FROM works WHERE work_id = @temp_work_id;
DELETE FROM authors WHERE author_id = @temp_author_id;
DELETE FROM users WHERE user_id = @temp_user_id;

-- 10. 数据一致性验证
SELECT 'Data Consistency Validation' AS validation_type;

-- 验证作品统计数据一致性
SELECT 
    'Work Statistics Consistency' as validation_name,
    SUM(CASE WHEN w.read_count = actual_reads THEN 1 ELSE 0 END) as consistent_read_count,
    SUM(CASE WHEN w.collect_count = actual_collects THEN 1 ELSE 0 END) as consistent_collect_count,
    SUM(CASE WHEN w.vote_count = actual_votes THEN 1 ELSE 0 END) as consistent_vote_count,
    COUNT(*) as total_works_checked
FROM works w
LEFT JOIN (
    SELECT 
        ch.work_id,
        COUNT(DISTINCT rr.reader_id) as actual_reads
    FROM chapters ch
    LEFT JOIN reading_records rr ON ch.chapter_id = rr.chapter_id
    GROUP BY ch.work_id
) reads ON w.work_id = reads.work_id
LEFT JOIN (
    SELECT 
        work_id,
        COUNT(*) as actual_collects
    FROM collections
    GROUP BY work_id
) collects ON w.work_id = collects.work_id
LEFT JOIN (
    SELECT 
        work_id,
        COALESCE(SUM(count), 0) as actual_votes
    FROM votes
    GROUP BY work_id
) votes ON w.work_id = votes.work_id
WHERE w.status IN (1, 2);

-- 验证作者收入一致性
SELECT 
    'Author Income Consistency' as validation_name,
    SUM(CASE WHEN a.total_income = actual_income THEN 1 ELSE 0 END) as consistent_income,
    COUNT(*) as total_authors_checked
FROM authors a
LEFT JOIN (
    SELECT 
        w.author_id,
        COALESCE(SUM(s.amount), 0) as actual_income
    FROM works w
    LEFT JOIN subscriptions s ON w.work_id = s.work_id
    GROUP BY w.author_id
) income ON a.author_id = income.author_id;

-- 11. 性能基准测试
SELECT 'Performance Benchmark Test' AS validation_type;

-- 测试作品查询性能（应该因为触发器而更快）
SELECT 
    'Work Query Performance' as test_type,
    COUNT(*) as total_works,
    AVG(COALESCE(read_count, 0)) as avg_read_count,
    AVG(COALESCE(collect_count, 0)) as avg_collect_count,
    AVG(COALESCE(vote_count, 0)) as avg_vote_count
FROM works 
WHERE status IN (1, 2);

-- 测试推荐查询性能（应该因为存储过程而更快）
SELECT 
    'Recommendation Query Performance' as test_type,
    COUNT(*) as active_users
FROM user_action_logs 
WHERE create_time >= DATE_SUB(NOW(), INTERVAL 7 DAY)
GROUP BY user_id;

-- 12. 验证完成报告
SELECT 'Validation Complete' AS validation_type;
SELECT 
    'All validations completed' as status,
    NOW() as validation_time,
    'Please review the results above for any inconsistencies' as note;

-- =====================================================
-- 验证脚本执行完成
-- 创建时间: 2025-12-23 17:57
-- 注意: 请仔细检查所有验证结果
-- =====================================================

-- =====================================================
-- 数据迁移脚本
-- 创建时间: 2025-12-23 17:55
-- 描述: 初始化统计数据和执行数据迁移
-- =====================================================

-- 1. 确保必要的表存在
CREATE TABLE IF NOT EXISTS user_recommendation_feedback (
    feedback_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    work_id BIGINT NOT NULL,
    event_type TINYINT NOT NULL,
    weight DECIMAL(10,4) NOT NULL DEFAULT 1.0,
    event_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    metadata TEXT,
    UNIQUE KEY uniq_user_work_event (user_id, work_id, event_type),
    INDEX idx_user_event_time (user_id, event_time),
    INDEX idx_user_event_type (user_id, event_type, event_time),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (work_id) REFERENCES works(work_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS comment_likes (
    like_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    comment_id BIGINT NOT NULL,
    reader_id BIGINT NOT NULL,
    like_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY unique_comment_reader (comment_id, reader_id),
    FOREIGN KEY (comment_id) REFERENCES comments(comment_id) ON DELETE CASCADE,
    FOREIGN KEY (reader_id) REFERENCES readers(reader_id) ON DELETE CASCADE,
    INDEX idx_comment (comment_id),
    INDEX idx_reader (reader_id)
);

CREATE TABLE IF NOT EXISTS search_records (
    search_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    reader_id BIGINT NOT NULL,
    keyword VARCHAR(100) NOT NULL,
    search_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    search_type TINYINT NOT NULL DEFAULT 1 COMMENT '1=作品搜索，2=作者搜索，3=标签搜索',
    click_work_id BIGINT,
    FOREIGN KEY (reader_id) REFERENCES readers(reader_id) ON DELETE CASCADE,
    FOREIGN KEY (click_work_id) REFERENCES works(work_id) ON DELETE SET NULL,
    INDEX idx_reader_time (reader_id, search_time)
);

CREATE TABLE IF NOT EXISTS point_transactions (
    transaction_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    transaction_type VARCHAR(50) NOT NULL,
    amount DECIMAL(12,2) NOT NULL,
    description VARCHAR(255),
    create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    INDEX idx_user_time (user_id, create_time)
);

CREATE TABLE IF NOT EXISTS user_tickets (
    user_id BIGINT PRIMARY KEY,
    ticket_balance INT NOT NULL DEFAULT 0,
    progress DECIMAL(12,2) NOT NULL DEFAULT 0,
    total_earned INT NOT NULL DEFAULT 0,
    total_spent INT NOT NULL DEFAULT 0,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-- 2. 初始化作品统计数据
-- 注意：这是一个耗时的操作，建议在低峰期执行

-- 记录迁移开始时间
INSERT INTO admin_action_logs (admin_id, target_type, target_id, action, detail, create_time)
VALUES (0, 0, 0, 'migration_start', '开始统计数据初始化迁移', NOW());

-- 更新所有作品的阅读量（基于去重用户数）
UPDATE works w
SET w.read_count = (
    SELECT COUNT(DISTINCT rr.reader_id)
    FROM reading_records rr
    JOIN chapters ch ON rr.chapter_id = ch.chapter_id
    WHERE ch.work_id = w.work_id
);

-- 更新所有作品的收藏量
UPDATE works w
SET w.collect_count = (
    SELECT COUNT(*)
    FROM collections
    WHERE work_id = w.work_id
);

-- 更新所有作品的投票数
UPDATE works w
SET w.vote_count = (
    SELECT COALESCE(SUM(count), 0)
    FROM votes
    WHERE work_id = w.work_id
);

-- 更新所有作品的章节数和字数
UPDATE works w
SET 
    w.chapter_count = (
        SELECT COUNT(*)
        FROM chapters
        WHERE work_id = w.work_id AND status = 1
    ),
    w.word_count = (
        SELECT COALESCE(SUM(word_count), 0)
        FROM chapters
        WHERE work_id = w.work_id AND status = 1
    ),
    w.update_time = NOW();

-- 3. 初始化作者收入数据
UPDATE authors a
SET a.total_income = (
    SELECT COALESCE(SUM(s.amount), 0)
    FROM subscriptions s
    JOIN works w ON s.work_id = w.work_id
    WHERE w.author_id = a.author_id
);

-- 4. 确保用户权限记录存在
INSERT IGNORE INTO user_permissions (user_id, can_publish, can_subscribe, can_recharge, can_comment, can_vote, create_time, update_time)
SELECT 
    user_id, 1, 1, 1, 1, 1, NOW(), NOW()
FROM users
WHERE role IN (1, 2);  -- 读者和作者

-- 5. 确保作品审核记录存在
INSERT IGNORE INTO work_moderations (work_id, is_hidden, chapters_blocked, updates_blocked, subscriptions_blocked, votes_blocked, note, create_time, update_time)
SELECT 
    work_id, 0, 0, 0, 0, 0, '', NOW(), NOW()
FROM works;

-- 6. 创建用户行为分析表（如果不存在）
CREATE TABLE IF NOT EXISTS user_behavior_analysis (
    analysis_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    analysis_date DATE NOT NULL,
    active_days INT DEFAULT 0,
    total_actions INT DEFAULT 0,
    reading_frequency DECIMAL(5,2) DEFAULT 0,
    preferred_category INT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_user_date (user_id, analysis_date),
    INDEX idx_analysis_date (analysis_date)
);

-- 7. 迁移历史数据到用户行为日志
-- 为现有的阅读记录创建行为日志
INSERT IGNORE INTO user_action_logs (user_id, action, target_type, target_id, create_time)
SELECT 
    rr.reader_id, 'read_chapter', 2, rr.chapter_id, rr.read_time
FROM reading_records rr
WHERE rr.reader_id IS NOT NULL
AND rr.chapter_id IS NOT NULL;

-- 为现有的收藏记录创建行为日志
INSERT IGNORE INTO user_action_logs (user_id, action, target_type, target_id, create_time)
SELECT 
    c.reader_id, 'collect_work', 1, c.work_id, c.collect_time
FROM collections c
WHERE c.reader_id IS NOT NULL
AND c.work_id IS NOT NULL;

-- 为现有的投票记录创建行为日志
INSERT IGNORE INTO user_action_logs (user_id, action, target_type, target_id, detail, create_time)
SELECT 
    v.reader_id, 'vote_work', 1, v.work_id, 
    CONCAT('投票类型:', v.vote_type, ', 数量:', v.count), v.vote_time
FROM votes v
WHERE v.reader_id IS NOT NULL
AND v.work_id IS NOT NULL;

-- 为现有的订阅记录创建行为日志
INSERT IGNORE INTO user_action_logs (user_id, action, target_type, target_id, detail, create_time)
SELECT 
    s.reader_id, 'subscribe', 1, s.work_id, 
    CONCAT('订阅金额:', s.amount), s.sub_time
FROM subscriptions s
WHERE s.reader_id IS NOT NULL
AND s.work_id IS NOT NULL;

-- 8. 验证数据一致性
-- 检查作品统计数据的准确性
SELECT 
    'works_table' AS data_source,
    COUNT(*) AS total_works,
    SUM(COALESCE(read_count, 0)) AS total_reads,
    SUM(COALESCE(collect_count, 0)) AS total_collects,
    SUM(COALESCE(vote_count, 0)) AS total_votes
FROM works
WHERE status IN (1, 2);

SELECT 
    'actual_data' AS data_source,
    COUNT(DISTINCT w.work_id) AS total_works,
    SUM(DISTINCT_read_count) AS total_reads,
    SUM(DISTINCT_collect_count) AS total_collects,
    SUM(DISTINCT_vote_count) AS total_votes
FROM (
    SELECT 
        w.work_id,
        (SELECT COUNT(DISTINCT rr.reader_id) 
         FROM reading_records rr 
         JOIN chapters ch ON rr.chapter_id = ch.chapter_id 
         WHERE ch.work_id = w.work_id) AS DISTINCT_read_count,
        (SELECT COUNT(*) FROM collections WHERE work_id = w.work_id) AS DISTINCT_collect_count,
        (SELECT COALESCE(SUM(count), 0) FROM votes WHERE work_id = w.work_id) AS DISTINCT_vote_count
    FROM works w
    WHERE w.status IN (1, 2)
) AS comparison;

-- 9. 记录迁移完成
INSERT INTO admin_action_logs (admin_id, target_type, target_id, action, detail, create_time)
VALUES (0, 0, 0, 'migration_complete', '统计数据初始化迁移完成', NOW());

-- 10. 创建定期维护任务建议表
CREATE TABLE IF NOT EXISTS maintenance_schedule (
    task_id INT AUTO_INCREMENT PRIMARY KEY,
    task_name VARCHAR(100) NOT NULL,
    task_type ENUM('daily', 'weekly', 'monthly') NOT NULL,
    procedure_name VARCHAR(100) NOT NULL,
    is_active TINYINT DEFAULT 1,
    last_run DATETIME,
    next_run DATETIME,
    description TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

-- 插入建议的维护任务
INSERT IGNORE INTO maintenance_schedule (task_name, task_type, procedure_name, description, next_run) VALUES
('更新作者收入统计', 'daily', 'sp_batch_update_author_income', '每天更新所有作者的收入统计', DATE_ADD(NOW(), INTERVAL 1 DAY)),
('生成日排行榜', 'daily', 'sp_generate_ranking', '每天生成作品日排行榜', DATE_ADD(NOW(), INTERVAL 1 DAY)),
('生成周排行榜', 'weekly', 'sp_generate_ranking', '每周生成作品周排行榜', DATE_ADD(NOW(), INTERVAL 7 DAY)),
('生成月排行榜', 'monthly', 'sp_generate_ranking', '每月生成作品月排行榜', DATE_ADD(NOW(), INTERVAL 30 DAY)),
('清理过期数据', 'monthly', 'sp_cleanup_expired_data', '每月清理180天前的过期数据', DATE_ADD(NOW(), INTERVAL 30 DAY));

-- =====================================================
-- 数据迁移完成
-- 创建时间: 2025-12-23 17:55
-- 注意: 请在执行后验证数据一致性
-- =====================================================

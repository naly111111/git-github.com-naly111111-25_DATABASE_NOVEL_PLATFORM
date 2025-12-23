-- =====================================================
-- 存储过程实施脚本
-- 创建时间: 2025-12-23 17:54
-- 描述: 为小说平台创建优化存储过程
-- =====================================================

-- 1. 用户偏好计算存储过程
DELIMITER $$
DROP PROCEDURE IF EXISTS sp_calculate_user_preferences$$
CREATE PROCEDURE sp_calculate_user_preferences(
    IN p_user_id BIGINT,
    IN p_retention_days INT,
    OUT p_category_scores JSON,
    OUT p_tag_scores JSON,
    OUT p_has_personal_signal BOOLEAN
)
BEGIN
    DECLARE v_cutoff_time DATETIME;
    DECLARE v_category_count INT DEFAULT 0;
    DECLARE v_tag_count INT DEFAULT 0;
    
    SET v_cutoff_time = DATE_SUB(NOW(), INTERVAL p_retention_days DAY);
    
    -- 创建临时表存储偏好分数
    CREATE TEMPORARY TABLE temp_preferences (
        item_type VARCHAR(20),  -- 'category' or 'tag'
        item_id VARCHAR(100),
        score DECIMAL(10,2),
        INDEX idx_type_item (item_type, item_id)
    );
    
    -- 收集收藏数据权重3.0
    INSERT INTO temp_preferences (item_type, item_id, score)
    SELECT 'category', CAST(w.category_id AS CHAR), 3.0
    FROM collections c
    JOIN works w ON c.work_id = w.work_id
    WHERE c.reader_id = p_user_id 
    AND c.collect_time >= v_cutoff_time;
    
    -- 收集阅读数据权重1.5
    INSERT INTO temp_preferences (item_type, item_id, score)
    SELECT 'category', CAST(w.category_id AS CHAR), 1.5
    FROM reading_records rr
    JOIN chapters ch ON rr.chapter_id = ch.chapter_id
    JOIN works w ON ch.work_id = w.work_id
    WHERE rr.reader_id = p_user_id 
    AND rr.is_finished = 1
    AND rr.read_time >= v_cutoff_time;
    
    -- 收集投票数据权重2.5
    INSERT INTO temp_preferences (item_type, item_id, score)
    SELECT 'category', CAST(w.category_id AS CHAR), 2.5
    FROM votes v
    JOIN works w ON v.work_id = w.work_id
    WHERE v.reader_id = p_user_id
    AND v.vote_time >= v_cutoff_time;
    
    -- 收集订阅数据权重3.0
    INSERT INTO temp_preferences (item_type, item_id, score)
    SELECT 'category', CAST(w.category_id AS CHAR), 3.0
    FROM subscriptions s
    JOIN works w ON s.work_id = w.work_id
    WHERE s.reader_id = p_user_id
    AND s.sub_time >= v_cutoff_time;
    
    -- 聚合分类分数
    SELECT JSON_OBJECTAGG(item_id, ROUND(total_score/max_score, 2)) INTO p_category_scores
    FROM (
        SELECT 
            item_id,
            SUM(score) AS total_score
        FROM temp_preferences
        WHERE item_type = 'category'
        GROUP BY item_id
    ) cat_scores
    CROSS JOIN (
        SELECT MAX(total_score) AS max_score 
        FROM (
            SELECT SUM(score) AS total_score
            FROM temp_preferences
            WHERE item_type = 'category'
            GROUP BY item_id
        ) max_score_query
    ) max_q;
    
    -- 检查是否有个人信号
    SELECT COUNT(*) INTO v_category_count 
    FROM JSON_KEYS(p_category_scores);
    
    SET p_has_personal_signal = (v_category_count > 0);
    
    -- 标签分数处理（简化版本，实际项目中需要解析JSON标签）
    SELECT JSON_OBJECT() INTO p_tag_scores;
    
    -- 清理临时表
    DROP TEMPORARY TABLE temp_preferences;
END$$
DELIMITER ;

-- 2. 作品统计更新存储过程
DELIMITER $$
DROP PROCEDURE IF EXISTS sp_update_work_statistics$$
CREATE PROCEDURE sp_update_work_statistics(IN p_work_id BIGINT)
BEGIN
    -- 更新阅读量（去重用户数）
    UPDATE works w
    SET w.read_count = (
        SELECT COUNT(DISTINCT rr.reader_id)
        FROM reading_records rr
        JOIN chapters ch ON rr.chapter_id = ch.chapter_id
        WHERE ch.work_id = p_work_id
    )
    WHERE w.work_id = p_work_id;
    
    -- 更新收藏量
    UPDATE works w
    SET w.collect_count = (
        SELECT COUNT(*)
        FROM collections
        WHERE work_id = p_work_id
    )
    WHERE w.work_id = p_work_id;
    
    -- 更新投票数
    UPDATE works w
    SET w.vote_count = (
        SELECT COALESCE(SUM(count), 0)
        FROM votes
        WHERE work_id = p_work_id
    )
    WHERE w.work_id = p_work_id;
    
    -- 更新章节数和字数
    UPDATE works w
    SET 
        w.chapter_count = (
            SELECT COUNT(*)
            FROM chapters
            WHERE work_id = p_work_id AND status = 1
        ),
        w.word_count = (
            SELECT COALESCE(SUM(word_count), 0)
            FROM chapters
            WHERE work_id = p_work_id AND status = 1
        ),
        w.update_time = NOW()
    WHERE w.work_id = p_work_id;
END$$
DELIMITER ;

-- 3. 作者收入统计存储过程
DELIMITER $$
DROP PROCEDURE IF EXISTS sp_update_author_income$$
CREATE PROCEDURE sp_update_author_income(IN p_author_id BIGINT)
BEGIN
    DECLARE v_subscription_income DECIMAL(12,2) DEFAULT 0;
    
    -- 计算订阅收入
    SELECT COALESCE(SUM(amount), 0) INTO v_subscription_income
    FROM subscriptions s
    JOIN works w ON s.work_id = w.work_id
    WHERE w.author_id = p_author_id;
    
    -- 更新作者收入
    UPDATE authors
    SET total_income = v_subscription_income
    WHERE author_id = p_author_id;
    
    -- 记录收入更新日志
    INSERT INTO admin_action_logs (admin_id, target_type, target_id, action, detail, create_time)
    VALUES (p_author_id, 1, p_author_id, 'update_income', 
            CONCAT('更新作者收入，订阅收入：', v_subscription_income), NOW());
END$$
DELIMITER ;

-- 4. 排行榜生成存储过程
DELIMITER $$
DROP PROCEDURE IF EXISTS sp_generate_ranking$$
CREATE PROCEDURE sp_generate_ranking(
    IN p_ranking_type VARCHAR(20),  -- 'daily', 'weekly', 'monthly'
    IN p_category_id INT,
    IN p_limit INT DEFAULT 100
)
BEGIN
    DECLARE v_start_date DATE;
    DECLARE v_end_date DATE;
    DECLARE v_ranking_id INT;
    DECLARE v_period INT;
    
    -- 根据类型设置时间范围
    CASE p_ranking_type
        WHEN 'daily' THEN
            SET v_start_date = CURDATE();
            SET v_end_date = CURDATE();
            SET v_period = 1;
        WHEN 'weekly' THEN
            SET v_start_date = DATE_SUB(CURDATE(), INTERVAL 7 DAY);
            SET v_end_date = CURDATE();
            SET v_period = 2;
        WHEN 'monthly' THEN
            SET v_start_date = DATE_SUB(CURDATE(), INTERVAL 30 DAY);
            SET v_end_date = CURDATE();
            SET v_period = 3;
        ELSE
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Invalid ranking type';
    END CASE;
    
    -- 创建或更新排行榜
    INSERT INTO rankings (name, category_id, period, start_time, end_time, status)
    VALUES (CONCAT(p_ranking_type, '_ranking'), p_category_id, v_period,
            v_start_date, v_end_date, 1)
    ON DUPLICATE KEY UPDATE 
        end_time = v_end_date;
    
    -- 获取排行榜ID
    SELECT ranking_id INTO v_ranking_id 
    FROM rankings 
    WHERE name = CONCAT(p_ranking_type, '_ranking') 
    AND category_id = p_category_id;
    
    -- 删除旧的排行榜详情
    DELETE FROM ranking_details 
    WHERE ranking_id = v_ranking_id 
    AND stat_date = v_end_date;
    
    -- 生成排行榜详情
    INSERT INTO ranking_details (ranking_id, work_id, stat_date, rank, score)
    SELECT 
        v_ranking_id,
        w.work_id,
        v_end_date,
        ROW_NUMBER() OVER (ORDER BY score DESC, w.update_time DESC),
        score
    FROM (
        SELECT 
            w.work_id,
            (COALESCE(w.vote_count, 0) * 3 + 
             COALESCE(w.collect_count, 0) * 2 + 
             COALESCE(w.read_count, 0)) AS score
        FROM works w
        WHERE w.status IN (1, 2)
        AND (p_category_id IS NULL OR w.category_id = p_category_id)
    ) w
    LIMIT p_limit;
END$$
DELIMITER ;

-- 5. 用户行为分析存储过程
DELIMITER $$
DROP PROCEDURE IF EXISTS sp_analyze_user_behavior$$
CREATE PROCEDURE sp_analyze_user_behavior(
    IN p_user_id BIGINT,
    IN p_days INT DEFAULT 30
)
BEGIN
    DECLARE v_active_days INT DEFAULT 0;
    DECLARE v_total_actions INT DEFAULT 0;
    DECLARE v_preferred_category INT;
    DECLARE v_reading_frequency DECIMAL(5,2);
    DECLARE v_cutoff_time DATETIME;
    
    SET v_cutoff_time = DATE_SUB(NOW(), INTERVAL p_days DAY);
    
    -- 计算活跃天数
    SELECT COUNT(DISTINCT DATE(create_time)) INTO v_active_days
    FROM user_action_logs
    WHERE user_id = p_user_id 
    AND create_time >= v_cutoff_time;
    
    -- 计算总操作次数
    SELECT COUNT(*) INTO v_total_actions
    FROM user_action_logs
    WHERE user_id = p_user_id
    AND create_time >= v_cutoff_time;
    
    -- 计算阅读频率
    IF p_days > 0 THEN
        SET v_reading_frequency = v_total_actions / p_days;
    ELSE
        SET v_reading_frequency = 0;
    END IF;
    
    -- 找出最偏好的分类
    SELECT w.category_id INTO v_preferred_category
    FROM user_action_logs ual
    JOIN works w ON ual.target_id = w.work_id
    WHERE ual.user_id = p_user_id
    AND ual.target_type = 1
    AND ual.create_time >= v_cutoff_time
    GROUP BY w.category_id
    ORDER BY COUNT(*) DESC
    LIMIT 1;
    
    -- 创建或更新用户行为分析表（如果不存在）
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
    
    -- 更新用户分析结果
    INSERT INTO user_behavior_analysis (
        user_id, analysis_date, active_days, total_actions, 
        reading_frequency, preferred_category, created_at
    ) VALUES (
        p_user_id, CURDATE(), v_active_days, v_total_actions,
        v_reading_frequency, v_preferred_category, NOW()
    )
    ON DUPLICATE KEY UPDATE
        active_days = v_active_days,
        total_actions = v_total_actions,
        reading_frequency = v_reading_frequency,
        preferred_category = v_preferred_category,
        updated_at = NOW();
END$$
DELIMITER ;

-- 6. 作品统计数据初始化存储过程
DELIMITER $$
DROP PROCEDURE IF EXISTS sp_initialize_work_statistics$$
CREATE PROCEDURE sp_initialize_work_statistics()
BEGIN
    -- 批量更新所有作品的统计信息
    UPDATE works w
    SET 
        w.read_count = (
            SELECT COUNT(DISTINCT rr.reader_id)
            FROM reading_records rr
            JOIN chapters ch ON rr.chapter_id = ch.chapter_id
            WHERE ch.work_id = w.work_id
        ),
        w.collect_count = (
            SELECT COUNT(*) FROM collections WHERE work_id = w.work_id
        ),
        w.vote_count = (
            SELECT COALESCE(SUM(count), 0) FROM votes WHERE work_id = w.work_id
        ),
        w.chapter_count = (
            SELECT COUNT(*) FROM chapters WHERE work_id = w.work_id AND status = 1
        ),
        w.word_count = (
            SELECT COALESCE(SUM(word_count), 0) FROM chapters 
            WHERE work_id = w.work_id AND status = 1
        ),
        w.update_time = NOW();
END$$
DELIMITER ;

-- 7. 批量作者收入更新存储过程
DELIMITER $$
DROP PROCEDURE IF EXISTS sp_batch_update_author_income$$
CREATE PROCEDURE sp_batch_update_author_income()
BEGIN
    -- 批量更新所有作者的收入
    UPDATE authors a
    SET a.total_income = (
        SELECT COALESCE(SUM(s.amount), 0)
        FROM subscriptions s
        JOIN works w ON s.work_id = w.work_id
        WHERE w.author_id = a.author_id
    );
    
    -- 记录批量更新日志
    INSERT INTO admin_action_logs (admin_id, target_type, target_id, action, detail, create_time)
    VALUES (0, 0, 0, 'batch_update_author_income', '批量更新所有作者收入', NOW());
END$$
DELIMITER ;

-- 8. 清理过期数据存储过程
DELIMITER $$
DROP PROCEDURE IF EXISTS sp_cleanup_expired_data$$
CREATE PROCEDURE sp_cleanup_expired_data(IN p_days_to_keep INT DEFAULT 180)
BEGIN
    DECLARE v_cutoff_date DATETIME;
    
    SET v_cutoff_date = DATE_SUB(NOW(), INTERVAL p_days_to_keep DAY);
    
    -- 清理过期的用户推荐反馈
    DELETE FROM user_recommendation_feedback 
    WHERE event_time < v_cutoff_date;
    
    -- 清理过期的用户行为日志（保留重要日志）
    DELETE FROM user_action_logs 
    WHERE create_time < v_cutoff_date 
    AND action NOT IN ('create_work', 'create_chapter', 'register');
    
    -- 清理过期的搜索记录
    DELETE FROM search_records 
    WHERE search_time < v_cutoff_date;
    
    -- 记录清理操作日志
    INSERT INTO admin_action_logs (admin_id, target_type, target_id, action, detail, create_time)
    VALUES (0, 0, 0, 'cleanup_expired_data', 
            CONCAT('清理', p_days_to_keep, '天前的过期数据'), NOW());
END$$
DELIMITER ;

-- =====================================================
-- 存储过程创建完成
-- 总计: 8个存储过程
-- 创建时间: 2025-12-23 17:54
-- =====================================================

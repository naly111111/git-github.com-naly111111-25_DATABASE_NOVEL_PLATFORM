-- =====================================================
-- 触发器实施脚本
-- 创建时间: 2025-12-23 17:53
-- 描述: 为小说平台创建数据统计触发器
-- =====================================================

-- 1. 阅读记录触发器：自动更新作品阅读量
DELIMITER $$
DROP TRIGGER IF EXISTS tr_reading_record_insert$$
CREATE TRIGGER tr_reading_record_insert
AFTER INSERT ON reading_records
FOR EACH ROW
BEGIN
    -- 更新作品的阅读计数
    UPDATE works 
    SET read_count = COALESCE(read_count, 0) + 1,
        update_time = NOW()
    WHERE work_id = (
        SELECT work_id FROM chapters 
        WHERE chapter_id = NEW.chapter_id
    );
    
    -- 记录用户行为日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, create_time)
    VALUES (NEW.reader_id, 'read_chapter', 2, NEW.chapter_id, NOW());
END$$
DELIMITER ;

-- 2. 收藏插入触发器：自动更新作品收藏数
DELIMITER $$
DROP TRIGGER IF EXISTS tr_collection_insert$$
CREATE TRIGGER tr_collection_insert
AFTER INSERT ON collections
FOR EACH ROW
BEGIN
    -- 更新作品的收藏计数
    UPDATE works 
    SET collect_count = COALESCE(collect_count, 0) + 1,
        update_time = NOW()
    WHERE work_id = NEW.work_id;
    
    -- 记录用户行为日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, create_time)
    VALUES (NEW.reader_id, 'collect_work', 1, NEW.work_id, NOW());
END$$
DELIMITER ;

-- 3. 收藏删除触发器：自动减少作品收藏数
DELIMITER $$
DROP TRIGGER IF EXISTS tr_collection_delete$$
CREATE TRIGGER tr_collection_delete
AFTER DELETE ON collections
FOR EACH ROW
BEGIN
    -- 更新作品的收藏计数，确保不为负数
    UPDATE works 
    SET collect_count = GREATEST(COALESCE(collect_count, 0) - 1, 0),
        update_time = NOW()
    WHERE work_id = OLD.work_id;
    
    -- 记录用户行为日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, create_time)
    VALUES (OLD.reader_id, 'uncollect_work', 1, OLD.work_id, NOW());
END$$
DELIMITER ;

-- 4. 投票插入触发器：自动更新作品投票数
DELIMITER $$
DROP TRIGGER IF EXISTS tr_vote_insert$$
CREATE TRIGGER tr_vote_insert
AFTER INSERT ON votes
FOR EACH ROW
BEGIN
    -- 更新作品的投票计数
    UPDATE works 
    SET vote_count = COALESCE(vote_count, 0) + NEW.count,
        update_time = NOW()
    WHERE work_id = NEW.work_id;
    
    -- 记录用户行为日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, detail, create_time)
    VALUES (NEW.reader_id, 'vote_work', 1, NEW.work_id, 
            CONCAT('投票类型:', NEW.vote_type, ', 数量:', NEW.count), NOW());
END$$
DELIMITER ;

-- 5. 投票更新触发器：同步更新作品投票数
DELIMITER $$
DROP TRIGGER IF EXISTS tr_vote_update$$
CREATE TRIGGER tr_vote_update
AFTER UPDATE ON votes
FOR EACH ROW
BEGIN
    -- 只有投票数量变化时才更新
    IF OLD.count != NEW.count THEN
        -- 更新作品的投票计数
        UPDATE works 
        SET vote_count = GREATEST(COALESCE(vote_count, 0) - OLD.count + NEW.count, 0),
            update_time = NOW()
        WHERE work_id = NEW.work_id;
        
        -- 记录用户行为日志
        INSERT INTO user_action_logs (user_id, action, target_type, target_id, detail, create_time)
        VALUES (NEW.reader_id, 'update_vote', 1, NEW.work_id, 
                CONCAT('原投票数:', OLD.count, ', 新投票数:', NEW.count), NOW());
    END IF;
END$$
DELIMITER ;

-- 6. 投票删除触发器：自动减少作品投票数
DELIMITER $$
DROP TRIGGER IF EXISTS tr_vote_delete$$
CREATE TRIGGER tr_vote_delete
AFTER DELETE ON votes
FOR EACH ROW
BEGIN
    -- 更新作品的投票计数，确保不为负数
    UPDATE works 
    SET vote_count = GREATEST(COALESCE(vote_count, 0) - OLD.count, 0),
        update_time = NOW()
    WHERE work_id = OLD.work_id;
    
    -- 记录用户行为日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, detail, create_time)
    VALUES (OLD.reader_id, 'delete_vote', 1, OLD.work_id, 
            CONCAT('删除投票，数量:', OLD.count), NOW());
END$$
DELIMITER ;

-- 7. 章节插入触发器：更新作品统计信息
DELIMITER $$
DROP TRIGGER IF EXISTS tr_chapter_insert$$
CREATE TRIGGER tr_chapter_insert
AFTER INSERT ON chapters
FOR EACH ROW
BEGIN
    -- 更新作品的章节数和字数统计
    UPDATE works 
    SET chapter_count = (
        SELECT COUNT(*) FROM chapters 
        WHERE work_id = NEW.work_id AND status = 1
    ),
    word_count = (
        SELECT COALESCE(SUM(word_count), 0) FROM chapters 
        WHERE work_id = NEW.work_id AND status = 1
    ),
    update_time = NOW()
    WHERE work_id = NEW.work_id;
    
    -- 记录作者行为日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, create_time)
    VALUES ((SELECT author_id FROM works WHERE work_id = NEW.work_id), 
            'create_chapter', 2, NEW.chapter_id, NOW());
END$$
DELIMITER ;

-- 8. 章节更新触发器：同步更新作品统计
DELIMITER $$
DROP TRIGGER IF EXISTS tr_chapter_update$$
CREATE TRIGGER tr_chapter_update
AFTER UPDATE ON chapters
FOR EACH ROW
BEGIN
    -- 状态或字数变化时更新作品统计
    IF OLD.status != NEW.status OR OLD.word_count != NEW.word_count THEN
        UPDATE works 
        SET chapter_count = (
            SELECT COUNT(*) FROM chapters 
            WHERE work_id = NEW.work_id AND status = 1
        ),
        word_count = (
            SELECT COALESCE(SUM(word_count), 0) FROM chapters 
            WHERE work_id = NEW.work_id AND status = 1
        ),
        update_time = NOW()
        WHERE work_id = NEW.work_id;
        
        -- 记录章节更新日志
        IF OLD.status != NEW.status THEN
            INSERT INTO user_action_logs (user_id, action, target_type, target_id, detail, create_time)
            VALUES ((SELECT author_id FROM works WHERE work_id = NEW.work_id), 
                    'update_chapter_status', 2, NEW.chapter_id, 
                    CONCAT('状态:', OLD.status, '->', NEW.status), NOW());
        END IF;
    END IF;
END$$
DELIMITER ;

-- 9. 评论点赞插入触发器
DELIMITER $$
DROP TRIGGER IF EXISTS tr_comment_like_insert$$
CREATE TRIGGER tr_comment_like_insert
AFTER INSERT ON comment_likes
FOR EACH ROW
BEGIN
    -- 记录点赞行为日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, create_time)
    VALUES (NEW.reader_id, 'like_comment', 3, NEW.comment_id, NOW());
END$$
DELIMITER ;

-- 10. 评论点赞删除触发器
DELIMITER $$
DROP TRIGGER IF EXISTS tr_comment_like_delete$$
CREATE TRIGGER tr_comment_like_delete
AFTER DELETE ON comment_likes
FOR EACH ROW
BEGIN
    -- 记录取消点赞日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, create_time)
    VALUES (OLD.reader_id, 'unlike_comment', 3, OLD.comment_id, NOW());
END$$
DELIMITER ;

-- 11. 订阅触发器：更新作者收入
DELIMITER $$
DROP TRIGGER IF EXISTS tr_subscription_insert$$
CREATE TRIGGER tr_subscription_insert
AFTER INSERT ON subscriptions
FOR EACH ROW
BEGIN
    DECLARE v_author_id BIGINT;
    
    -- 获取作品作者ID
    SELECT author_id INTO v_author_id 
    FROM works 
    WHERE work_id = NEW.work_id;
    
    -- 更新作者总收入
    IF v_author_id IS NOT NULL THEN
        UPDATE authors 
        SET total_income = COALESCE(total_income, 0) + NEW.amount
        WHERE author_id = v_author_id;
    END IF;
    
    -- 记录订阅行为日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, detail, create_time)
    VALUES (NEW.reader_id, 'subscribe', 1, NEW.work_id, 
            CONCAT('订阅金额:', NEW.amount), NOW());
END$$
DELIMITER ;

-- 12. 作品创建触发器：初始化统计数据
DELIMITER $$
DROP TRIGGER IF EXISTS tr_work_insert$$
CREATE TRIGGER tr_work_insert
AFTER INSERT ON works
FOR EACH ROW
BEGIN
    -- 确保用户权限记录存在
    INSERT IGNORE INTO user_permissions (user_id, can_publish, can_subscribe, can_recharge, can_comment, can_vote, create_time, update_time)
    VALUES (NEW.author_id, 1, 1, 1, 1, 1, NOW(), NOW());
    
    -- 确保作品审核记录存在
    INSERT IGNORE INTO work_moderations (work_id, is_hidden, chapters_blocked, updates_blocked, subscriptions_blocked, votes_blocked, note, create_time, update_time)
    VALUES (NEW.work_id, 0, 0, 0, 0, 0, '', NOW(), NOW());
    
    -- 记录作品创建日志
    INSERT INTO user_action_logs (user_id, action, target_type, target_id, detail, create_time)
    VALUES (NEW.author_id, 'create_work', 1, NEW.work_id, 
            CONCAT('作品标题:', NEW.title), NOW());
END$$
DELIMITER ;

-- =====================================================
-- 触发器创建完成
-- 总计: 12个触发器
-- 创建时间: 2025-12-23 17:53
-- =====================================================

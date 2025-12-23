from .common import (
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
    json,
    FEEDBACK_EVENT_ALIASES,
    FEEDBACK_EVENT_WEIGHTS,
    FEEDBACK_DEFAULT_WEIGHT,
    _get_top_categories_by_popularity,
    _get_top_keys,
    _fetch_candidate_works,
    _get_category_names,
    _normalize_feedback_weight,
    _record_recommendation_feedback,
)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_recommendations(request):
    try:
        user_id = request.user.user_id

        category_scores, tag_scores, tag_display_map, has_personal_signal = _get_user_preference_scores(user_id)
        popular_categories = _get_top_categories_by_popularity(limit=3)

        top_categories = _get_top_keys(category_scores, limit=3) if has_personal_signal else []
        top_tag_keys = _get_top_keys(tag_scores, limit=5) if has_personal_signal else []

        favorite_type_works = []
        used_ids = set()

        if has_personal_signal:
            favorite_type_works = _build_favorite_type_recommendations(
                category_scores,
                tag_scores,
                top_categories,
                top_tag_keys,
                limit=9
            )
            if not favorite_type_works:
                fallback_categories = top_categories or popular_categories or None
                favorite_type_works = _fetch_candidate_works(fallback_categories, limit=9)
            if not favorite_type_works:
                favorite_type_works = _fetch_candidate_works(None, limit=9)
            used_ids.update({work['work_id'] for work in favorite_type_works})

        search_fallback_categories = top_categories or popular_categories or None
        search_similar_works, has_search_history = _fetch_search_based_recommendations(
            user_id,
            search_fallback_categories,
            limit=8,
            exclude_ids=used_ids
        )
        if has_search_history:
            used_ids.update({work['work_id'] for work in search_similar_works})
        else:
            search_similar_works = []

        rank_categories = top_categories if top_categories else (popular_categories or [])
        favorite_rank_works = _build_favorite_rank_recommendations(rank_categories, limit_per_category=3, exclude_ids=used_ids)
        if not favorite_rank_works:
            fallback_categories = rank_categories or popular_categories or None
            favorite_rank_works = _fetch_candidate_works(fallback_categories, limit=9, exclude_ids=used_ids)
        if not favorite_rank_works:
            favorite_rank_works = _fetch_candidate_works(None, limit=9, exclude_ids=used_ids)

        category_name_map = _get_category_names(top_categories)
        rank_category_name_map = _get_category_names(rank_categories)
        top_tags = [tag_display_map.get(tag, tag) for tag in top_tag_keys] if has_personal_signal else []

        return Response({
            'success': True,
            'favorite_type_works': favorite_type_works,
            'search_similar_works': search_similar_works,
            'favorite_rank_works': favorite_rank_works,
            'meta': {
                'is_personalized': has_personal_signal,
                'has_search_history': has_search_history,
                'top_categories': [
                    {'category_id': cid, 'name': category_name_map.get(cid, '') or '未分类'}
                    for cid in top_categories
                ],
                'popular_categories': [
                    {'category_id': cid, 'name': rank_category_name_map.get(cid, '') or '未分类'}
                    for cid in rank_categories
                ],
                'top_tags': top_tags,
            }
        })

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def record_recommendation_feedback(request):
    try:
        user_id = request.user.user_id
        data = request.data or {}

        work_id = data.get('work_id')
        if work_id in (None, ''):
            return Response({'success': False, 'error': '缺少作品ID'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            work_id = int(work_id)
        except (TypeError, ValueError):
            return Response({'success': False, 'error': '作品ID无效'}, status=status.HTTP_400_BAD_REQUEST)

        raw_event = data.get('event') or data.get('event_type') or ''
        event_key = str(raw_event).strip().lower()

        event_type = FEEDBACK_EVENT_ALIASES.get(event_key)
        if event_type is None:
            try:
                event_type = int(raw_event)
            except (TypeError, ValueError):
                event_type = None

        if event_type not in FEEDBACK_EVENT_WEIGHTS:
            return Response({'success': False, 'error': '未知的反馈类型'}, status=status.HTTP_400_BAD_REQUEST)

        weight_value = data.get('weight', FEEDBACK_DEFAULT_WEIGHT)
        normalized_weight = _normalize_feedback_weight(weight_value)
        if normalized_weight <= 0:
            normalized_weight = FEEDBACK_DEFAULT_WEIGHT

        metadata = data.get('metadata')
        if isinstance(metadata, str):
            try:
                metadata_candidate = json.loads(metadata)
                if isinstance(metadata_candidate, dict):
                    metadata = metadata_candidate
            except (json.JSONDecodeError, TypeError, ValueError):
                metadata = {'raw': metadata}

        extra_fields = {}
        for candidate_key in ('source', 'slot', 'section', 'position', 'query'):
            if candidate_key in data and data[candidate_key] not in (None, ''):
                extra_fields[candidate_key] = data[candidate_key]

        if isinstance(metadata, dict):
            extra_fields.update(metadata)
            metadata_payload = extra_fields
        else:
            metadata_payload = extra_fields or None

        _record_recommendation_feedback(
            user_id,
            work_id,
            event_type,
            weight_delta=normalized_weight,
            metadata=metadata_payload
        )

        return Response({'success': True})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _get_user_preference_scores(user_id):
    """
    获取用户偏好分数，结合用户表属性和行为数据
    返回: (category_scores, tag_scores, tag_display_map, has_personal_signal)
    """
    from .common import (
        connection, json, FEEDBACK_RETENTION_DAYS, 
        FEEDBACK_EVENT_COLLECT, FEEDBACK_EVENT_READ, 
        FEEDBACK_EVENT_SUBSCRIBE, FEEDBACK_EVENT_VOTE,
        _parse_tags_field, _normalize_tag
    )
    from datetime import datetime, timedelta
    
    category_scores = {}
    tag_scores = {}
    tag_display_map = {}
    has_personal_signal = False
    
    with connection.cursor() as cursor:
        # 1. 获取用户基本信息
        cursor.execute("""
            SELECT u.role, u.create_time, r.nickname, r.balance,
                   a.pen_name, a.intro, a.identity_status
            FROM users u
            LEFT JOIN readers r ON u.user_id = r.reader_id
            LEFT JOIN authors a ON u.user_id = a.author_id
            WHERE u.user_id = %s
        """, [user_id])
        user_info = cursor.fetchone()
        
        if not user_info:
            return {}, {}, {}, False
            
        role, create_time, nickname, balance, pen_name, author_intro, identity_status = user_info
        
        # 2. 获取用户行为反馈数据
        cutoff_time = datetime.utcnow() - timedelta(days=FEEDBACK_RETENTION_DAYS)
        cursor.execute("""
            SELECT rf.work_id, rf.event_type, rf.weight, rf.metadata,
                   w.category_id, w.tags
            FROM user_recommendation_feedback rf
            JOIN works w ON rf.work_id = w.work_id
            WHERE rf.user_id = %s AND rf.event_time >= %s
            ORDER BY rf.weight DESC
        """, [user_id, cutoff_time])
        
        feedback_data = cursor.fetchall()
        
        # 3. 获取用户的收藏、阅读、订阅、投票等行为数据
        cursor.execute("""
            SELECT 
                c.work_id, w.category_id, w.tags, 'collection' as action_type,
                3.0 as weight, c.collect_time as action_time
            FROM collections c
            JOIN works w ON c.work_id = w.work_id
            WHERE c.reader_id = %s
            UNION ALL
            SELECT 
                ch.work_id, w.category_id, w.tags, 'reading' as action_type,
                1.5 as weight, rr.read_time as action_time
            FROM reading_records rr
            JOIN chapters ch ON rr.chapter_id = ch.chapter_id
            JOIN works w ON ch.work_id = w.work_id
            WHERE rr.reader_id = %s AND rr.is_finished = 1
            UNION ALL
            SELECT 
                s.work_id, w.category_id, w.tags, 'subscription' as action_type,
                3.0 as weight, s.sub_time as action_time
            FROM subscriptions s
            JOIN works w ON s.work_id = w.work_id
            WHERE s.reader_id = %s
            UNION ALL
            SELECT 
                v.work_id, w.category_id, w.tags, 'vote' as action_type,
                2.5 as weight, v.vote_time as action_time
            FROM votes v
            JOIN works w ON v.work_id = w.work_id
            WHERE v.reader_id = %s
            ORDER BY weight DESC
            LIMIT 100
        """, [user_id, user_id, user_id, user_id])
        
        behavior_data = cursor.fetchall()
        
        # 4. 获取用户的搜索历史作为兴趣参考
        cursor.execute("""
            SELECT keyword, search_type
            FROM search_records
            WHERE reader_id = %s
            ORDER BY search_time DESC
            LIMIT 20
        """, [user_id])
        
        search_history = cursor.fetchall()
        
    # 5. 计算分类偏好分数
    all_data = list(feedback_data) + list(behavior_data)
    
    for work_id, category_id, tags_field, *rest in all_data:
        if not category_id:
            continue
            
        # 处理不同数据格式
        if len(rest) >= 4 and rest[0] in (FEEDBACK_EVENT_COLLECT, FEEDBACK_EVENT_READ, FEEDBACK_EVENT_SUBSCRIBE, FEEDBACK_EVENT_VOTE):
            # 反馈数据格式
            event_type, weight, metadata = rest[0], rest[1], rest[2]
        else:
            # 行为数据格式
            action_type, weight, action_time = rest[0], rest[1], rest[2]
            event_type = action_type
            
        if weight > 0:
            category_scores[category_id] = category_scores.get(category_id, 0) + weight
            has_personal_signal = True
            
            # 处理标签
            tags = _parse_tags_field(tags_field)
            for tag in tags:
                normalized_tag = _normalize_tag(tag)
                if normalized_tag:
                    tag_scores[normalized_tag] = tag_scores.get(normalized_tag, 0) + weight
                    tag_display_map[normalized_tag] = tag
    
    # 6. 基于用户角色和属性调整偏好
    if role == 2:  # 作者
        # 作者可能更关注创作相关的分类
        if identity_status == 1:  # 已认证作者
            has_personal_signal = True
    
    # 7. 基于搜索历史增强偏好
    for keyword, search_type in search_history:
        keyword_lower = keyword.lower()
        
        # 检查关键词是否匹配标签
        for tag_key in tag_scores:
            if keyword_lower in tag_key or tag_key in keyword_lower:
                tag_scores[tag_key] = tag_scores.get(tag_key, 0) + 0.5
        
        # 搜索类型调整
        if search_type == 1:  # 作品搜索
            has_personal_signal = True
    
    # 8. 归一化分数
    max_category_score = max(category_scores.values()) if category_scores else 1
    max_tag_score = max(tag_scores.values()) if tag_scores else 1
    
    if max_category_score > 0:
        category_scores = {k: v/max_category_score for k, v in category_scores.items()}
    if max_tag_score > 0:
        tag_scores = {k: v/max_tag_score for k, v in tag_scores.items()}
    
    return category_scores, tag_scores, tag_display_map, has_personal_signal


def _build_favorite_type_recommendations(category_scores, tag_scores, top_categories, top_tag_keys, limit=9):
    """
    基于用户偏好构建推荐作品列表
    """
    from .common import _fetch_candidate_works, _parse_tags_field
    
    if not category_scores and not tag_scores:
        return []
    
    candidate_works = []
    used_ids = set()
    
    # 1. 基于偏好分类获取作品
    if top_categories:
        category_works = _fetch_candidate_works(top_categories, limit=limit)
        for work in category_works:
            if work['work_id'] not in used_ids:
                candidate_works.append(work)
                used_ids.add(work['work_id'])
    
    # 2. 基于偏好标签获取作品
    if top_tag_keys and len(candidate_works) < limit:
        remaining_limit = limit - len(candidate_works)
        
        with connection.cursor() as cursor:
            # 构建标签匹配查询
            tag_conditions = []
            params = []
            
            for tag in top_tag_keys:
                tag_conditions.append("w.tags LIKE %s")
                params.append(f'%"{tag}"%')
            
            if tag_conditions:
                tag_query = " OR ".join(tag_conditions)
                cursor.execute(f"""
                    SELECT w.work_id, w.title, w.cover_url, w.intro, w.tags,
                           w.category_id, COALESCE(c.name, '') AS category_name,
                           COALESCE(w.read_count, 0) AS read_count,
                           COALESCE(w.collect_count, 0) AS collect_count,
                           COALESCE(w.vote_count, 0) AS vote_count,
                           w.update_time,
                           COALESCE(a.pen_name, r.nickname, u.username, '') AS author_name
                    FROM works w
                    LEFT JOIN authors a ON w.author_id = a.author_id
                    LEFT JOIN readers r ON w.author_id = r.reader_id
                    LEFT JOIN users u ON w.author_id = u.user_id
                    LEFT JOIN categories c ON w.category_id = c.category_id
                    WHERE w.status IN (1, 2) AND ({tag_query})
                    ORDER BY w.vote_count DESC, w.collect_count DESC
                    LIMIT %s
                """, params + [remaining_limit * 2])  # 获取更多候选以便筛选
                
                from .common import _serialize_work_row
                for row in cursor.fetchall():
                    work = _serialize_work_row(row)
                    if work['work_id'] not in used_ids:
                        candidate_works.append(work)
                        used_ids.add(work['work_id'])
                        if len(candidate_works) >= limit:
                            break
    
    return candidate_works[:limit]


def _fetch_search_based_recommendations(user_id, fallback_categories=None, limit=8, exclude_ids=None):
    """
    基于用户搜索历史获取推荐作品
    """
    from .common import _fetch_user_search_history, _fetch_candidate_works, _parse_tags_field, _serialize_work_row
    
    search_history = _fetch_user_search_history(user_id, limit=10)
    if not search_history:
        return [], False
    
    exclude_ids = set(exclude_ids or [])
    recommended_works = []
    used_ids = set(exclude_ids)
    
    with connection.cursor() as cursor:
        for search_item in search_history:
            if len(recommended_works) >= limit:
                break
                
            keyword = search_item['keyword']
            search_type = search_item['search_type']
            
            if search_type == 1:  # 作品搜索
                # 在标题、简介、标签中搜索关键词
                cursor.execute("""
                    SELECT w.work_id, w.title, w.cover_url, w.intro, w.tags,
                           w.category_id, COALESCE(c.name, '') AS category_name,
                           COALESCE(w.read_count, 0) AS read_count,
                           COALESCE(w.collect_count, 0) AS collect_count,
                           COALESCE(w.vote_count, 0) AS vote_count,
                           w.update_time,
                           COALESCE(a.pen_name, r.nickname, u.username, '') AS author_name
                    FROM works w
                    LEFT JOIN authors a ON w.author_id = a.author_id
                    LEFT JOIN readers r ON w.author_id = r.reader_id
                    LEFT JOIN users u ON w.author_id = u.user_id
                    LEFT JOIN categories c ON w.category_id = c.category_id
                    WHERE w.status IN (1, 2) 
                    AND (w.title LIKE %s OR w.intro LIKE %s OR w.tags LIKE %s)
                    ORDER BY w.vote_count DESC, w.collect_count DESC
                    LIMIT 5
                """, [f'%{keyword}%', f'%{keyword}%', f'%{keyword}%'])
                
                for row in cursor.fetchall():
                    work = _serialize_work_row(row)
                    if work['work_id'] not in used_ids:
                        recommended_works.append(work)
                        used_ids.add(work['work_id'])
                        if len(recommended_works) >= limit:
                            break
    
    # 如果搜索结果不足，使用回退分类
    if len(recommended_works) < limit and fallback_categories:
        fallback_works = _fetch_candidate_works(fallback_categories, 
                                              limit=limit-len(recommended_works), 
                                              exclude_ids=used_ids)
        recommended_works.extend(fallback_works)
    
    return recommended_works[:limit], True


def _build_favorite_rank_recommendations(rank_categories, limit_per_category=3, exclude_ids=None):
    """
    基于排行榜构建推荐作品
    """
    from .common import _fetch_candidate_works
    
    if not rank_categories:
        return []
    
    exclude_ids = set(exclude_ids or [])
    recommended_works = []
    used_ids = set(exclude_ids)
    
    # 为每个分类获取排行榜作品
    for category_id in rank_categories:
        if len(recommended_works) >= limit_per_category * len(rank_categories):
            break
            
        category_works = _fetch_candidate_works([category_id], 
                                              limit=limit_per_category, 
                                              exclude_ids=used_ids)
        recommended_works.extend(category_works)
        used_ids.update({work['work_id'] for work in category_works})
    
    return recommended_works

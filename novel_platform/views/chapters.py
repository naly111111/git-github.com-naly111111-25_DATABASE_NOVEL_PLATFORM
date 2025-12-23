from .common import (
    connection,
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
    MESSAGE_TYPE_WORK_UPDATE,
    USER_ACTION_TARGET_WORK,
    USER_ACTION_TARGET_CHAPTER,
    _get_user_subscription_status,
    calculate_chapter_cost,
    _record_user_action,
    _user_permission_allowed,
    _get_work_moderation,
    _calculate_word_count,
    _to_bool,
    _user_has_subscription,
    _record_chapter_reading,
    _create_message,
)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_chapters(request, work_id):
    try:
        user_id = request.user.user_id
 
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT title, author_id 
                FROM works 
                WHERE work_id = %s
            """, [work_id])
 
            work_data = cursor.fetchone()
            if not work_data:
                return Response({'success': False, 'error': '作品不存在'},
                                status=status.HTTP_404_NOT_FOUND)
 
            work_title, author_id = work_data
            is_author = (author_id == user_id)

            has_full_subscription = False
            subscribed_chapters = set()
            if not is_author:
                has_full_subscription, subscribed_chapters = _get_user_subscription_status(user_id, work_id)
 
            if is_author:
                cursor.execute("""
                    SELECT chapter_id, title, content, intro, word_count, is_free, status,
                           chapter_order, create_time, publish_time
                    FROM chapters 
                    WHERE work_id = %s 
                    ORDER BY chapter_order ASC, create_time ASC
                """, [work_id])
            else:
                cursor.execute("""
                    SELECT chapter_id, title, intro, word_count, is_free, status,
                           chapter_order, publish_time
                    FROM chapters 
                    WHERE work_id = %s AND status = 1
                    ORDER BY chapter_order ASC, publish_time ASC, chapter_id ASC
                """, [work_id])
 
            chapters = []
            for row in cursor.fetchall():
                if is_author:
                    chapter_word_count = row[4] or 0
                    cost = calculate_chapter_cost(chapter_word_count)
                    chapters.append({
                        'chapter_id': row[0],
                        'title': row[1],
                        'content': row[2],
                        'intro': row[3],
                        'word_count': chapter_word_count,
                        'is_free': bool(row[5]),
                        'status': row[6],
                        'chapter_order': row[7],
                        'create_time': row[8].isoformat() if row[8] else None,
                        'publish_time': row[9].isoformat() if row[9] else None,
                        'cost': cost,
                        'is_subscribed': True
                    })
                else:
                    chapter_word_count = row[3] or 0
                    is_free = bool(row[4])
                    is_subscribed = has_full_subscription or row[0] in subscribed_chapters
                    cost = calculate_chapter_cost(chapter_word_count)
                    chapters.append({
                        'chapter_id': row[0],
                        'title': row[1],
                        'intro': row[2],
                        'word_count': chapter_word_count,
                        'is_free': is_free,
                        'status': row[5],
                        'chapter_order': row[6],
                        'publish_time': row[7].isoformat() if row[7] else None,
                        'cost': cost,
                        'is_subscribed': is_subscribed
                    })
 
            _record_user_action(
                user_id,
                'view_chapter_list',
                USER_ACTION_TARGET_WORK,
                work_id,
                detail=f"查看作品《{work_title}》章节列表",
                request=request,
                extra={'is_author': is_author}
            )

            return Response({
                'success': True,
                'chapters': chapters,
                'work_title': work_title,
                'is_author': is_author,
                'has_full_subscription': has_full_subscription,
                'subscribed_chapter_ids': list(subscribed_chapters)
            })
             
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_chapter(request, work_id):
    try:
        data = request.data
        user_id = request.user.user_id
        
        # 验证必填字段
        title = data.get('title', '').strip()
        content = data.get('content', '').strip()
        
        if not title:
            return Response({'success': False, 'error': '章节标题不能为空'}, 
                          status=status.HTTP_400_BAD_REQUEST)
        
        if not content:
            return Response({'success': False, 'error': '章节内容不能为空'}, 
                          status=status.HTTP_400_BAD_REQUEST)
        
        with connection.cursor() as cursor:
            # 检查作品是否属于当前用户
            cursor.execute("""
                SELECT work_id FROM works 
                WHERE work_id = %s AND author_id = %s
            """, [work_id, user_id])
            
            if not cursor.fetchone():
                return Response({'success': False, 'error': '作品不存在或无权限'}, 
                              status=status.HTTP_404_NOT_FOUND)
            
            if not _user_permission_allowed(user_id, 'can_publish'):
                return Response({'success': False, 'error': '您的账号已被限制更新作品，请联系管理员'}, status=status.HTTP_403_FORBIDDEN)

            moderation = _get_work_moderation(work_id)
            if moderation.get('updates_blocked'):
                return Response({'success': False, 'error': '该作品已被管理员禁止更新'}, status=status.HTTP_403_FORBIDDEN)
            if moderation.get('chapters_blocked'):
                return Response({'success': False, 'error': '该作品章节已被管理员封禁'}, status=status.HTTP_403_FORBIDDEN)

            # 获取下一个章节序号
            cursor.execute("""
                SELECT COALESCE(MAX(chapter_order), 0) + 1 
                FROM chapters WHERE work_id = %s
            """, [work_id])
            next_order = cursor.fetchone()[0]
            
            word_count = _calculate_word_count(content)
            is_free = 1 if _to_bool(data.get('is_free'), True) else 0

            cursor.execute("""
                INSERT INTO chapters (work_id, title, content, intro, word_count, is_free,
                                    chapter_order, status, create_time, update_time)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 0, NOW(), NOW())
            """, [
                work_id,
                title,
                content,
                data.get('intro', ''),
                word_count,
                is_free,
                next_order
            ])
 
            chapter_id = cursor.lastrowid
            detail = f"创建章节《{title}》"
            _record_user_action(
                user_id,
                'create_chapter',
                USER_ACTION_TARGET_CHAPTER,
                chapter_id,
                detail=detail,
                request=request,
                extra={
                    'work_id': work_id,
                    'is_free': bool(is_free),
                    'word_count': word_count
                }
            )
            return Response({'success': True, 'chapter_id': chapter_id})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['GET', 'PUT'])
@permission_classes([IsAuthenticated])
def update_chapter(request, work_id, chapter_id):
    try:
        user_id = request.user.user_id
        update_recipient_ids = set()
        chapter_title_new = None
        chapter_published_now = False
 
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT title, author_id 
                FROM works 
                WHERE work_id = %s
            """, [work_id])

            work_row = cursor.fetchone()
            if not work_row:
                return Response({'success': False, 'error': '作品不存在'},
                                status=status.HTTP_404_NOT_FOUND)

            work_title, author_id = work_row
            is_author = (author_id == user_id)
 
            cursor.execute("""
                SELECT chapter_id, title, content, intro, word_count, is_free, status,
                       chapter_order, create_time, publish_time
                FROM chapters
                WHERE chapter_id = %s AND work_id = %s
            """, [chapter_id, work_id])
 
            chapter_row = cursor.fetchone()
            if not chapter_row:
                return Response({'success': False, 'error': '章节不存在'},
                                status=status.HTTP_404_NOT_FOUND)
 
            chapter_status = chapter_row[6]
            is_free = bool(chapter_row[5])
            word_count = chapter_row[4] or 0
            moderation = _get_work_moderation(work_id)
 
            if request.method == 'GET':
                if not is_author and chapter_status != 1:
                    return Response({'success': False, 'error': '章节不存在或未发布'},
                                    status=status.HTTP_404_NOT_FOUND)
 
                is_subscribed = False
                if not is_author and not is_free:
                    is_subscribed = _user_has_subscription(user_id, work_id, chapter_id)
 
                cost = calculate_chapter_cost(word_count)
                can_read = is_author or is_free or is_subscribed
 
                chapter = {
                    'chapter_id': chapter_row[0],
                    'title': chapter_row[1],
                    'content': chapter_row[2] if can_read else '',
                    'intro': chapter_row[3],
                    'word_count': word_count,
                    'is_free': is_free,
                    'status': chapter_status,
                    'chapter_order': chapter_row[7],
                    'create_time': chapter_row[8].isoformat() if chapter_row[8] else None,
                    'publish_time': chapter_row[9].isoformat() if chapter_row[9] else None
                }
 
                response_payload = {
                    'success': True,
                    'chapter': chapter,
                    'is_author': is_author,
                    'is_subscribed': is_author or is_subscribed,
                    'can_read': can_read,
                    'cost': cost
                }
 
                if not can_read and not is_free:
                    response_payload['message'] = '该章节为付费章节，请先订阅后再阅读'
                elif not is_author and can_read:
                    _record_chapter_reading(user_id, work_id, chapter_id)
 
                detail = f"查看章节《{chapter_row[1]}》详情"
                _record_user_action(
                    user_id,
                    'view_chapter_detail',
                    USER_ACTION_TARGET_CHAPTER,
                    chapter_id,
                    detail=detail,
                    request=request,
                    extra={
                        'work_id': work_id,
                        'can_read': can_read,
                        'is_author': is_author
                    }
                )

                return Response(response_payload)
 
            # PUT 请求权限与限制校验
            if not is_author:
                return Response({'success': False, 'error': '章节不存在或无权限'},
                                status=status.HTTP_403_FORBIDDEN)

            if not _user_permission_allowed(user_id, 'can_publish'):
                return Response({'success': False, 'error': '您的账号更新作品的权限已被暂停'},
                                status=status.HTTP_403_FORBIDDEN)

            if moderation.get('updates_blocked'):
                return Response({'success': False, 'error': '该作品已被管理员禁止更新'},
                                status=status.HTTP_403_FORBIDDEN)

            if moderation.get('chapters_blocked'):
                return Response({'success': False, 'error': '该作品章节已被管理员封禁'},
                                status=status.HTTP_403_FORBIDDEN)
 
            data = request.data
            new_status = data.get('status', chapter_status)
            try:
                new_status_int = int(new_status)
            except (TypeError, ValueError):
                new_status_int = chapter_status
            new_content = data.get('content')
            if new_content is None:
                new_content = chapter_row[2]
            new_word_count = _calculate_word_count(new_content)
            new_is_free = 1 if _to_bool(data.get('is_free'), is_free) else 0
            chapter_title_new = data.get('title', chapter_row[1])
 
            cursor.execute("""
                UPDATE chapters 
                SET title = %s, content = %s, intro = %s, word_count = %s,
                    is_free = %s, status = %s, update_time = NOW(),
                    publish_time = CASE WHEN %s = 1 THEN COALESCE(publish_time, NOW()) ELSE publish_time END
                WHERE chapter_id = %s AND work_id = %s
            """, [
                chapter_title_new,
                new_content,
                data.get('intro', chapter_row[3] or ''),
                new_word_count,
                new_is_free,
                new_status_int,
                new_status_int,
                chapter_id,
                work_id
            ])

            chapter_published_now = (chapter_status != 1 and new_status_int == 1)
            if chapter_published_now:
                cursor.execute(
                    "SELECT DISTINCT reader_id FROM collections WHERE work_id = %s",
                    [work_id]
                )
                for row in cursor.fetchall():
                    recipient_id = row[0]
                    if recipient_id and recipient_id not in (user_id, author_id):
                        update_recipient_ids.add(recipient_id)

                cursor.execute(
                    "SELECT DISTINCT reader_id FROM subscriptions WHERE work_id = %s",
                    [work_id]
                )
                for row in cursor.fetchall():
                    recipient_id = row[0]
                    if recipient_id and recipient_id not in (user_id, author_id):
                        update_recipient_ids.add(recipient_id)
 
        detail = f"更新章节《{chapter_title_new or chapter_row[1]}》"
        _record_user_action(
            user_id,
            'update_chapter',
            USER_ACTION_TARGET_CHAPTER,
            chapter_id,
            detail=detail,
            request=request,
            extra={
                'work_id': work_id,
                'status': new_status_int,
                'is_free': bool(new_is_free),
                'word_count': new_word_count
            }
        )

        if chapter_published_now and update_recipient_ids:
            work_title_display = work_title or f'作品{work_id}'
            chapter_title_display = chapter_title_new or chapter_row[1] or f'章节{chapter_id}'
            message_content = (
                f"您关注的作品《{work_title_display}》更新了新章节《{chapter_title_display}》，快去阅读吧！"
            )
            for recipient_id in update_recipient_ids:
                _create_message(
                    recipient_id=recipient_id,
                    message_type=MESSAGE_TYPE_WORK_UPDATE,
                    content=message_content,
                    related_type=3,
                    related_id=chapter_id,
                    sender_id=user_id
                )

        return Response({'success': True, 'message': '章节更新成功'})
 
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)



@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def delete_chapter(request, work_id, chapter_id):
    try:
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            # 检查章节是否属于当前用户
            cursor.execute("""
                SELECT c.chapter_id FROM chapters c
                JOIN works w ON c.work_id = w.work_id
                WHERE c.chapter_id = %s AND c.work_id = %s AND w.author_id = %s
            """, [chapter_id, work_id, user_id])
            
            if not cursor.fetchone():
                return Response({'success': False, 'error': '章节不存在或无权限'}, 
                              status=status.HTTP_404_NOT_FOUND)
            
            # 删除章节
            cursor.execute("DELETE FROM chapters WHERE chapter_id = %s", [chapter_id])
            
            detail = f"删除章节 {chapter_id}"
            _record_user_action(
                user_id,
                'delete_chapter',
                USER_ACTION_TARGET_CHAPTER,
                chapter_id,
                detail=detail,
                request=request,
                extra={'work_id': work_id}
            )
            return Response({'success': True, 'message': '章节删除成功'})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

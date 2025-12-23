from .common import (
    connection,
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
    MESSAGE_TYPE_COMMENT_REPLY,
    USER_ACTION_TARGET_COMMENT,
    _user_permission_allowed,
    _ensure_comment_likes_table,
    _record_user_action,
    _get_user_display_name,
    _create_message,
)

def _build_comment_tree(rows, root_ids):
    comment_map = {}
    order_map = {cid: idx for idx, cid in enumerate(root_ids)}

    for row in rows:
        comment_id = row[0]
        comment_map[comment_id] = {
            'comment_id': comment_id,
            'reader_id': row[1],
            'chapter_id': row[2],
            'content': row[3],
            'parent_id': row[4],
            'create_time': row[5].isoformat() if row[5] else None,
            'like_count': int(row[6] or 0),
            'liked': bool(row[7]),
            'reader_name': row[8] or '匿名读者',
            'avatar_url': row[9],
            'replies': []
        }

    for comment in comment_map.values():
        parent_id = comment['parent_id']
        if parent_id and parent_id in comment_map:
            comment_map[parent_id]['replies'].append(comment)

    for comment in comment_map.values():
        if comment['replies']:
            comment['replies'].sort(key=lambda item: (item['create_time'] or '', item['comment_id']))

    roots = []
    for cid in root_ids:
        root_comment = comment_map.get(cid)
        if root_comment:
            roots.append(root_comment)

    return roots


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_work_comments(request, work_id):
    try:
        user_id = request.user.user_id
        comment_type = request.GET.get('type')
        page = max(int(request.GET.get('page', 1) or 1), 1)
        page_size = int(request.GET.get('page_size', 10) or 10)
        page_size = max(1, min(page_size, 50))

        with connection.cursor() as cursor:
            cursor.execute("SELECT title, author_id FROM works WHERE work_id = %s", [work_id])
            work_row = cursor.fetchone()
            if not work_row:
                return Response({'success': False, 'error': '作品不存在'}, status=status.HTTP_404_NOT_FOUND)
            work_title, author_id = work_row

        if comment_type:
            _record_user_action(
                user_id,
                'view_comments_public',
                USER_ACTION_TARGET_COMMENT,
                work_id,
                detail=f"查看作品《{work_title}》公开评论",
                request=request,
                extra={'type': comment_type, 'page': page, 'page_size': page_size}
            )
            return _get_public_comments(request, work_id, user_id, comment_type, page, page_size)

        _record_user_action(
            user_id,
            'view_comments_manage',
            USER_ACTION_TARGET_COMMENT,
            work_id,
            detail=f"管理作品《{work_title}》评论",
            request=request,
            extra={'page': page, 'page_size': page_size}
        )
        return _get_manage_comments(request, work_id, user_id, author_id, work_title, page, page_size)

    except ValueError:
        return Response({'success': False, 'error': '参数格式错误'}, status=status.HTTP_400_BAD_REQUEST)
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _get_public_comments(request, work_id, user_id, comment_type, page, page_size):
    chapter_id = request.GET.get('chapter_id')
    chapter_param = None

    if comment_type == 'chapter':
        if not chapter_id:
            return Response({'success': False, 'error': 'chapter_id 参数缺失'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            chapter_param = int(chapter_id)
        except (TypeError, ValueError):
            return Response({'success': False, 'error': 'chapter_id 格式错误'}, status=status.HTTP_400_BAD_REQUEST)

    conditions = ["c.work_id = %s", "c.status = 1"]
    params = [work_id]

    if comment_type == 'chapter':
        conditions.append("c.chapter_id = %s")
        params.append(chapter_param)
    else:
        conditions.append("c.chapter_id IS NULL")

    root_conditions = conditions + ["c.parent_id IS NULL"]
    root_where = " AND ".join(root_conditions)

    offset = (page - 1) * page_size

    _ensure_comment_likes_table()

    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM comments c WHERE {root_where}", params)
        total_row = cursor.fetchone()
        total = int(total_row[0]) if total_row and total_row[0] is not None else 0

        cursor.execute(
            f"""
            SELECT c.comment_id
            FROM comments c
            WHERE {root_where}
            ORDER BY c.create_time DESC, c.comment_id DESC
            LIMIT %s OFFSET %s
            """,
            params + [page_size, offset]
        )
        root_ids = [row[0] for row in cursor.fetchall()]

        if not root_ids:
            return Response({
                'success': True,
                'comments': [],
                'total': total
            })

        placeholders = ','.join(['%s'] * len(root_ids))
        data_params = [user_id] + root_ids + root_ids

        cursor.execute(
            f"""
            SELECT c.comment_id, c.reader_id, c.chapter_id, c.content, c.parent_id,
                   c.create_time,
                   COALESCE(cl.like_count, 0) AS like_count,
                   CASE WHEN lk.reader_id IS NULL THEN 0 ELSE 1 END AS liked,
                   COALESCE(r.nickname, u.username, '') AS reader_name,
                   r.avatar_url
            FROM comments c
            LEFT JOIN readers r ON c.reader_id = r.reader_id
            LEFT JOIN users u ON c.reader_id = u.user_id
            LEFT JOIN (
                SELECT comment_id, COUNT(*) AS like_count
                FROM comment_likes
                GROUP BY comment_id
            ) cl ON c.comment_id = cl.comment_id
            LEFT JOIN comment_likes lk ON c.comment_id = lk.comment_id AND lk.reader_id = %s
            WHERE c.comment_id IN ({placeholders}) OR c.parent_id IN ({placeholders})
            ORDER BY c.create_time ASC, c.comment_id ASC
            """,
            data_params
        )

        rows = cursor.fetchall()

    comments = _build_comment_tree(rows, root_ids)
    has_more = (offset + len(root_ids)) < total

    return Response({
        'success': True,
        'comments': comments,
        'total': total,
        'has_more': has_more
    })


def _get_manage_comments(request, work_id, user_id, author_id, work_title, page, page_size):
    if user_id != author_id:
        return Response({'success': False, 'error': '无权查看该作品评论'}, status=status.HTTP_403_FORBIDDEN)

    status_filter = request.GET.get('status')
    conditions = ["c.work_id = %s"]
    params = [work_id]

    if status_filter not in (None, ''):
        conditions.append("c.status = %s")
        params.append(status_filter)

    where_clause = " AND ".join(conditions)
    offset = (page - 1) * page_size

    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM comments c WHERE {where_clause}", params)
        total_row = cursor.fetchone()
        total = int(total_row[0]) if total_row and total_row[0] is not None else 0

        cursor.execute(
            f"""
            SELECT c.comment_id, c.content, c.status, c.create_time,
                   COALESCE(r.nickname, u.username, '') AS reader_name,
                   r.avatar_url,
                   c.chapter_id,
                   c.parent_id
            FROM comments c
            LEFT JOIN readers r ON c.reader_id = r.reader_id
            LEFT JOIN users u ON c.reader_id = u.user_id
            WHERE {where_clause}
            ORDER BY c.create_time DESC, c.comment_id DESC
            LIMIT %s OFFSET %s
            """,
            params + [page_size, offset]
        )

        comments = []
        for row in cursor.fetchall():
            comments.append({
                'comment_id': row[0],
                'content': row[1],
                'status': row[2],
                'create_time': row[3].isoformat() if row[3] else None,
                'username': row[4],
                'user_avatar': row[5],
                'chapter_id': row[6],
                'parent_id': row[7]
            })

    return Response({
        'success': True,
        'comments': comments,
        'total': total,
        'work_title': work_title
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_comment(request, work_id):
    try:
        user_id = request.user.user_id
        data = request.data or {}
        content = (data.get('content') or '').strip()
        if len(content) < 3:
            return Response({'success': False, 'error': '评论内容不能少于3个字符'}, status=status.HTTP_400_BAD_REQUEST)

        if not _user_permission_allowed(user_id, 'can_comment'):
            return Response({'success': False, 'error': '您的账号评论功能已被管理员暂停'}, status=status.HTTP_403_FORBIDDEN)

        chapter_id = data.get('chapter_id')
        parent_id = data.get('parent_id')
        chapter_value = None
        parent_value = None
        parent_reader_id = None

        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT title, author_id
                FROM works
                WHERE work_id = %s
            """, [work_id])
            work_row = cursor.fetchone()
            if not work_row:
                return Response({'success': False, 'error': '作品不存在'}, status=status.HTTP_404_NOT_FOUND)

            work_title, work_author_id = work_row

            if chapter_id not in (None, '', 'null'):
                try:
                    chapter_value = int(chapter_id)
                except (TypeError, ValueError):
                    return Response({'success': False, 'error': '章节参数错误'}, status=status.HTTP_400_BAD_REQUEST)

                cursor.execute("""
                    SELECT chapter_id, status
                    FROM chapters
                    WHERE chapter_id = %s AND work_id = %s
                """, [chapter_value, work_id])
                chapter_row = cursor.fetchone()
                if not chapter_row or chapter_row[1] != 1:
                    return Response({'success': False, 'error': '章节不存在或未发布'}, status=status.HTTP_400_BAD_REQUEST)

            if parent_id not in (None, ''):
                try:
                    parent_value = int(parent_id)
                except (TypeError, ValueError):
                    return Response({'success': False, 'error': '回复目标错误'}, status=status.HTTP_400_BAD_REQUEST)

                cursor.execute("""
                    SELECT comment_id, chapter_id, reader_id
                    FROM comments
                    WHERE comment_id = %s AND work_id = %s AND status = 1
                """, [parent_value, work_id])
                parent_row = cursor.fetchone()
                if not parent_row:
                    return Response({'success': False, 'error': '回复目标不存在'}, status=status.HTTP_404_NOT_FOUND)

                if chapter_value is None:
                    chapter_value = parent_row[1]
                parent_reader_id = parent_row[2]

            cursor.execute("""
                INSERT INTO comments (reader_id, work_id, chapter_id, content, parent_id, create_time, status)
                VALUES (%s, %s, %s, %s, %s, NOW(), 1)
            """, [user_id, work_id, chapter_value, content, parent_value])

            comment_id = cursor.lastrowid

            cursor.execute("""
                SELECT c.comment_id, c.reader_id, c.chapter_id, c.content, c.parent_id,
                       c.create_time,
                       COALESCE(r.nickname, u.username, '') AS reader_name,
                       r.avatar_url
                    FROM comments c
                    LEFT JOIN readers r ON c.reader_id = r.reader_id
                    LEFT JOIN users u ON c.reader_id = u.user_id
                    WHERE c.comment_id = %s
                """, [comment_id])

            row = cursor.fetchone()

        comment_data = None
        if row:
            comment_data = {
                'comment_id': row[0],
                'reader_id': row[1],
                'chapter_id': row[2],
                'content': row[3],
                'parent_id': row[4],
                'create_time': row[5].isoformat() if row[5] else None,
                'like_count': 0,
                'liked': False,
                'reader_name': row[6] or '匿名读者',
                'avatar_url': row[7],
                'replies': []
            }

        excerpt = content[:60] + ('...' if len(content) > 60 else '')
        _record_user_action(
            user_id,
            'create_comment',
            USER_ACTION_TARGET_COMMENT,
            comment_id,
            detail=f"发表评论，作品 {work_id}",
            request=request,
            extra={
                'work_id': work_id,
                'chapter_id': chapter_value,
                'parent_id': parent_value,
                'excerpt': excerpt
            }
        )

        work_title_display = work_title or f'作品{work_id}'
        excerpt_for_message = excerpt or '新评论'
        reader_name = _get_user_display_name(user_id) or f'用户{user_id}'

        notified_users = set()

        if parent_reader_id and parent_reader_id != user_id:
            message_content = f"读者「{reader_name}」回复了你的评论：{excerpt_for_message}"
            _create_message(
                recipient_id=parent_reader_id,
                message_type=MESSAGE_TYPE_COMMENT_REPLY,
                content=message_content,
                related_type=4,
                related_id=comment_id,
                sender_id=user_id
            )
            notified_users.add(parent_reader_id)

        if work_author_id and work_author_id not in (user_id,):
            if work_author_id not in notified_users:
                message_content = f"读者「{reader_name}」在作品《{work_title_display}》发表了新的评论：{excerpt_for_message}"
                _create_message(
                    recipient_id=work_author_id,
                    message_type=MESSAGE_TYPE_COMMENT_REPLY,
                    content=message_content,
                    related_type=4,
                    related_id=comment_id,
                    sender_id=user_id
                )

        return Response({'success': True, 'comment': comment_data})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def like_comment(request, work_id, comment_id):
    try:
        user_id = request.user.user_id
        _ensure_comment_likes_table()

        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT comment_id
                FROM comments
                WHERE comment_id = %s AND work_id = %s AND status = 1
            """, [comment_id, work_id])
            if not cursor.fetchone():
                return Response({'success': False, 'error': '评论不存在'}, status=status.HTTP_404_NOT_FOUND)

            cursor.execute("""
                SELECT like_id
                FROM comment_likes
                WHERE comment_id = %s AND reader_id = %s
            """, [comment_id, user_id])
            existing = cursor.fetchone()

            if existing:
                cursor.execute("DELETE FROM comment_likes WHERE like_id = %s", [existing[0]])
                liked = False
            else:
                cursor.execute("""
                    INSERT INTO comment_likes (comment_id, reader_id, like_time)
                    VALUES (%s, %s, NOW())
                """, [comment_id, user_id])
                liked = True

            cursor.execute("SELECT COUNT(*) FROM comment_likes WHERE comment_id = %s", [comment_id])
            count_row = cursor.fetchone()
            like_count = int(count_row[0]) if count_row and count_row[0] is not None else 0

        _record_user_action(
            user_id,
            'toggle_like_comment',
            USER_ACTION_TARGET_COMMENT,
            comment_id,
            detail=('点赞评论' if liked else '取消点赞评论'),
            request=request,
            extra={
                'work_id': work_id,
                'liked': liked,
                'like_count': like_count
            }
        )

        return Response({'success': True, 'like_count': like_count, 'liked': liked})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['PUT'])
@permission_classes([IsAuthenticated])
def update_comment(request, work_id, comment_id):
    try:
        status_value = request.data.get('status')
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT c.comment_id FROM comments c
                JOIN works w ON c.work_id = w.work_id
                WHERE c.comment_id = %s AND c.work_id = %s AND w.author_id = %s
            """, [comment_id, work_id, user_id])
            
            if not cursor.fetchone():
                return Response({'success': False, 'error': '评论不存在或无权限'}, status=status.HTTP_404_NOT_FOUND)
            
            cursor.execute("""
                UPDATE comments 
                SET status = %s
                WHERE comment_id = %s
            """, [status_value, comment_id])
            
            _record_user_action(
                user_id,
                'update_comment_status',
                USER_ACTION_TARGET_COMMENT,
                comment_id,
                detail=f'更新评论状态为 {status_value}',
                request=request,
                extra={'work_id': work_id, 'status': status_value}
            )

            return Response({'success': True, 'message': '评论状态更新成功'})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def delete_comment(request, work_id, comment_id):
    try:
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT c.comment_id FROM comments c
                JOIN works w ON c.work_id = w.work_id
                WHERE c.comment_id = %s AND c.work_id = %s AND w.author_id = %s
            """, [comment_id, work_id, user_id])
            
            if not cursor.fetchone():
                return Response({'success': False, 'error': '评论不存在或无权限'}, status=status.HTTP_404_NOT_FOUND)
            
            cursor.execute("DELETE FROM comment_likes WHERE comment_id = %s OR comment_id IN (SELECT comment_id FROM comments WHERE parent_id = %s)", [comment_id, comment_id])
            cursor.execute("DELETE FROM comments WHERE comment_id = %s OR parent_id = %s", [comment_id, comment_id])
            
            _record_user_action(
                user_id,
                'delete_comment',
                USER_ACTION_TARGET_COMMENT,
                comment_id,
                detail='删除评论及其回复',
                request=request,
                extra={'work_id': work_id}
            )
            return Response({'success': True, 'message': '评论删除成功'})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

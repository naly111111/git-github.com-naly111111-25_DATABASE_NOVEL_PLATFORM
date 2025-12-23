from .common import (
    connection,
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
    USER_ACTION_TARGET_BOOKSHELF,
    FEEDBACK_EVENT_COLLECT,
    _record_user_action,
    _record_recommendation_feedback,
    _ensure_comment_likes_table,
)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_bookshelf(request):
    try:
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            # 获取收藏的作品
            cursor.execute("""
                SELECT w.work_id, w.title, w.cover_url, w.intro, w.status,
                       a.pen_name, cat.name as category_name, c.collect_time
                FROM collections c
                JOIN works w ON c.work_id = w.work_id
                LEFT JOIN authors a ON w.author_id = a.author_id
                LEFT JOIN categories cat ON w.category_id = cat.category_id
                WHERE c.reader_id = %s
                ORDER BY c.collect_time DESC
            """, [user_id])
            
            collections = []
            for row in cursor.fetchall():
                collections.append({
                    'work_id': row[0],
                    'title': row[1],
                    'cover_url': row[2],
                    'intro': row[3],
                    'status': row[4],
                    'author_name': row[5],
                    'category_name': row[6],
                    'collect_time': row[7].isoformat() if row[7] else None
                })
            
            return Response({'success': True, 'collections': collections})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def add_to_bookshelf(request):
    try:
        data = request.data
        user_id = request.user.user_id
        work_id = data.get('work_id')
        
        if not work_id:
            return Response({'success': False, 'error': '作品ID不能为空'})
        
        with connection.cursor() as cursor:
            # 检查是否已收藏
            cursor.execute("""
                SELECT collection_id FROM collections 
                WHERE reader_id = %s AND work_id = %s
            """, [user_id, work_id])
            
            if cursor.fetchone():
                return Response({'success': False, 'error': '已收藏该作品'})
            
            # 添加收藏
            cursor.execute("""
                INSERT INTO collections (reader_id, work_id, collect_time)
                VALUES (%s, %s, NOW())
            """, [user_id, work_id])
 
            cursor.execute(
                "UPDATE works SET collect_count = COALESCE(collect_count, 0) + 1 WHERE work_id = %s",
                [work_id]
            )
 
            _record_user_action(
                user_id,
                'add_to_bookshelf',
                USER_ACTION_TARGET_BOOKSHELF,
                work_id,
                detail='收藏作品到书架',
                request=request
            )

            _record_recommendation_feedback(
                user_id,
                work_id,
                FEEDBACK_EVENT_COLLECT,
                weight_delta=1.0,
                metadata={'source': 'bookshelf'}
            )

            return Response({'success': True, 'message': '收藏成功'})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def remove_from_bookshelf(request, work_id):
    try:
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            # 检查是否已收藏
            cursor.execute("""
                SELECT collection_id FROM collections 
                WHERE reader_id = %s AND work_id = %s
            """, [user_id, work_id])
            
            if not cursor.fetchone():
                return Response({'success': False, 'error': '未收藏该作品'})
            
            # 移除收藏
            cursor.execute("""
                DELETE FROM collections 
                WHERE reader_id = %s AND work_id = %s
            """, [user_id, work_id])
 
            cursor.execute(
                "UPDATE works SET collect_count = GREATEST(COALESCE(collect_count, 0) - 1, 0) WHERE work_id = %s",
                [work_id]
            )
 
            _record_user_action(
                user_id,
                'remove_from_bookshelf',
                USER_ACTION_TARGET_BOOKSHELF,
                work_id,
                detail='从书架移除作品',
                request=request
            )

            return Response({'success': True, 'message': '移除成功'})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_user_subscription_records(request):
    try:
        user_id = request.user.user_id
        page = max(int(request.GET.get('page', 1) or 1), 1)
        page_size = min(max(int(request.GET.get('page_size', 20) or 20), 1), 100)
        offset = (page - 1) * page_size

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM subscriptions WHERE reader_id = %s", [user_id])
            total_row = cursor.fetchone()
            total = int(total_row[0]) if total_row and total_row[0] is not None else 0

            cursor.execute(
                """
                SELECT s.sub_id, s.work_id, s.chapter_id, s.sub_time, s.amount,
                       w.title AS work_title,
                       ch.title AS chapter_title
                FROM subscriptions s
                LEFT JOIN works w ON s.work_id = w.work_id
                LEFT JOIN chapters ch ON s.chapter_id = ch.chapter_id
                WHERE s.reader_id = %s
                ORDER BY s.sub_time DESC, s.sub_id DESC
                LIMIT %s OFFSET %s
                """,
                [user_id, page_size, offset]
            )

            records = []
            for row in cursor.fetchall():
                records.append({
                    'sub_id': row[0],
                    'work_id': row[1],
                    'chapter_id': row[2],
                    'sub_time': row[3].isoformat() if row[3] else None,
                    'amount': float(row[4]) if row[4] is not None else 0.0,
                    'work_title': row[5] or '未知作品',
                    'chapter_title': row[6]
                })

        return Response({'success': True, 'records': records, 'total': total})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_user_vote_records(request):
    try:
        user_id = request.user.user_id
        page = max(int(request.GET.get('page', 1) or 1), 1)
        page_size = min(max(int(request.GET.get('page_size', 20) or 20), 1), 100)
        offset = (page - 1) * page_size

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM votes WHERE reader_id = %s", [user_id])
            total_row = cursor.fetchone()
            total = int(total_row[0]) if total_row and total_row[0] is not None else 0

            cursor.execute(
                """
                SELECT v.vote_id, v.work_id, v.vote_time, v.count,
                       w.title AS work_title
                FROM votes v
                LEFT JOIN works w ON v.work_id = w.work_id
                WHERE v.reader_id = %s
                ORDER BY v.vote_time DESC, v.vote_id DESC
                LIMIT %s OFFSET %s
                """,
                [user_id, page_size, offset]
            )

            records = []
            for row in cursor.fetchall():
                records.append({
                    'vote_id': row[0],
                    'work_id': row[1],
                    'vote_time': row[2].isoformat() if row[2] else None,
                    'count': int(row[3] or 0),
                    'message': row[4],
                    'work_title': row[5] or '未知作品'
                })

        return Response({'success': True, 'records': records, 'total': total})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_comment_history(request):
    try:
        user_id = request.user.user_id
        page = max(int(request.GET.get('page', 1) or 1), 1)
        page_size = min(max(int(request.GET.get('page_size', 20) or 20), 1), 100)
        offset = (page - 1) * page_size

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM comments WHERE reader_id = %s", [user_id])
            total_row = cursor.fetchone()
            total = int(total_row[0]) if total_row and total_row[0] is not None else 0

            cursor.execute(
                """
                SELECT c.comment_id, c.work_id, c.chapter_id, c.parent_id, c.content, c.create_time,
                       w.title AS work_title,
                       ch.title AS chapter_title
                FROM comments c
                LEFT JOIN works w ON c.work_id = w.work_id
                LEFT JOIN chapters ch ON c.chapter_id = ch.chapter_id
                WHERE c.reader_id = %s
                ORDER BY c.create_time DESC, c.comment_id DESC
                LIMIT %s OFFSET %s
                """,
                [user_id, page_size, offset]
            )

            records = []
            for row in cursor.fetchall():
                records.append({
                    'comment_id': row[0],
                    'work_id': row[1],
                    'chapter_id': row[2],
                    'parent_id': row[3],
                    'content': row[4],
                    'create_time': row[5].isoformat() if row[5] else None,
                    'work_title': row[6] or '未知作品',
                    'chapter_title': row[7],
                    'is_book_comment': row[2] is None,
                    'is_reply': row[3] is not None
                })

        return Response({'success': True, 'records': records, 'total': total})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_comment_thread(request, comment_id):
    try:
        user_id = request.user.user_id
        _ensure_comment_likes_table()

        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT comment_id, reader_id, work_id, chapter_id, content, parent_id, create_time
                FROM comments
                WHERE comment_id = %s
            """, [comment_id])
            comment_row = cursor.fetchone()

            if not comment_row:
                return Response({'success': False, 'error': '评论不存在'}, status=status.HTTP_404_NOT_FOUND)

            root_id = comment_row[0] if comment_row[5] is None else comment_row[5]

            cursor.execute("""
                SELECT c.comment_id, c.reader_id, c.chapter_id, c.content, c.parent_id, c.create_time,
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
                WHERE c.comment_id = %s
            """, [user_id, root_id])
            root_row = cursor.fetchone()

            if not root_row:
                return Response({'success': False, 'error': '评论不存在'}, status=status.HTTP_404_NOT_FOUND)

            cursor.execute("""
                SELECT c.comment_id, c.reader_id, c.chapter_id, c.content, c.parent_id, c.create_time,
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
                WHERE c.parent_id = %s
                ORDER BY c.create_time ASC, c.comment_id ASC
            """, [user_id, root_id])

            replies = []
            for row in cursor.fetchall():
                replies.append({
                    'comment_id': row[0],
                    'reader_id': row[1],
                    'chapter_id': row[2],
                    'content': row[3],
                    'parent_id': row[4],
                    'create_time': row[5].isoformat() if row[5] else None,
                    'like_count': int(row[6] or 0),
                    'liked': bool(row[7]),
                    'reader_name': row[8] or '匿名读者',
                    'avatar_url': row[9]
                })

        thread = {
            'comment_id': root_row[0],
            'reader_id': root_row[1],
            'chapter_id': root_row[2],
            'content': root_row[3],
            'parent_id': root_row[4],
            'create_time': root_row[5].isoformat() if root_row[5] else None,
            'like_count': int(root_row[6] or 0),
            'liked': bool(root_row[7]),
            'reader_name': root_row[8] or '匿名读者',
            'avatar_url': root_row[9],
            'replies': replies
        }

        return Response({'success': True, 'thread': thread})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def delete_user_comment(request, comment_id):
    try:
        user_id = request.user.user_id
        _ensure_comment_likes_table()

        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT comment_id, COALESCE(parent_id, comment_id) AS root_id
                FROM comments
                WHERE comment_id = %s AND reader_id = %s
            """, [comment_id, user_id])
            comment_row = cursor.fetchone()

            if not comment_row:
                return Response({'success': False, 'error': '评论不存在或无权删除'}, status=status.HTTP_404_NOT_FOUND)

            root_id = comment_row[1]

            cursor.execute("DELETE FROM comment_likes WHERE comment_id = %s OR comment_id IN (SELECT comment_id FROM comments WHERE parent_id = %s)", [root_id, root_id])
            cursor.execute("DELETE FROM comments WHERE comment_id = %s OR parent_id = %s", [root_id, root_id])

        return Response({'success': True, 'message': '评论已删除'})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

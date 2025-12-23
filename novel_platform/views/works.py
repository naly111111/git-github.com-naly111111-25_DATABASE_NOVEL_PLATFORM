from .common import (
    # 常量
    api_view,
    USER_ACTION_TARGET_WORK,
    FEEDBACK_EVENT_VIEW,
    
    # 工具函数
    _record_user_action,
    _record_recommendation_feedback,
    connection,
    status,
    Response,
    IsAuthenticated,
    permission_classes,
    json
)

def _user_permission_allowed(user_id, permission):
    """检查用户是否具有特定权限"""
    if not user_id or not permission:
        return False
    
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT can_publish, can_subscribe, can_recharge, can_comment, can_vote
            FROM user_permissions 
            WHERE user_id = %s
        """, [user_id])
        
        permission_row = cursor.fetchone()
        if not permission_row:
            # 如果没有权限记录，默认允许所有权限
            return True
            
        permission_map = {
            'can_publish': permission_row[0],
            'can_subscribe': permission_row[1], 
            'can_recharge': permission_row[2],
            'can_comment': permission_row[3],
            'can_vote': permission_row[4]
        }
        
        return bool(permission_map.get(permission, True))


@api_view(['GET'])
@permission_classes([])
def get_works(request):
    try:
        category_id = request.GET.get('category_id')
        status_filter = request.GET.get('status')
        sort_by = request.GET.get('sort_by', 'create_time')
        page = int(request.GET.get('page', 1))
        page_size = int(request.GET.get('page_size', 20))
        offset = (page - 1) * page_size
        
        with connection.cursor() as cursor:
            where_conditions = ["w.status IN (1, 2)"]
            params = []
            
            if category_id:
                where_conditions.append("w.category_id = %s")
                params.append(category_id)
            
            if status_filter in ("1", "2"):
                where_conditions.append("w.status = %s")
                params.append(int(status_filter))
            
            where_clause = " AND ".join(where_conditions) if where_conditions else "1=1"
            
            order_mapping = {
                'create_time': 'w.create_time DESC',
                'update_time': 'w.update_time DESC',
                'read_count': 'w.read_count DESC',
                'collect_count': 'w.collect_count DESC'
            }
            order_clause = order_mapping.get(sort_by, 'w.create_time DESC')

            filter_params = params.copy()

            cursor.execute(
                f"""
                SELECT COUNT(*)
                FROM works w
                WHERE {where_clause}
                """,
                filter_params
            )
            total_count_row = cursor.fetchone()
            total_count = int(total_count_row[0]) if total_count_row else 0

            cursor.execute(
                f"""
                SELECT w.work_id, w.title, w.cover_url, w.intro, w.status, w.create_time,
                       a.pen_name, c.name as category_name,
                       0 AS read_count,
                       0 AS collect_count,
                       0 AS vote_count
                FROM works w
                LEFT JOIN authors a ON w.author_id = a.author_id
                LEFT JOIN categories c ON w.category_id = c.category_id
                WHERE {where_clause}
                ORDER BY {order_clause}
                LIMIT %s OFFSET %s
                """,
                params + [page_size, offset]
            )
            
            works = []
            for row in cursor.fetchall():
                works.append({
                    'work_id': row[0],
                    'title': row[1],
                    'cover_url': row[2],
                    'intro': row[3],
                    'status': row[4],
                    'create_time': row[5].isoformat() if row[5] else None,
                    'author_name': row[6],
                    'category_name': row[7],
                    'read_count': int(row[8] or 0),
                    'collect_count': int(row[9] or 0),
                    'vote_count': int(row[10] or 0)
                })
            
            return Response({'success': True, 'works': works, 'total': total_count})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_work(request):
    try:
        data = request.data
        user_id = request.user.user_id  # 从JWT认证中获取user_id
        
        if not _user_permission_allowed(user_id, 'can_publish'):
            return Response({'success': False, 'error': '您的账号已被限制发表作品，请联系管理员'}, status=status.HTTP_403_FORBIDDEN)

        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO works (author_id, category_id, title, cover_url, intro, tags, status, is_signed, 
                                 read_count, collect_count, vote_count, word_count, chapter_count, create_time, update_time)
                VALUES (%s, %s, %s, %s, %s, %s, 0, 0, 0, 0, 0, 0, 0, NOW(), NOW())
            """, [
                user_id,
                data.get('category_id'),
                data.get('title'),
                data.get('cover_url', ''),
                data.get('intro', ''),
                json.dumps(data.get('tags', [])),
            ])
            
            work_id = cursor.lastrowid
            detail = f"创建作品《{data.get('title') or ''}》"
            _record_user_action(
                user_id,
                'create_work',
                USER_ACTION_TARGET_WORK,
                work_id,
                detail=detail,
                request=request,
                extra={
                    'title': data.get('title'),
                    'category_id': data.get('category_id'),
                    'tags': data.get('tags', [])
                }
            )
            return Response({'success': True, 'work_id': work_id})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_my_works(request):
    try:
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            # 获取当前用户的作品
            cursor.execute("""
                SELECT w.work_id, w.title, w.cover_url, w.intro, w.status,
                       w.read_count, w.collect_count, w.vote_count,
                       c.name as category_name, w.create_time, w.update_time,
                       COALESCE((SELECT SUM(amount) FROM subscriptions s WHERE s.work_id = w.work_id), 0) AS subscription_income,
                       COALESCE((SELECT COUNT(DISTINCT reader_id) FROM subscriptions s WHERE s.work_id = w.work_id), 0) AS subscription_count,
                       COALESCE((
                           SELECT COUNT(DISTINCT rr.reader_id)
                           FROM reading_records rr
                           JOIN chapters ch ON rr.chapter_id = ch.chapter_id
                           WHERE ch.work_id = w.work_id
                       ), 0) AS unique_readers
                FROM works w
                LEFT JOIN categories c ON w.category_id = c.category_id
                WHERE w.author_id = %s
                ORDER BY w.update_time DESC
            """, [user_id])
            
            works = []
            summary = {
                'total_read_count': 0,
                'total_collect_count': 0,
                'total_vote_count': 0,
                'total_subscription_count': 0,
                'total_subscription_income': 0.0,
                'total_income': 0.0,
                'total_unique_readers': 0
            }

            for row in cursor.fetchall():
                subscription_income_value = float(row[11]) if row[11] is not None else 0.0
                subscription_count_value = int(row[12]) if row[12] is not None else 0
                unique_readers_value = int(row[13]) if row[13] is not None else 0

                work_data = {
                    'work_id': row[0],
                    'title': row[1],
                    'cover_url': row[2],
                    'intro': row[3],
                    'status': row[4],
                    'read_count': row[5] or 0,
                    'collect_count': row[6] or 0,
                    'vote_count': row[7] or 0,
                    'category_name': row[8],
                    'create_time': row[9].isoformat() if row[9] else None,
                    'update_time': row[10].isoformat() if row[10] else None,
                    'subscription_income': subscription_income_value,
                    'subscription_count': subscription_count_value,
                    'unique_readers': unique_readers_value
                }

                summary['total_read_count'] += work_data['read_count']
                summary['total_collect_count'] += work_data['collect_count']
                summary['total_vote_count'] += work_data['vote_count']
                summary['total_subscription_count'] += subscription_count_value
                summary['total_subscription_income'] += subscription_income_value
                summary['total_income'] += subscription_income_value
                summary['total_unique_readers'] += unique_readers_value

                works.append(work_data)

        return Response({'success': True, 'works': works, 'summary': summary})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_work_detail(request, work_id):
    try:
        user_id = getattr(request.user, 'user_id', None)

        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT w.work_id, w.title, w.cover_url, w.intro, w.tags, w.status,
                       w.category_id, w.read_count, w.collect_count, w.vote_count,
                       w.create_time, w.update_time, c.name AS category_name,
                       w.author_id, a.pen_name, a.intro AS author_intro,
                       r.nickname AS reader_nickname, r.avatar_url AS reader_avatar,
                       u.username AS author_username
                FROM works w
                LEFT JOIN categories c ON w.category_id = c.category_id
                LEFT JOIN authors a ON w.author_id = a.author_id
                LEFT JOIN readers r ON w.author_id = r.reader_id
                LEFT JOIN users u ON w.author_id = u.user_id
                WHERE w.work_id = %s
            """, [work_id])

            work_data = cursor.fetchone()
            if not work_data:
                return Response({'success': False, 'error': '作品不存在'},
                                status=status.HTTP_404_NOT_FOUND)

            author_id = work_data[13]
            is_author = user_id == author_id
            pen_name = (work_data[14] or '').strip()
            author_intro = work_data[15] or ''
            reader_nickname = (work_data[16] or '').strip()
            reader_avatar_url = work_data[17] or ''
            username = (work_data[18] or '').strip()

            author_name = pen_name or reader_nickname or username
            if not author_name and author_id:
                cursor.execute("""
                    SELECT COALESCE(a.pen_name, r.nickname, u.username)
                    FROM authors a
                    LEFT JOIN readers r ON a.author_id = r.reader_id
                    LEFT JOIN users u ON a.author_id = u.user_id
                    WHERE a.author_id = %s
                """, [author_id])
                author_row = cursor.fetchone()
                if author_row and author_row[0]:
                    author_name = author_row[0]

            category_name = work_data[12] or ''
            category_id = work_data[6]
            if not category_name and category_id:
                cursor.execute("SELECT name FROM categories WHERE category_id = %s", [category_id])
                category_row = cursor.fetchone()
                if category_row and category_row[0]:
                    category_name = category_row[0]
            if not category_name:
                category_name = '未分类'

            intro_value = work_data[3] or ''
            tags_value = []
            if work_data[4]:
                try:
                    tags_value = json.loads(work_data[4])
                    if not isinstance(tags_value, list):
                        tags_value = []
                except (ValueError, TypeError, json.JSONDecodeError):
                    tags_value = []

            work = {
                'work_id': work_data[0],
                'title': work_data[1],
                'cover_url': work_data[2],
                'intro': intro_value.replace('\r\n', '\n'),
                'tags': tags_value,
                'status': work_data[5],
                'category_id': category_id,
                'read_count': int(work_data[7] or 0),
                'collect_count': int(work_data[8] or 0),
                'vote_count': int(work_data[9] or 0),
                'create_time': work_data[10].isoformat() if work_data[10] else None,
                'update_time': work_data[11].isoformat() if work_data[11] else None,
                'category_name': category_name,
                'author_id': author_id,
                'author_name': author_name,
                'author_pen_name': pen_name,
                'author_nickname': reader_nickname,
                'author_username': username,
                'author_avatar_url': reader_avatar_url
            }

            cursor.execute("""
                SELECT COUNT(*)
                FROM reading_records rr
                JOIN chapters ch ON rr.chapter_id = ch.chapter_id
                WHERE ch.work_id = %s
            """, [work_id])
            read_count_row = cursor.fetchone()
            aggregated_read_count = int(read_count_row[0]) if read_count_row and read_count_row[0] is not None else 0
            work['read_count'] = max(work['read_count'], aggregated_read_count)

            cursor.execute("SELECT COUNT(*) FROM collections WHERE work_id = %s", [work_id])
            collect_row = cursor.fetchone()
            aggregated_collect_count = int(collect_row[0]) if collect_row and collect_row[0] is not None else 0
            work['collect_count'] = max(work['collect_count'], aggregated_collect_count)

            cursor.execute("""
                SELECT COUNT(DISTINCT reader_id), COALESCE(SUM(amount), 0)
                FROM subscriptions
                WHERE work_id = %s
            """, [work_id])
            subscription_row = cursor.fetchone()
            work['subscription_count'] = int(subscription_row[0]) if subscription_row and subscription_row[0] is not None else 0
            work['subscription_income'] = float(subscription_row[1]) if subscription_row and subscription_row[1] is not None else 0.0

            cursor.execute("SELECT COALESCE(SUM(count), 0) FROM votes WHERE work_id = %s", [work_id])
            vote_row = cursor.fetchone()
            aggregated_vote_count = int(vote_row[0]) if vote_row and vote_row[0] is not None else 0
            work['vote_count'] = max(work['vote_count'], aggregated_vote_count)

            cursor.execute("""
                SELECT 
                    COUNT(*) AS total_count,
                    SUM(CASE WHEN status = 1 THEN 1 ELSE 0 END) AS published_count
                FROM chapters
                WHERE work_id = %s
            """, [work_id])
            chapter_counts = cursor.fetchone()
            total_count = chapter_counts[0] if chapter_counts and chapter_counts[0] else 0
            published_count = chapter_counts[1] if chapter_counts and chapter_counts[1] else 0

            work['chapter_count'] = total_count
            work['published_chapter_count'] = published_count

            cursor.execute("""
                SELECT COUNT(DISTINCT rr.reader_id)
                FROM reading_records rr
                JOIN chapters ch ON rr.chapter_id = ch.chapter_id
                WHERE ch.work_id = %s
            """, [work_id])
            unique_reader_row = cursor.fetchone()
            work['unique_readers'] = int(unique_reader_row[0]) if unique_reader_row and unique_reader_row[0] is not None else 0

            is_collected = False
            if user_id:
                cursor.execute("""
                    SELECT 1 FROM collections 
                    WHERE reader_id = %s AND work_id = %s
                """, [user_id, work_id])
                is_collected = cursor.fetchone() is not None

            cursor.execute("""
                SELECT COUNT(*), 
                       COALESCE(SUM(read_count), 0),
                       COALESCE(SUM(collect_count), 0),
                       COALESCE(SUM(vote_count), 0)
                FROM works
                WHERE author_id = %s
            """, [author_id])
            author_stats = cursor.fetchone()

            cursor.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM subscriptions WHERE work_id IN (SELECT work_id FROM works WHERE author_id = %s)",
                [author_id]
            )
            author_income_row = cursor.fetchone()
            author_subscription_income = float(author_income_row[0]) if author_income_row and author_income_row[0] is not None else 0.0

            cursor.execute("SELECT COALESCE(total_income, 0) FROM authors WHERE author_id = %s", [author_id])
            author_total_income_row = cursor.fetchone()
            author_total_income = float(author_total_income_row[0]) if author_total_income_row and author_total_income_row[0] is not None else 0.0

            cursor.execute("""
                SELECT COUNT(DISTINCT reader_id)
                FROM collections
                WHERE work_id IN (
                    SELECT work_id FROM works WHERE author_id = %s
                )
            """, [author_id])
            fans_result = cursor.fetchone()
            fans_count = fans_result[0] if fans_result and fans_result[0] else 0

            author_info = {
                'author_id': author_id,
                'author_name': author_name,
                'pen_name': pen_name or author_name,
                'nickname': reader_nickname,
                'username': username,
                'avatar_url': reader_avatar_url,
                'intro': author_intro,
                'works_count': author_stats[0] if author_stats else 0,
                'total_reads': author_stats[1] if author_stats else 0,
                'total_collects': author_stats[2] if author_stats else 0,
                'total_votes': author_stats[3] if author_stats else 0,
                'fans_count': fans_count,
                'subscription_income': author_subscription_income,
                'total_income': author_total_income
            }

            cursor.execute("""
                SELECT work_id, title, cover_url
                FROM works
                WHERE author_id = %s AND work_id <> %s AND status IN (0, 1, 2)
                ORDER BY update_time DESC
                LIMIT 6
            """, [author_id, work_id])

            author_works = []
            for row in cursor.fetchall():
                author_works.append({
                    'work_id': row[0],
                    'title': row[1],
                    'cover_url': row[2]
                })

            cursor.execute("""
                SELECT v.vote_id, r.nickname AS reader_name, v.count, v.vote_time
                FROM votes v
                LEFT JOIN readers r ON v.reader_id = r.reader_id
                WHERE v.work_id = %s
                ORDER BY v.vote_time DESC
                LIMIT 20
            """, [work_id])

            vote_records = []
            for row in cursor.fetchall():
                vote_records.append({
                    'vote_id': row[0],
                    'reader_name': row[1] or '匿名读者',
                    'count': row[2],
                    'vote_time': row[3].isoformat() if row[3] else None
                })

            if user_id:
                detail = f"查看作品《{work.get('title', '')}》详情"
                _record_user_action(
                    user_id,
                    'view_work_detail',
                    USER_ACTION_TARGET_WORK,
                    work_id,
                    detail=detail,
                    request=request,
                    extra={'is_author': is_author}
                )

                if not is_author:
                    metadata_payload = {}
                    source_param = request.GET.get('source') or request.GET.get('from')
                    if source_param:
                        metadata_payload['source'] = source_param
                    slot_param = request.GET.get('slot') or request.GET.get('section')
                    if slot_param:
                        metadata_payload['slot'] = slot_param
                    if is_collected:
                        metadata_payload['is_collected'] = True

                    _record_recommendation_feedback(
                        user_id,
                        work_id,
                        FEEDBACK_EVENT_VIEW,
                        weight_delta=1.0,
                        metadata=metadata_payload or None
                    )

            return Response({
                'success': True,
                'work': work,
                'is_author': is_author,
                'is_collected': is_collected,
                'author_info': author_info,
                'author_works': author_works,
                'vote_records': vote_records
            })

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_work_metrics(request, work_id):
    try:
        user_id = request.user.user_id

        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT title, author_id
                FROM works
                WHERE work_id = %s
            """, [work_id])

            work_row = cursor.fetchone()
            if not work_row:
                return Response({'success': False, 'error': '作品不存在'}, status=status.HTTP_404_NOT_FOUND)

            work_title, author_id = work_row

            if author_id != user_id:
                return Response({'success': False, 'error': '无权查看该作品数据'}, status=status.HTTP_403_FORBIDDEN)

            cursor.execute("""
                SELECT COUNT(*) AS total_reads,
                       COUNT(DISTINCT rr.reader_id) AS unique_readers
                FROM reading_records rr
                JOIN chapters ch ON rr.chapter_id = ch.chapter_id
                WHERE ch.work_id = %s
            """, [work_id])
            reading_row = cursor.fetchone()
            total_reads = int(reading_row[0]) if reading_row and reading_row[0] is not None else 0
            unique_readers = int(reading_row[1]) if reading_row and reading_row[1] is not None else 0

            cursor.execute("""
                SELECT COUNT(*)
                FROM collections
                WHERE work_id = %s
            """, [work_id])
            collect_row = cursor.fetchone()
            collect_count = int(collect_row[0]) if collect_row and collect_row[0] is not None else 0

            cursor.execute("""
                SELECT COALESCE(SUM(amount), 0),
                       COUNT(DISTINCT reader_id)
                FROM subscriptions
                WHERE work_id = %s
            """, [work_id])
            subscription_row = cursor.fetchone()
            subscription_income = float(subscription_row[0]) if subscription_row and subscription_row[0] is not None else 0.0
            subscription_count = int(subscription_row[1]) if subscription_row and subscription_row[1] is not None else 0

            cursor.execute("""
                SELECT COALESCE(SUM(count), 0)
                FROM votes
                WHERE work_id = %s
            """, [work_id])
            vote_row = cursor.fetchone()
            vote_count = int(vote_row[0]) if vote_row and vote_row[0] is not None else 0

            metrics = {
                'work_id': work_id,
                'title': work_title,
                'total_reads': total_reads,
                'unique_readers': unique_readers,
                'collect_count': collect_count,
                'subscription_count': subscription_count,
                'subscription_income': subscription_income,
                'vote_count': vote_count
            }

            _record_user_action(
                user_id,
                'view_work_metrics',
                USER_ACTION_TARGET_WORK,
                work_id,
                detail=f"查看作品《{work_title}》数据概览",
                request=request
            )

            return Response({'success': True, 'metrics': metrics})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['PUT'])
@permission_classes([IsAuthenticated])
def update_work(request, work_id):
    try:
        data = request.data
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            # 检查作品是否存在且属于当前用户
            cursor.execute("""
                SELECT status FROM works 
                WHERE work_id = %s AND author_id = %s
            """, [work_id, user_id])

            row = cursor.fetchone()
            if not row:
                return Response({'success': False, 'error': '作品不存在或无权限'},
                                status=status.HTTP_404_NOT_FOUND)

            current_status = int(row[0]) if row[0] is not None else 0

            status_value = data.get('status', current_status)
            try:
                new_status = int(status_value)
            except (TypeError, ValueError):
                return Response({'success': False, 'error': '作品状态不合法'},
                                status=status.HTTP_400_BAD_REQUEST)

            if new_status not in (0, 1, 2, 3):
                return Response({'success': False, 'error': '作品状态不合法'},
                                status=status.HTTP_400_BAD_REQUEST)

            if current_status in (1, 2) and new_status == 0:
                return Response({'success': False, 'error': '已发布作品无法恢复为草稿状态'},
                                status=status.HTTP_400_BAD_REQUEST)

            # 更新作品信息
            cursor.execute("""
                UPDATE works 
                SET title = %s, category_id = %s, intro = %s, tags = %s, 
                    cover_url = %s, status = %s, update_time = NOW()
                WHERE work_id = %s
            """, [
                data.get('title'),
                data.get('category_id'),
                data.get('intro'),
                json.dumps(data.get('tags', [])),
                data.get('cover_url', ''),
                new_status,
                work_id
            ])
            
            detail = f"更新作品《{data.get('title') or ''}》"
            _record_user_action(
                user_id,
                'update_work',
                USER_ACTION_TARGET_WORK,
                work_id,
                detail=detail,
                request=request,
                extra={
                    'title': data.get('title'),
                    'category_id': data.get('category_id'),
                    'status': new_status,
                    'tags': data.get('tags', [])
                }
            )
            return Response({'success': True, 'message': '作品更新成功'})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_work_vote_records(request, work_id):
    try:
        page = max(int(request.GET.get('page', 1) or 1), 1)
        page_size = min(max(int(request.GET.get('page_size', 20) or 20), 1), 100)
        offset = (page - 1) * page_size

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM votes WHERE work_id = %s", [work_id])
            total_row = cursor.fetchone()
            total = int(total_row[0]) if total_row and total_row[0] is not None else 0

            cursor.execute(
                """
                SELECT v.vote_id, v.reader_id, v.vote_time, v.count,
                       COALESCE(r.nickname, u.username, '') AS reader_name
                FROM votes v
                LEFT JOIN readers r ON v.reader_id = r.reader_id
                LEFT JOIN users u ON v.reader_id = u.user_id
                WHERE v.work_id = %s
                ORDER BY v.vote_time DESC, v.vote_id DESC
                LIMIT %s OFFSET %s
                """,
                [work_id, page_size, offset]
            )

            records = []
            for row in cursor.fetchall():
                records.append({
                    'vote_id': row[0],
                    'reader_id': row[1],
                    'vote_time': row[2].isoformat() if row[2] else None,
                    'count': int(row[3] or 0),
                    'reader_name': row[4] or '匿名读者'
                })

        return Response({'success': True, 'records': records, 'total': total})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

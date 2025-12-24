from .common import (
    connection,
    timezone,
    timedelta,
    Decimal,
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
)

@api_view(['GET'])
@permission_classes([])
def get_rankings(request):
    try:
        ranking_type = request.GET.get('type', 'read')
        category_id = request.GET.get('category_id')
        period = request.GET.get('period', 'week')

        allowed_types = {'read', 'vote', 'subscribe'}
        if ranking_type not in allowed_types:
            ranking_type = 'read'

        allowed_periods = {'day', 'week', 'month', 'total'}
        if period not in allowed_periods:
            period = 'week'

        # 将period转换为存储过程需要的格式
        if period == 'total':
            period = 'total'  # 存储过程中的特殊处理
        elif period == 'day':
            period = 'daily'
        elif period == 'week':
            period = 'weekly'
        elif period == 'month':
            period = 'monthly'

        try:
            category_id = int(category_id) if category_id else None
        except (TypeError, ValueError):
            category_id = None

        rankings = []
        
        with connection.cursor() as cursor:
            # 尝试使用存储过程生成排行榜
            try:
                cursor.callproc('sp_generate_ranking', [period, category_id, 50])
                
                # 获取生成的排行榜数据
                cursor.execute("""
                    SELECT rd.work_id, rd.rank, rd.score,
                           w.title, w.cover_url, 
                           COALESCE(a.pen_name, r.nickname, u.username, '') AS author_name
                    FROM ranking_details rd
                    JOIN works w ON rd.work_id = w.work_id
                    LEFT JOIN authors a ON w.author_id = a.author_id
                    LEFT JOIN readers r ON w.author_id = r.reader_id
                    LEFT JOIN users u ON w.author_id = u.user_id
                    JOIN rankings r ON rd.ranking_id = r.ranking_id
                    WHERE r.name = %s_ranking
                    ORDER BY rd.rank ASC
                """, [period])
                
                for row in cursor.fetchall():
                    rankings.append({
                        'work_id': row[0],
                        'rank': row[1],
                        'score': float(row[2]),
                        'title': row[3],
                        'cover_url': row[4],
                        'author_name': row[5] or ''
                    })
                    
            except Exception:
                # 如果存储过程失败，回退到原始查询方法
                rankings = _get_rankings_fallback(ranking_type, category_id, period)

        return Response({'success': True, 'rankings': rankings})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _get_rankings_fallback(ranking_type, category_id, period):
    """
    排行榜查询的回退方法（使用原始SQL查询）
    """
    now = timezone.now()
    start_time = None
    if period == 'daily':
        start_time = now - timedelta(days=1)
    elif period == 'weekly':
        start_time = now - timedelta(days=7)
    elif period == 'monthly':
        start_time = now - timedelta(days=30)

    with connection.cursor() as cursor:
        base_conditions = ["w.status IN (1, 2)"]
        main_params = []

        if category_id is not None:
            base_conditions.append("w.category_id = %s")
            main_params.append(category_id)

        where_clause = " AND ".join(base_conditions)

        query = ""
        query_params = []

        if ranking_type == 'read':
            time_condition = ""
            time_params = []
            if start_time:
                time_condition = "WHERE rr.read_time >= %s"
                time_params.append(start_time)
            query = f"""
                SELECT w.work_id, w.title, w.cover_url, a.pen_name,
                       COALESCE(r.read_count, 0) AS score
                FROM works w
                LEFT JOIN authors a ON w.author_id = a.author_id
                LEFT JOIN (
                    SELECT ch.work_id, COUNT(*) AS read_count
                    FROM reading_records rr
                    JOIN chapters ch ON rr.chapter_id = ch.chapter_id
                    {time_condition}
                    GROUP BY ch.work_id
                ) r ON w.work_id = r.work_id
                WHERE {where_clause}
                ORDER BY score DESC, w.update_time DESC, w.work_id ASC
                LIMIT 50
            """
            query_params = time_params + main_params
        elif ranking_type == 'vote':
            time_condition = ""
            time_params = []
            if start_time:
                time_condition = "WHERE v.vote_time >= %s"
                time_params.append(start_time.date())
            query = f"""
                SELECT w.work_id, w.title, w.cover_url, a.pen_name,
                       COALESCE(vt.vote_count, 0) AS score
                FROM works w
                LEFT JOIN authors a ON w.author_id = a.author_id
                LEFT JOIN (
                    SELECT work_id, SUM(count) AS vote_count
                    FROM votes v
                    {time_condition}
                    GROUP BY work_id
                ) vt ON w.work_id = vt.work_id
                WHERE {where_clause}
                ORDER BY score DESC, w.update_time DESC, w.work_id ASC
                LIMIT 50
            """
            query_params = time_params + main_params
        else:  # subscribe
            time_condition = ""
            time_params = []
            if start_time:
                time_condition = "WHERE s.sub_time >= %s"
                time_params.append(start_time)
            query = f"""
                SELECT w.work_id, w.title, w.cover_url, a.pen_name,
                       COALESCE(st.sub_amount, 0) AS score
                FROM works w
                LEFT JOIN authors a ON w.author_id = a.author_id
                LEFT JOIN (
                    SELECT work_id, SUM(amount) AS sub_amount
                    FROM subscriptions s
                    {time_condition}
                    GROUP BY work_id
                ) st ON w.work_id = st.work_id
                WHERE {where_clause}
                ORDER BY score DESC, w.update_time DESC, w.work_id ASC
                LIMIT 50
            """
            query_params = time_params + main_params

        cursor.execute(query, query_params)

        rankings = []
        for row in cursor.fetchall():
            raw_score = row[4]
            if raw_score is None:
                score = 0
            elif isinstance(raw_score, Decimal):
                score = float(raw_score)
            elif isinstance(raw_score, float):
                score = int(raw_score) if raw_score.is_integer() else raw_score
            else:
                score = int(raw_score)
            rankings.append({
                'work_id': row[0],
                'title': row[1],
                'cover_url': row[2],
                'author_name': row[3] or '',
                'score': score
            })
        
        return rankings

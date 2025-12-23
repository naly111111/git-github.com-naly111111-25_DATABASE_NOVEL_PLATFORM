from .common import (
    connection,
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
    _ensure_search_records_table,
    _fetch_user_search_history,
)

@api_view(['GET'])
@permission_classes([])
def search_works(request):
    try:
        keyword = (request.GET.get('keyword') or '').strip()
        category_id = request.GET.get('category_id')
        author_name = (request.GET.get('author_name') or '').strip()
        status_param = request.GET.get('status')
        word_count_min = request.GET.get('word_count_min')
        word_count_max = request.GET.get('word_count_max')
        page = max(int(request.GET.get('page', 1) or 1), 1)
        page_size = int(request.GET.get('page_size', 20) or 20)
        page_size = max(1, min(page_size, 50))
        offset = (page - 1) * page_size
        user = getattr(request, 'user', None)
        user_id = getattr(user, 'user_id', None) if getattr(user, 'is_authenticated', False) else None

        with connection.cursor() as cursor:
            search_term = keyword if keyword else author_name
            if user_id and search_term:
                _ensure_search_records_table()
                search_type = 1
                if author_name and search_term == author_name and not keyword:
                    search_type = 2
                elif keyword.startswith('#'):
                    search_type = 3

                cursor.execute(
                    "DELETE FROM search_records WHERE reader_id = %s AND keyword = %s",
                    [user_id, search_term]
                )
                cursor.execute(
                    """
                    INSERT INTO search_records (reader_id, keyword, search_type, search_time)
                    VALUES (%s, %s, %s, NOW())
                    """,
                    [user_id, search_term, search_type]
                )

                # 限制历史记录长度
                cursor.execute(
                    """
                    DELETE FROM search_records
                    WHERE reader_id = %s AND search_id NOT IN (
                        SELECT search_id FROM (
                            SELECT search_id
                            FROM search_records
                            WHERE reader_id = %s
                            ORDER BY search_time DESC
                            LIMIT 100
                        ) recent
                    )
                    """,
                    [user_id, user_id]
                )

            where_conditions = ["w.status IN (1, 2)"]
            params = []

            if keyword:
                like_keyword = f'%{keyword}%'
                where_conditions.append("(w.title LIKE %s OR w.intro LIKE %s OR COALESCE(a.pen_name, '') LIKE %s OR COALESCE(u.username, '') LIKE %s)")
                params.extend([like_keyword, like_keyword, like_keyword, like_keyword])

            if category_id not in (None, '', 'all'):
                try:
                    category_value = int(category_id)
                    where_conditions.append("w.category_id = %s")
                    params.append(category_value)
                except (TypeError, ValueError):
                    pass

            if author_name:
                like_author = f'%{author_name}%'
                where_conditions.append("(COALESCE(a.pen_name, '') LIKE %s OR COALESCE(r.nickname, '') LIKE %s OR COALESCE(u.username, '') LIKE %s)")
                params.extend([like_author, like_author, like_author])

            if status_param not in (None, '', 'all'):
                try:
                    status_value = int(status_param)
                    if status_value in (1, 2):
                        where_conditions.append("w.status = %s")
                        params.append(status_value)
                except (TypeError, ValueError):
                    pass

            if word_count_min not in (None, '', 'null'):
                try:
                    min_words = int(word_count_min)
                    if min_words >= 0:
                        where_conditions.append("COALESCE(cw.total_words, 0) >= %s")
                        params.append(min_words)
                except (TypeError, ValueError):
                    pass

            if word_count_max not in (None, '', 'null'):
                try:
                    max_words = int(word_count_max)
                    if max_words >= 0:
                        where_conditions.append("COALESCE(cw.total_words, 0) <= %s")
                        params.append(max_words)
                except (TypeError, ValueError):
                    pass

            where_clause = " AND ".join(where_conditions) if where_conditions else "1 = 1"

            base_query = f"""
                FROM works w
                LEFT JOIN authors a ON w.author_id = a.author_id
                LEFT JOIN readers r ON w.author_id = r.reader_id
                LEFT JOIN users u ON w.author_id = u.user_id
                LEFT JOIN categories c ON w.category_id = c.category_id
                LEFT JOIN (
                    SELECT work_id, SUM(word_count) AS total_words
                    FROM chapters
                    WHERE status = 1
                    GROUP BY work_id
                ) cw ON w.work_id = cw.work_id
                WHERE {where_clause}
            """

            count_query = f"SELECT COUNT(*) {base_query}"
            cursor.execute(count_query, params.copy())
            total_row = cursor.fetchone()
            total = int(total_row[0]) if total_row and total_row[0] is not None else 0

            data_query = f"""
                SELECT w.work_id, w.title, w.cover_url, w.intro, w.create_time,
                       COALESCE(a.pen_name, r.nickname, u.username, '') AS author_name,
                       COALESCE(c.name, '') AS category_name,
                       w.status,
                       COALESCE(cw.total_words, 0) AS total_words,
                       w.update_time,
                       COALESCE(w.read_count, 0) AS read_count,
                       COALESCE(w.collect_count, 0) AS collect_count,
                       COALESCE(w.vote_count, 0) AS vote_count,
                       w.category_id
                {base_query}
                ORDER BY w.update_time DESC, w.create_time DESC
                LIMIT %s OFFSET %s
            """

            data_params = params.copy()
            data_params.extend([page_size, offset])
            cursor.execute(data_query, data_params)

            results = []
            for row in cursor.fetchall():
                results.append({
                    'work_id': row[0],
                    'title': row[1],
                    'cover_url': row[2],
                    'intro': row[3],
                    'create_time': row[4].isoformat() if row[4] else None,
                    'author_name': row[5],
                    'category_name': row[6],
                    'status': row[7],
                    'word_count': int(row[8] or 0),
                    'update_time': row[9].isoformat() if row[9] else None,
                    'read_count': int(row[10] or 0),
                    'collect_count': int(row[11] or 0),
                    'vote_count': int(row[12] or 0),
                    'category_id': row[13]
                })

            return Response({
                'success': True,
                'results': results,
                'total': total,
                'page': page,
                'page_size': page_size
            })

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_search_history(request):
    try:
        limit = request.GET.get('limit', 20)
        history = _fetch_user_search_history(request.user.user_id, limit)
        return Response({'success': True, 'history': history})
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

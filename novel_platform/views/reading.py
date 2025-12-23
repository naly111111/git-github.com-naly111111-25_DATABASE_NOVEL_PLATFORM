from .common import (
    connection,
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
)

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_reading_history(request):
    try:
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT DISTINCT w.work_id, w.title, w.cover_url, a.pen_name,
                       MAX(rr.read_time) as last_read_time
                FROM reading_records rr
                JOIN chapters ch ON rr.chapter_id = ch.chapter_id
                JOIN works w ON ch.work_id = w.work_id
                LEFT JOIN authors a ON w.author_id = a.author_id
                WHERE rr.reader_id = %s
                GROUP BY w.work_id, w.title, w.cover_url, a.pen_name
                ORDER BY last_read_time DESC
            """, [user_id])
            
            history = []
            for row in cursor.fetchall():
                history.append({
                    'work_id': row[0],
                    'title': row[1],
                    'cover_url': row[2],
                    'author_name': row[3],
                    'last_read_time': row[4].isoformat() if row[4] else None
                })
            
            return Response({'success': True, 'history': history})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

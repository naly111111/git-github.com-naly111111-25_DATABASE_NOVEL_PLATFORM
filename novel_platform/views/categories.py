from .common import (
    connection,
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
)

@api_view(['GET'])
@permission_classes([])
def get_categories(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT category_id, name, parent_id, sort_num
                FROM categories
                ORDER BY sort_num, name
            """)
            
            categories = []
            for row in cursor.fetchall():
                categories.append({
                    'category_id': row[0],
                    'name': row[1],
                    'parent_id': row[2],
                    'sort_num': row[3]
                })
            
            return Response({'success': True, 'categories': categories})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

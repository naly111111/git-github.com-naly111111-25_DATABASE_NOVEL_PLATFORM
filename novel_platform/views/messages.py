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
def get_messages(request):
    try:
        user_id = request.user.user_id
        message_type = request.GET.get('type')
        page = max(int(request.GET.get('page', 1) or 1), 1)
        page_size = int(request.GET.get('page_size', 20) or 20)
        page_size = max(1, min(page_size, 100))
        offset = (page - 1) * page_size
        
        with connection.cursor() as cursor:
            where_conditions = ["recipient_id = %s"]
            params = [user_id]
            
            if message_type:
                where_conditions.append("message_type = %s")
                params.append(message_type)
            
            where_clause = " AND ".join(where_conditions)

            cursor.execute(
                f"SELECT COUNT(*) FROM messages WHERE {where_clause}",
                params
            )
            total_row = cursor.fetchone()
            total_count = int(total_row[0]) if total_row and total_row[0] is not None else 0

            cursor.execute(
                """
                SELECT COUNT(*)
                FROM messages
                WHERE recipient_id = %s AND is_read = 0
                """,
                [user_id]
            )
            unread_row = cursor.fetchone()
            unread_count = int(unread_row[0]) if unread_row and unread_row[0] is not None else 0

            cursor.execute(
                """
                SELECT message_type, COUNT(*)
                FROM messages
                WHERE recipient_id = %s AND is_read = 0
                GROUP BY message_type
                """,
                [user_id]
            )
            type_counts = {}
            for row in cursor.fetchall():
                type_key = str(row[0]) if row[0] is not None else ''
                type_counts[type_key] = int(row[1] or 0)
            
            cursor.execute(f"""
                SELECT message_id, sender_id, message_type, content, 
                       related_type, related_id, is_read, send_time
                FROM messages
                WHERE {where_clause}
                ORDER BY send_time DESC
                LIMIT %s OFFSET %s
            """, params + [page_size, offset])
            
            messages = []
            for row in cursor.fetchall():
                message_type_value = row[2]
                message_type_str = str(message_type_value) if message_type_value is not None else ''
                messages.append({
                    'message_id': row[0],
                    'sender_id': row[1],
                    'message_type': message_type_str,
                    'content': row[3],
                    'related_type': row[4],
                    'related_id': row[5],
                    'is_read': row[6],
                    'send_time': row[7].isoformat() if row[7] else None
                })
            
            return Response({
                'success': True,
                'messages': messages,
                'total': total_count,
                'unread_count': unread_count,
                'type_counts': type_counts
            })
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['PUT'])
@permission_classes([IsAuthenticated])
def mark_message_read(request, message_id):
    try:
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            # 检查消息是否属于当前用户
            cursor.execute("""
                SELECT message_id FROM messages 
                WHERE message_id = %s AND recipient_id = %s
            """, [message_id, user_id])
            
            if not cursor.fetchone():
                return Response({'success': False, 'error': '消息不存在或无权限'}, 
                              status=status.HTTP_404_NOT_FOUND)
            
            # 标记为已读
            cursor.execute("""
                UPDATE messages 
                SET is_read = 1
                WHERE message_id = %s
            """, [message_id])
            
            return Response({'success': True, 'message': '消息已标记为已读'})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['PUT'])
@permission_classes([IsAuthenticated])
def mark_all_messages_read(request):
    try:
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            # 标记所有消息为已读
            cursor.execute("""
                UPDATE messages 
                SET is_read = 1
                WHERE recipient_id = %s AND is_read = 0
            """, [user_id])
            
            return Response({'success': True, 'message': '所有消息已标记为已读'})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def delete_message(request, message_id):
    try:
        user_id = request.user.user_id
        
        with connection.cursor() as cursor:
            # 检查消息是否属于当前用户
            cursor.execute("""
                SELECT message_id FROM messages 
                WHERE message_id = %s AND recipient_id = %s
            """, [message_id, user_id])
            
            if not cursor.fetchone():
                return Response({'success': False, 'error': '消息不存在或无权限'}, 
                              status=status.HTTP_404_NOT_FOUND)
            
            # 删除消息
            cursor.execute("DELETE FROM messages WHERE message_id = %s", [message_id])
            
            return Response({'success': True, 'message': '消息删除成功'})
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

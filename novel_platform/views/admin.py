from django.db import connection
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from django.utils import timezone
from datetime import datetime
import json
from django.utils.dateparse import parse_datetime
from .common import (
    ADMIN_ROLE,
    USER_PERMISSION_FIELDS,
    USER_PERMISSION_LABELS,
    WORK_MODERATION_FIELDS,
    WORK_MODERATION_LABELS,
    ADMIN_MESSAGE_TYPE_USER,
    ADMIN_MESSAGE_TYPE_WORK,
    ADMIN_MESSAGE_TYPE_CHAPTER,
    ADMIN_MESSAGE_TYPE_COMMENT,
    ADMIN_ACTION_TARGET_USER,
    ADMIN_ACTION_TARGET_WORK,
    ADMIN_ACTION_TARGET_CHAPTER,
    ADMIN_ACTION_TARGET_COMMENT,
    _is_admin,
    _get_user_permissions,
    _ensure_work_moderation_record,
    _send_admin_message,
    _record_admin_action,
)

def _parse_time_param(value):
    if not value:
        return None
    dt = parse_datetime(value)
    if dt is None:
        try:
            dt = datetime.fromisoformat(value)
        except ValueError:
            return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def _safe_load_json(value):
    if not value:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return value


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_list_users(request):
    if not _is_admin(request.user):
        return Response({'success': False, 'error': '需要管理员权限'}, status=status.HTTP_403_FORBIDDEN)

    search = (request.GET.get('search') or '').strip()
    role_filter = request.GET.get('role')
    status_filter = request.GET.get('status')
    page = max(1, int(request.GET.get('page', 1) or 1))
    page_size = int(request.GET.get('page_size', 20) or 20)
    page_size = min(max(page_size, 1), 100)
    offset = (page - 1) * page_size

    conditions = ['u.role <> %s']
    params = [ADMIN_ROLE]

    if search:
        like_value = f"%{search}%"
        conditions.append("(u.username LIKE %s OR u.email LIKE %s OR u.phone LIKE %s)")
        params.extend([like_value, like_value, like_value])

    if role_filter not in (None, '', 'all'):
        if role_filter in ('normal', 'user', 'reader_author'):
            conditions.append('u.role IN (1, 2)')
        else:
            try:
                role_value = int(role_filter)
                conditions.append('u.role = %s')
                params.append(role_value)
            except (TypeError, ValueError):
                pass

    if status_filter not in (None, '', 'all'):
        try:
            status_value = int(status_filter)
            conditions.append('u.status = %s')
            params.append(status_value)
        except (TypeError, ValueError):
            pass

    where_clause = ' AND '.join(conditions) if conditions else '1=1'

    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM users u WHERE {where_clause}", params)
        total_row = cursor.fetchone()
        total = int(total_row[0]) if total_row and total_row[0] is not None else 0

        cursor.execute(
            f"""
            SELECT u.user_id, u.username, u.role, u.status, u.create_time, u.last_login_time,
                   u.email, u.phone,
                   COALESCE(up.can_publish, 1) AS can_publish,
                   COALESCE(up.can_subscribe, 1) AS can_subscribe,
                   COALESCE(up.can_recharge, 1) AS can_recharge,
                   COALESCE(up.can_comment, 1) AS can_comment,
                   COALESCE(up.can_vote, 1) AS can_vote
            FROM users u
            LEFT JOIN user_permissions up ON u.user_id = up.user_id
            WHERE {where_clause}
            ORDER BY u.create_time DESC
            LIMIT %s OFFSET %s
            """,
            params + [page_size, offset]
        )

        users = []
        for row in cursor.fetchall():
            users.append({
                'user_id': row[0],
                'username': row[1],
                'role': row[2],
                'status': row[3],
                'create_time': row[4].isoformat() if row[4] and hasattr(row[4], 'isoformat') else str(row[4]) if row[4] else None,
                'last_login_time': row[5].isoformat() if row[5] and hasattr(row[5], 'isoformat') else str(row[5]) if row[5] else None,
                'email': row[6],
                'phone': row[7],
                'permissions': {
                    'can_publish': bool(row[8]),
                    'can_subscribe': bool(row[9]),
                    'can_recharge': bool(row[10]),
                    'can_comment': bool(row[11]),
                    'can_vote': bool(row[12])
                }
            })

    return Response({'success': True, 'users': users, 'total': total})

@api_view(['PUT', 'PATCH'])
@permission_classes([IsAuthenticated])
def admin_update_user_permissions(request, user_id):
    if not _is_admin(request.user):
        return Response({'success': False, 'error': '需要管理员权限'}, status=status.HTTP_403_FORBIDDEN)

    try:
        target_permissions = _get_user_permissions(user_id)
    except Exception:
        target_permissions = {key: True for key in USER_PERMISSION_FIELDS}

    data = request.data or {}
    reason = (data.get('reason') or '').strip()
    status_value = data.get('status')

    permission_updates = {}
    for key in USER_PERMISSION_FIELDS:
        if key in data:
            permission_updates[key] = bool(data.get(key))

    if status_value not in (None, ''):
        try:
            status_value = int(status_value)
        except (TypeError, ValueError):
            return Response({'success': False, 'error': '状态值无效'}, status=status.HTTP_400_BAD_REQUEST)
        if status_value not in (0, 1):
            return Response({'success': False, 'error': '状态值仅支持0或1'}, status=status.HTTP_400_BAD_REQUEST)
    else:
        status_value = None

    if not permission_updates and status_value is None:
        return Response({'success': False, 'error': '未指定任何可更新的字段'}, status=status.HTTP_400_BAD_REQUEST)

    with connection.cursor() as cursor:
        cursor.execute("SELECT username, role, status FROM users WHERE user_id = %s", [user_id])
        user_row = cursor.fetchone()
        if not user_row:
            return Response({'success': False, 'error': '用户不存在'}, status=status.HTTP_404_NOT_FOUND)

        if user_row[1] == ADMIN_ROLE:
            return Response({'success': False, 'error': '无法直接修改管理员账号'}, status=status.HTTP_400_BAD_REQUEST)

        messages = []
        permission_sql_parts = []
        permission_params = []

        for key, enabled in permission_updates.items():
            column = USER_PERMISSION_FIELDS[key]
            new_value = 1 if enabled else 0
            if target_permissions.get(key) == enabled:
                continue
            permission_sql_parts.append(f"{column} = %s")
            permission_params.append(new_value)
            action_text = '已恢复' if enabled else '已暂停'
            messages.append(f"{USER_PERMISSION_LABELS[key]}权限{action_text}")

        if permission_sql_parts:
            permission_sql_parts.append("update_time = NOW()")
            update_sql = ", ".join(permission_sql_parts)
            cursor.execute(
                f"UPDATE user_permissions SET {update_sql} WHERE user_id = %s",
                permission_params + [user_id]
            )

        status_changed = False
        if status_value is not None and status_value != user_row[2]:
            cursor.execute("UPDATE users SET status = %s WHERE user_id = %s", [status_value, user_id])
            status_changed = True
            if status_value == 1:
                messages.append('账号状态已恢复正常')
            else:
                messages.append('账号状态已被禁用')

    if messages:
        message_lines = ['管理员已调整您的账号权限：']
        for msg in messages:
            message_lines.append(f"- {msg}")
        if reason:
            message_lines.append(f"原因：{reason}")
        _send_admin_message(user_id, ADMIN_MESSAGE_TYPE_USER, '\n'.join(message_lines), related_type=1)

    if messages:
        detail_lines = list(messages)
        if reason:
            detail_lines.append(f"原因：{reason}")
        _record_admin_action(request.user.user_id, ADMIN_ACTION_TARGET_USER, user_id, 'update_user_permissions', '\n'.join(detail_lines), request=request)

    return Response({'success': True, 'message': '操作成功', 'status_changed': bool(status_changed), 'updates': list(messages)})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_list_works(request):
    if not _is_admin(request.user):
        return Response({'success': False, 'error': '需要管理员权限'}, status=status.HTTP_403_FORBIDDEN)

    search = (request.GET.get('search') or '').strip()
    status_filter = request.GET.get('status')
    page = max(1, int(request.GET.get('page', 1) or 1))
    page_size = int(request.GET.get('page_size', 20) or 20)
    page_size = min(max(page_size, 1), 50)
    offset = (page - 1) * page_size

    conditions = ['1=1']
    params = []

    if search:
        like_value = f"%{search}%"
        conditions.append("(w.title LIKE %s OR COALESCE(a.pen_name, r.nickname, u.username, '') LIKE %s)")
        params.extend([like_value, like_value])

    if status_filter not in (None, '', 'all'):
        try:
            status_value = int(status_filter)
            conditions.append('w.status = %s')
            params.append(status_value)
        except (TypeError, ValueError):
            pass

    where_clause = ' AND '.join(conditions)

    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM works w
            WHERE {where_clause}
            """,
            params
        )
        total_row = cursor.fetchone()
        total = int(total_row[0]) if total_row and total_row[0] is not None else 0

        cursor.execute(
            f"""
            SELECT w.work_id, w.title, w.status, w.create_time, w.update_time,
                   w.author_id,
                   COALESCE(a.pen_name, r.nickname, u.username, '') AS author_name,
                   COALESCE(wm.is_hidden, 0),
                   COALESCE(wm.chapters_blocked, 0),
                   COALESCE(wm.updates_blocked, 0),
                   COALESCE(wm.subscriptions_blocked, 0),
                   COALESCE(wm.votes_blocked, 0),
                   COALESCE(wm.note, '')
            FROM works w
            LEFT JOIN work_moderations wm ON w.work_id = wm.work_id
            LEFT JOIN authors a ON w.author_id = a.author_id
            LEFT JOIN readers r ON w.author_id = r.reader_id
            LEFT JOIN users u ON w.author_id = u.user_id
            WHERE {where_clause}
            ORDER BY w.update_time DESC
            LIMIT %s OFFSET %s
            """,
            params + [page_size, offset]
        )

        works = []
        for row in cursor.fetchall():
            works.append({
                'work_id': row[0],
                'title': row[1],
                'status': row[2],
                'create_time': row[3].isoformat() if row[3] and hasattr(row[3], 'isoformat') else str(row[3]) if row[3] else None,
                'update_time': row[4].isoformat() if row[4] and hasattr(row[4], 'isoformat') else str(row[4]) if row[4] else None,
                'author_id': row[5],
                'author_name': row[6],
                'moderation': {
                    'is_hidden': bool(row[7]),
                    'chapters_blocked': bool(row[8]),
                    'updates_blocked': bool(row[9]),
                    'subscriptions_blocked': bool(row[10]),
                    'votes_blocked': bool(row[11]),
                    'note': row[12]
                }
            })

    return Response({'success': True, 'works': works, 'total': total})


@api_view(['PUT', 'PATCH'])
@permission_classes([IsAuthenticated])
def admin_update_work_moderation(request, work_id):
    if not _is_admin(request.user):
        return Response({'success': False, 'error': '需要管理员权限'}, status=status.HTTP_403_FORBIDDEN)

    data = request.data or {}
    reason = (data.get('reason') or '').strip()
    status_value = data.get('status')

    moderation_updates = {}
    for key in WORK_MODERATION_FIELDS:
        if key in data:
            if key == 'note':
                moderation_updates[key] = data.get(key) or ''
            else:
                moderation_updates[key] = bool(data.get(key))

    if status_value not in (None, ''):
        try:
            status_value = int(status_value)
        except (TypeError, ValueError):
            return Response({'success': False, 'error': '作品状态值无效'}, status=status.HTTP_400_BAD_REQUEST)
        if status_value not in (0, 1, 2, 3):
            return Response({'success': False, 'error': '作品状态值仅支持0/1/2/3'}, status=status.HTTP_400_BAD_REQUEST)
    else:
        status_value = None

    if not moderation_updates and status_value is None:
        return Response({'success': False, 'error': '未指定任何可更新字段'}, status=status.HTTP_400_BAD_REQUEST)

    messages = []

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT w.title, w.author_id, w.status,
                   COALESCE(a.pen_name, r.nickname, u.username, '') AS author_name
            FROM works w
            LEFT JOIN authors a ON w.author_id = a.author_id
            LEFT JOIN readers r ON w.author_id = r.reader_id
            LEFT JOIN users u ON w.author_id = u.user_id
            WHERE w.work_id = %s
            """,
            [work_id]
        )
        work_row = cursor.fetchone()
        if not work_row:
            return Response({'success': False, 'error': '作品不存在'}, status=status.HTTP_404_NOT_FOUND)

        work_title, author_id, current_status, author_name = work_row

        _ensure_work_moderation_record(cursor, work_id)
        cursor.execute(
            """
            SELECT is_hidden, chapters_blocked, updates_blocked,
                   subscriptions_blocked, votes_blocked, note
            FROM work_moderations WHERE work_id = %s
            """,
            [work_id]
        )
        moderation_row = cursor.fetchone()
        current_moderation = {
            'is_hidden': bool(moderation_row[0]),
            'chapters_blocked': bool(moderation_row[1]),
            'updates_blocked': bool(moderation_row[2]),
            'subscriptions_blocked': bool(moderation_row[3]),
            'votes_blocked': bool(moderation_row[4]),
            'note': moderation_row[5] or ''
        }

        set_parts = []
        params = []

        for key, value in moderation_updates.items():
            column = WORK_MODERATION_FIELDS[key]
            if key == 'note':
                if value == current_moderation.get(key, ''):
                    continue
                set_parts.append("note = %s")
                params.append(value)
                messages.append('备注信息已更新')
            else:
                bool_value = 1 if value else 0
                if current_moderation.get(key) == value:
                    continue
                set_parts.append(f"{column} = %s")
                params.append(bool_value)
                action_text = '已开放' if value is False else '已限制'
                messages.append(f"{WORK_MODERATION_LABELS[key]} {action_text}")

        if set_parts:
            set_parts.append("updated_by = %s")
            params.append(request.user.user_id)
            set_parts.append("update_time = NOW()")
            update_sql = ", ".join(set_parts)
            cursor.execute(
                f"UPDATE work_moderations SET {update_sql} WHERE work_id = %s",
                params + [work_id]
            )

        status_changed = False
        if status_value is not None and status_value != current_status:
            cursor.execute("UPDATE works SET status = %s WHERE work_id = %s", [status_value, work_id])
            status_changed = True
            if status_value == 3:
                messages.append('作品已被屏蔽下架')
            elif status_value == 1:
                messages.append('作品状态已恢复为连载中')
            elif status_value == 2:
                messages.append('作品状态已调整为完结')
            elif status_value == 0:
                messages.append('作品状态已调整为草稿')

    if messages:
        message_lines = [f"《{work_title}》的状态已由管理员调整："]
        for msg in messages:
            message_lines.append(f"- {msg}")
        if reason:
            message_lines.append(f"原因：{reason}")
        _send_admin_message(author_id, ADMIN_MESSAGE_TYPE_WORK, '\n'.join(message_lines), related_type=2, related_id=work_id)

    if messages:
        detail_lines = [f"作品《{work_title}》"] + messages
        if reason:
            detail_lines.append(f"原因：{reason}")
        _record_admin_action(request.user.user_id, ADMIN_ACTION_TARGET_WORK, work_id, 'update_work_moderation', '\n'.join(detail_lines), request=request)

    return Response({'success': True, 'message': '操作成功', 'updates': messages})


@api_view(['PUT', 'PATCH'])
@permission_classes([IsAuthenticated])
def admin_update_chapter_status(request, chapter_id):
    if not _is_admin(request.user):
        return Response({'success': False, 'error': '需要管理员权限'}, status=status.HTTP_403_FORBIDDEN)

    data = request.data or {}
    try:
        status_value = int(data.get('status'))
    except (TypeError, ValueError):
        return Response({'success': False, 'error': '章节状态值无效'}, status=status.HTTP_400_BAD_REQUEST)

    if status_value not in (0, 1, 2):
        return Response({'success': False, 'error': '章节状态值仅支持0/1/2'}, status=status.HTTP_400_BAD_REQUEST)

    reason = (data.get('reason') or '').strip()

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT ch.chapter_id, ch.work_id, ch.title, ch.status,
                   w.author_id, w.title AS work_title
            FROM chapters ch
            JOIN works w ON ch.work_id = w.work_id
            WHERE ch.chapter_id = %s
            """,
            [chapter_id]
        )
        chapter_row = cursor.fetchone()
        if not chapter_row:
            return Response({'success': False, 'error': '章节不存在'}, status=status.HTTP_404_NOT_FOUND)

        _, work_id, chapter_title, current_status, author_id, work_title = chapter_row

        if status_value == current_status:
            return Response({'success': True, 'message': '章节状态未发生变化'})

        cursor.execute(
            "UPDATE chapters SET status = %s, update_time = NOW() WHERE chapter_id = %s",
            [status_value, chapter_id]
        )

    status_text_map = {0: '草稿', 1: '已发布', 2: '已下架'}
    message_lines = [f"章节《{chapter_title}》的状态已调整为 {status_text_map.get(status_value, status_value)}。"]
    if reason:
        message_lines.append(f"原因：{reason}")
    _send_admin_message(author_id, ADMIN_MESSAGE_TYPE_CHAPTER, '\n'.join(message_lines), related_type=3, related_id=chapter_id)

    detail_lines = [f"章节《{chapter_title}》状态调整为 {status_text_map.get(status_value, status_value)}"]
    if reason:
        detail_lines.append(f"原因：{reason}")
    _record_admin_action(request.user.user_id, ADMIN_ACTION_TARGET_CHAPTER, chapter_id, 'update_chapter_status', '\n'.join(detail_lines), request=request)

    return Response({'success': True, 'message': '章节状态已更新'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_list_comments(request):
    if not _is_admin(request.user):
        return Response({'success': False, 'error': '需要管理员权限'}, status=status.HTTP_403_FORBIDDEN)

    search = (request.GET.get('search') or '').strip()
    status_filter = request.GET.get('status')
    page = max(1, int(request.GET.get('page', 1) or 1))
    page_size = int(request.GET.get('page_size', 20) or 20)
    page_size = min(max(page_size, 1), 100)
    offset = (page - 1) * page_size

    conditions = ['1=1']
    params = []

    if search:
        like_value = f"%{search}%"
        conditions.append("(c.content LIKE %s OR w.title LIKE %s OR COALESCE(r.nickname, u.username, '') LIKE %s)")
        params.extend([like_value, like_value, like_value])

    if status_filter not in (None, '', 'all'):
        try:
            status_value = int(status_filter)
            conditions.append('c.status = %s')
            params.append(status_value)
        except (TypeError, ValueError):
            pass

    where_clause = ' AND '.join(conditions)

    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT COUNT(*) FROM comments c JOIN works w ON c.work_id = w.work_id WHERE {where_clause}",
            params
        )
        total_row = cursor.fetchone()
        total = int(total_row[0]) if total_row and total_row[0] is not None else 0

        cursor.execute(
            f"""
            SELECT c.comment_id, c.content, c.status, c.create_time,
                   c.reader_id, c.work_id, c.chapter_id,
                   COALESCE(r.nickname, u.username, '') AS reader_name,
                   w.title AS work_title
            FROM comments c
            JOIN works w ON c.work_id = w.work_id
            LEFT JOIN readers r ON c.reader_id = r.reader_id
            LEFT JOIN users u ON c.reader_id = u.user_id
            WHERE {where_clause}
            ORDER BY c.create_time DESC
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
                'reader_id': row[4],
                'work_id': row[5],
                'chapter_id': row[6],
                'reader_name': row[7],
                'work_title': row[8]
            })

    return Response({'success': True, 'comments': comments, 'total': total})


@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def admin_delete_comment(request, comment_id):
    if not _is_admin(request.user):
        return Response({'success': False, 'error': '需要管理员权限'}, status=status.HTTP_403_FORBIDDEN)

    reason = (request.data.get('reason') if hasattr(request, 'data') else None) or ''

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT c.comment_id, c.reader_id, c.work_id, c.chapter_id, c.status,
                   c.content, w.title AS work_title
            FROM comments c
            JOIN works w ON c.work_id = w.work_id
            WHERE c.comment_id = %s
            """,
            [comment_id]
        )
        comment_row = cursor.fetchone()
        if not comment_row:
            return Response({'success': False, 'error': '评论不存在'}, status=status.HTTP_404_NOT_FOUND)

        _, reader_id, work_id, chapter_id, current_status, content, work_title = comment_row

        if current_status == 0:
            return Response({'success': True, 'message': '评论已处于删除状态'})

        cursor.execute("UPDATE comments SET status = 0 WHERE comment_id = %s", [comment_id])

    comment_text = content or ''
    excerpt = comment_text[:60]
    if len(comment_text) > 60:
        excerpt += '...'
    message_lines = [f"您在《{work_title}》下的评论已被管理员删除。", f"内容：{excerpt}"]
    if reason:
        message_lines.append(f"原因：{reason}")
    _send_admin_message(reader_id, ADMIN_MESSAGE_TYPE_COMMENT, '\n'.join(message_lines), related_type=4, related_id=comment_id)

    detail_lines = [f"评论ID {comment_id} 已删除", f"所属作品：《{work_title}》"]
    detail_lines.append(f"内容摘要：{excerpt}")
    if reason:
        detail_lines.append(f"原因：{reason}")
    _record_admin_action(request.user.user_id, ADMIN_ACTION_TARGET_COMMENT, comment_id, 'delete_comment', '\n'.join(detail_lines), request=request)

    return Response({'success': True, 'message': '评论已删除'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_list_action_logs(request):
    if not _is_admin(request.user):
        return Response({'success': False, 'error': '需要管理员权限'}, status=status.HTTP_403_FORBIDDEN)

    page = max(int(request.GET.get('page', 1) or 1), 1)
    page_size = max(1, min(int(request.GET.get('page_size', 20) or 20), 100))
    offset = (page - 1) * page_size

    admin_id = request.GET.get('admin_id')
    target_type = request.GET.get('target_type')
    action = request.GET.get('action')
    keyword = request.GET.get('keyword')
    start_time = _parse_time_param(request.GET.get('start_time'))
    end_time = _parse_time_param(request.GET.get('end_time'))

    conditions = []
    params = []

    if admin_id:
        try:
            admin_value = int(admin_id)
            conditions.append('admin_id = %s')
            params.append(admin_value)
        except (TypeError, ValueError):
            pass

    if target_type not in (None, '', 'all'):
        try:
            target_value = int(target_type)
            conditions.append('target_type = %s')
            params.append(target_value)
        except (TypeError, ValueError):
            pass

    if action:
        conditions.append('action = %s')
        params.append(action)

    if keyword:
        like_value = f"%{keyword}%"
        conditions.append('(detail LIKE %s OR extra_data LIKE %s)')
        params.extend([like_value, like_value])

    if start_time:
        conditions.append('create_time >= %s')
        params.append(start_time)

    if end_time:
        conditions.append('create_time <= %s')
        params.append(end_time)

    where_clause = ' AND '.join(conditions) if conditions else '1=1'

    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM admin_action_logs WHERE {where_clause}", params)
        total_row = cursor.fetchone()
        total = int(total_row[0]) if total_row and total_row[0] is not None else 0

        query_params = list(params)
        query_params.extend([page_size, offset])

        cursor.execute(
            f"""
            SELECT log_id, admin_id, target_type, target_id, action, detail,
                   extra_data, ip_address, user_agent, create_time
            FROM admin_action_logs
            WHERE {where_clause}
            ORDER BY create_time DESC
            LIMIT %s OFFSET %s
            """,
            query_params
        )

        logs = []
        for row in cursor.fetchall():
            logs.append({
                'log_id': row[0],
                'admin_id': row[1],
                'target_type': row[2],
                'target_id': row[3],
                'action': row[4],
                'detail': row[5],
                'extra': _safe_load_json(row[6]),
                'ip_address': row[7],
                'user_agent': row[8],
                'create_time': row[9].isoformat() if row[9] else None
            })

    return Response({'success': True, 'logs': logs, 'total': total})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_list_user_action_logs(request):
    if not _is_admin(request.user):
        return Response({'success': False, 'error': '需要管理员权限'}, status=status.HTTP_403_FORBIDDEN)

    page = max(int(request.GET.get('page', 1) or 1), 1)
    page_size = max(1, min(int(request.GET.get('page_size', 20) or 20), 100))
    offset = (page - 1) * page_size

    user_id = request.GET.get('user_id')
    target_type = request.GET.get('target_type')
    action = request.GET.get('action')
    keyword = request.GET.get('keyword')
    start_time = _parse_time_param(request.GET.get('start_time'))
    end_time = _parse_time_param(request.GET.get('end_time'))

    conditions = []
    params = []

    if user_id:
        try:
            user_value = int(user_id)
            conditions.append('user_id = %s')
            params.append(user_value)
        except (TypeError, ValueError):
            pass

    if target_type not in (None, '', 'all'):
        try:
            target_value = int(target_type)
            conditions.append('target_type = %s')
            params.append(target_value)
        except (TypeError, ValueError):
            pass

    if action:
        conditions.append('action = %s')
        params.append(action)

    if keyword:
        like_value = f"%{keyword}%"
        conditions.append('(detail LIKE %s OR extra_data LIKE %s)')
        params.extend([like_value, like_value])

    if start_time:
        conditions.append('create_time >= %s')
        params.append(start_time)

    if end_time:
        conditions.append('create_time <= %s')
        params.append(end_time)

    where_clause = ' AND '.join(conditions) if conditions else '1=1'

    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM user_action_logs WHERE {where_clause}", params)
        total_row = cursor.fetchone()
        total = int(total_row[0]) if total_row and total_row[0] is not None else 0

        query_params = list(params)
        query_params.extend([page_size, offset])

        cursor.execute(
            f"""
            SELECT log_id, user_id, action, target_type, target_id, detail,
                   extra_data, ip_address, user_agent, create_time
            FROM user_action_logs
            WHERE {where_clause}
            ORDER BY create_time DESC
            LIMIT %s OFFSET %s
            """,
            query_params
        )

        logs = []
        for row in cursor.fetchall():
            logs.append({
                'log_id': row[0],
                'user_id': row[1],
                'action': row[2],
                'target_type': row[3],
                'target_id': row[4],
                'detail': row[5],
                'extra': _safe_load_json(row[6]),
                'ip_address': row[7],
                'user_agent': row[8],
                'create_time': row[9].isoformat() if row[9] else None
            })

    return Response({'success': True, 'logs': logs, 'total': total})

import jwt
import hashlib
import json
import math
import os
import uuid
import bcrypt
from collections import defaultdict, OrderedDict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.core.files.storage import FileSystemStorage
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from django.contrib.auth.hashers import check_password

# 常量定义
ALLOWED_IMAGE_TYPES = {
    'image/jpeg': '.jpg',
    'image/jpg': '.jpg',
    'image/png': '.png',
    'image/gif': '.gif',
    'image/webp': '.webp'
}

MAX_AVATAR_FILE_SIZE = 2 * 1024 * 1024  # 2MB
MAX_COVER_FILE_SIZE = 5 * 1024 * 1024   # 5MB

MONTHLY_TICKET_UNIT = Decimal('200')

ADMIN_ROLE = 9

MESSAGE_TYPE_SUBSCRIPTION = 101
MESSAGE_TYPE_VOTE = 102
MESSAGE_TYPE_COMMENT_REPLY = 103

MESSAGE_TYPE_SIGN_CONTRACT = 201
MESSAGE_TYPE_AUDIT_RESULT = 202

MESSAGE_TYPE_WORK_UPDATE = 301

MESSAGE_TYPE_SYSTEM = 501

ADMIN_MESSAGE_TYPE_USER = MESSAGE_TYPE_SYSTEM
ADMIN_MESSAGE_TYPE_WORK = MESSAGE_TYPE_AUDIT_RESULT
ADMIN_MESSAGE_TYPE_COMMENT = MESSAGE_TYPE_AUDIT_RESULT
ADMIN_MESSAGE_TYPE_CHAPTER = MESSAGE_TYPE_AUDIT_RESULT

ADMIN_ACTION_TARGET_SYSTEM = 0
ADMIN_ACTION_TARGET_USER = 1
ADMIN_ACTION_TARGET_WORK = 2
ADMIN_ACTION_TARGET_COMMENT = 3
ADMIN_ACTION_TARGET_CHAPTER = 4

USER_ACTION_TARGET_UNKNOWN = 0
USER_ACTION_TARGET_WORK = 1
USER_ACTION_TARGET_CHAPTER = 2
USER_ACTION_TARGET_COMMENT = 3
USER_ACTION_TARGET_PROFILE = 4
USER_ACTION_TARGET_BOOKSHELF = 5
USER_ACTION_TARGET_SUBSCRIPTION = 6

USER_PERMISSION_FIELDS = {
    'can_publish': 'can_publish',
    'can_subscribe': 'can_subscribe',
    'can_recharge': 'can_recharge',
    'can_comment': 'can_comment',
    'can_vote': 'can_vote'
}

USER_PERMISSION_LABELS = {
    'can_publish': '发表作品',
    'can_subscribe': '订阅内容',
    'can_recharge': '充值点券',
    'can_comment': '发表评论',
    'can_vote': '参与投票'
}

FEEDBACK_EVENT_CLICK = 1
FEEDBACK_EVENT_VIEW = 2
FEEDBACK_EVENT_COLLECT = 3
FEEDBACK_EVENT_READ = 4
FEEDBACK_EVENT_SUBSCRIBE = 5
FEEDBACK_EVENT_VOTE = 6

FEEDBACK_EVENT_ALIASES = {
    'click': FEEDBACK_EVENT_CLICK,
    'view': FEEDBACK_EVENT_VIEW,
    'collect': FEEDBACK_EVENT_COLLECT,
    'read': FEEDBACK_EVENT_READ,
    'subscribe': FEEDBACK_EVENT_SUBSCRIBE,
    'vote': FEEDBACK_EVENT_VOTE,
}

FEEDBACK_EVENT_WEIGHTS = {
    FEEDBACK_EVENT_CLICK: 1.0,
    FEEDBACK_EVENT_VIEW: 1.2,
    FEEDBACK_EVENT_COLLECT: 3.0,
    FEEDBACK_EVENT_READ: 1.8,
    FEEDBACK_EVENT_SUBSCRIBE: 2.5,
    FEEDBACK_EVENT_VOTE: 2.8,
}

FEEDBACK_DEFAULT_WEIGHT = 1.0
FEEDBACK_MAX_WEIGHT_DELTA = 5.0
FEEDBACK_MIN_WEIGHT_DELTA = 0.05
FEEDBACK_MAX_AGG_WEIGHT = 60.0
FEEDBACK_RETENTION_DAYS = 180
FEEDBACK_DECAY_DAYS = 60

WORK_MODERATION_FIELDS = {
    'is_hidden': 'is_hidden',
    'chapters_blocked': 'chapters_blocked',
    'updates_blocked': 'updates_blocked',
    'subscriptions_blocked': 'subscriptions_blocked',
    'votes_blocked': 'votes_blocked',
    'note': 'note'
}

WORK_MODERATION_LABELS = {
    'is_hidden': '作品可见性',
    'chapters_blocked': '章节访问',
    'updates_blocked': '作品更新',
    'subscriptions_blocked': '订阅行为',
    'votes_blocked': '投票行为'
}

ADMIN_REGISTRATION_KEY = getattr(settings, 'ADMIN_REGISTRATION_KEY', 'wmtxym')

# 表创建SQL
POINT_TRANSACTIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS point_transactions (
    transaction_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    transaction_type VARCHAR(50) NOT NULL,
    amount DECIMAL(12,2) NOT NULL,
    description VARCHAR(255),
    create_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    INDEX idx_user_time (user_id, create_time)
)
"""

TICKET_WALLET_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS user_tickets (
    user_id BIGINT PRIMARY KEY,
    ticket_balance INT NOT NULL DEFAULT 0,
    progress DECIMAL(12,2) NOT NULL DEFAULT 0,
    total_earned INT NOT NULL DEFAULT 0,
    total_spent INT NOT NULL DEFAULT 0,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
)
"""

COMMENT_LIKES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS comment_likes (
    like_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    comment_id BIGINT NOT NULL,
    reader_id BIGINT NOT NULL,
    like_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY unique_comment_reader (comment_id, reader_id),
    FOREIGN KEY (comment_id) REFERENCES comments(comment_id) ON DELETE CASCADE,
    FOREIGN KEY (reader_id) REFERENCES readers(reader_id) ON DELETE CASCADE,
    INDEX idx_comment (comment_id),
    INDEX idx_reader (reader_id)
)
"""

SEARCH_RECORDS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS search_records (
    search_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    reader_id BIGINT NOT NULL,
    keyword VARCHAR(100) NOT NULL,
    search_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    search_type TINYINT NOT NULL DEFAULT 1 COMMENT '1=作品搜索，2=作者搜索，3=标签搜索',
    click_work_id BIGINT,
    FOREIGN KEY (reader_id) REFERENCES readers(reader_id) ON DELETE CASCADE,
    FOREIGN KEY (click_work_id) REFERENCES works(work_id) ON DELETE SET NULL,
    INDEX idx_reader_time (reader_id, search_time)
)
"""

RECOMMENDATION_FEEDBACK_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS user_recommendation_feedback (
    feedback_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id BIGINT NOT NULL,
    work_id BIGINT NOT NULL,
    event_type TINYINT NOT NULL,
    weight DECIMAL(10,4) NOT NULL DEFAULT 1.0,
    event_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    metadata TEXT,
    UNIQUE KEY uniq_user_work_event (user_id, work_id, event_type),
    INDEX idx_user_event_time (user_id, event_time),
    INDEX idx_user_event_type (user_id, event_type, event_time),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (work_id) REFERENCES works(work_id) ON DELETE CASCADE
)
"""

# 工具函数
def hash_password(password):
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def generate_token(user_id, role):
    payload = {
        'user_id': user_id,
        'role': role,
        'exp': datetime.utcnow() + timedelta(days=7)
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def _get_client_ip(request):
    if not request:
        return ''
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '') or ''


def _serialize_extra(extra):
    if extra is None or extra == '':
        return '{}'
    if isinstance(extra, (dict, list)):
        if not extra:  # 空字典或空列表
            return '{}'
        try:
            return json.dumps(extra, ensure_ascii=False)
        except (TypeError, ValueError):
            return json.dumps({'value': str(extra)}, ensure_ascii=False)
    if isinstance(extra, (str, bytes)):
        content = extra if isinstance(extra, str) else extra.decode('utf-8', errors='ignore')
        return content if content.strip() else '{}'
    try:
        return json.dumps(extra, ensure_ascii=False)
    except (TypeError, ValueError):
        return json.dumps({'value': str(extra)}, ensure_ascii=False)


def _ensure_work_moderation_record(cursor, work_id):
    cursor.execute("SELECT work_id FROM work_moderations WHERE work_id = %s", [work_id])
    if cursor.fetchone() is None:
        cursor.execute(
            """
            INSERT INTO work_moderations (
                work_id, is_hidden, chapters_blocked, updates_blocked,
                subscriptions_blocked, votes_blocked, note, updated_by,
                update_time, create_time
            )
            VALUES (%s, 0, 0, 0, 0, 0, '', NULL, NOW(), NOW())
            """,
            [work_id]
        )


def _ensure_work_moderation_exists(work_id):
    with connection.cursor() as cursor:
        _ensure_work_moderation_record(cursor, work_id)


def _get_work_moderation(work_id):
    with connection.cursor() as cursor:
        _ensure_work_moderation_record(cursor, work_id)
        cursor.execute(
            """
            SELECT is_hidden, chapters_blocked, updates_blocked,
                   subscriptions_blocked, votes_blocked, note
            FROM work_moderations WHERE work_id = %s
            """,
            [work_id]
        )
        row = cursor.fetchone()

    if not row:
        return {
            'is_hidden': False,
            'chapters_blocked': False,
            'updates_blocked': False,
            'subscriptions_blocked': False,
            'votes_blocked': False,
            'note': ''
        }

    return {
        'is_hidden': bool(row[0]),
        'chapters_blocked': bool(row[1]),
        'updates_blocked': bool(row[2]),
        'subscriptions_blocked': bool(row[3]),
        'votes_blocked': bool(row[4]),
        'note': row[5] or ''
    }


def _get_user_display_name(user_id):
    if not user_id:
        return ''

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT COALESCE(r.nickname, u.username, '') AS display_name
            FROM users u
            LEFT JOIN readers r ON u.user_id = r.reader_id
            WHERE u.user_id = %s
            """,
            [user_id]
        )
        row = cursor.fetchone()

    if not row:
        return ''
    display_name = row[0] or ''
    if display_name:
        return display_name
    return f'用户{user_id}'


def _create_message(recipient_id, message_type, content, related_type=None, related_id=None, sender_id=None):
    if not recipient_id:
        return

    resolved_content = (content or '').strip()
    if not resolved_content:
        return

    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO messages (sender_id, recipient_id, message_type, content,
                                  related_type, related_id, is_read, send_time)
            VALUES (%s, %s, %s, %s, %s, %s, 0, NOW())
            """,
            [sender_id, recipient_id, message_type, resolved_content, related_type, related_id]
        )


def _send_admin_message(recipient_id, message_type, content, related_type=None, related_id=None, sender_id=None):
    if not recipient_id:
        return

    _create_message(
        recipient_id=recipient_id,
        message_type=message_type,
        content=content or '',
        related_type=related_type,
        related_id=related_id,
        sender_id=sender_id
    )


def _is_admin(user):
    return user and getattr(user, 'role', None) == ADMIN_ROLE


def _record_admin_action(admin_id, target_type, target_id, action, detail=None, request=None, extra=None):
    if not admin_id or not action:
        return

    ip_address = ''
    user_agent = ''
    if request is not None:
        ip_address = _get_client_ip(request)
        user_agent = (request.META.get('HTTP_USER_AGENT') or '')[:512]

    serialized_extra = _serialize_extra(extra)

    resolved_target_type = target_type if target_type is not None else ADMIN_ACTION_TARGET_SYSTEM
    resolved_target_id = target_id if target_id is not None else admin_id

    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO admin_action_logs (admin_id, target_type, target_id, action, detail, extra_data, ip_address, user_agent, create_time)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
            """,
            [
                admin_id,
                resolved_target_type,
                resolved_target_id,
                action,
                detail or '',
                serialized_extra,
                ip_address,
                user_agent
            ]
        )


def _record_user_action(user_id, action, target_type=None, target_id=None, detail=None, request=None, extra=None):
    if not user_id or not action:
        return

    ip_address = ''
    user_agent = ''
    if request is not None:
        ip_address = _get_client_ip(request)
        user_agent = (request.META.get('HTTP_USER_AGENT') or '')[:512]

    serialized_extra = _serialize_extra(extra)

    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO user_action_logs (user_id, action, target_type, target_id, detail, extra_data, ip_address, user_agent, create_time)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
            """,
            [
                user_id,
                action,
                target_type,
                target_id,
                detail or '',
                serialized_extra,
                ip_address,
                user_agent
            ]
        )

def _calculate_word_count(content):
    if not content:
        return 0
    if not isinstance(content, str):
        content = str(content)
    # 简单按字符统计字数
    return len(content.strip())


def calculate_chapter_cost(word_count):
    if not word_count or word_count <= 0:
        return 0
    return max(1, math.ceil(word_count / 200))


def _to_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ('1', 'true', 'yes', 'on')
    return default




def _get_user_subscription_status(user_id, work_id):
    has_full_subscription = False
    subscribed_chapters = set()

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT chapter_id
            FROM subscriptions
            WHERE reader_id = %s AND work_id = %s
            """,
            [user_id, work_id]
        )
        for row in cursor.fetchall():
            chapter_id = row[0]
            if chapter_id is None:
                has_full_subscription = True
            else:
                subscribed_chapters.add(chapter_id)

    return has_full_subscription, subscribed_chapters


def _user_has_subscription(user_id, work_id, chapter_id):
    has_full_subscription, subscribed_chapters = _get_user_subscription_status(user_id, work_id)
    return has_full_subscription or chapter_id in subscribed_chapters


def _record_chapter_reading(user_id, work_id, chapter_id):
    if not user_id:
        return

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT record_id, progress FROM reading_records WHERE reader_id = %s AND chapter_id = %s",
            [user_id, chapter_id]
        )
        existing = cursor.fetchone()

        if existing:
            record_id, progress = existing
            cursor.execute(
                "UPDATE reading_records SET read_time = NOW(), progress = GREATEST(progress, %s), is_finished = CASE WHEN %s >= 100 THEN 1 ELSE is_finished END WHERE record_id = %s",
                [100, 100, record_id]
            )
            return

        cursor.execute(
            """
            INSERT INTO reading_records (reader_id, chapter_id, read_time, progress, is_finished)
            VALUES (%s, %s, NOW(), 100, 1)
            """,
            [user_id, chapter_id]
        )

        cursor.execute(
            "UPDATE works SET read_count = COALESCE(read_count, 0) + 1 WHERE work_id = %s",
            [work_id]
        )

    _record_recommendation_feedback(
        user_id,
        work_id,
        FEEDBACK_EVENT_READ,
        weight_delta=1.0,
        metadata={'chapter_id': chapter_id}
    )


def _ensure_point_transactions_table():
    with connection.cursor() as cursor:
        cursor.execute(POINT_TRANSACTIONS_TABLE_SQL)


def _ensure_user_tickets_table():
    with connection.cursor() as cursor:
        cursor.execute(TICKET_WALLET_TABLE_SQL)


def _ensure_user_ticket_wallet(cursor, user_id):
    cursor.execute("SELECT user_id FROM user_tickets WHERE user_id = %s", [user_id])
    if cursor.fetchone() is None:
        cursor.execute(
            """
            INSERT INTO user_tickets (user_id, ticket_balance, progress, total_earned, total_spent, updated_at)
            VALUES (%s, 0, 0, 0, 0, NOW())
            """,
            [user_id]
        )


def _ensure_comment_likes_table():
    with connection.cursor() as cursor:
        cursor.execute(COMMENT_LIKES_TABLE_SQL)


def _ensure_search_records_table():
    with connection.cursor() as cursor:
        cursor.execute(SEARCH_RECORDS_TABLE_SQL)


def _ensure_recommendation_feedback_table():
    with connection.cursor() as cursor:
        cursor.execute(RECOMMENDATION_FEEDBACK_TABLE_SQL)


def _normalize_feedback_weight(value):
    if value is None:
        return FEEDBACK_DEFAULT_WEIGHT
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return FEEDBACK_DEFAULT_WEIGHT
    if math.isnan(numeric) or math.isinf(numeric):
        return FEEDBACK_DEFAULT_WEIGHT
    if numeric == 0:
        return FEEDBACK_DEFAULT_WEIGHT

    abs_value = min(FEEDBACK_MAX_WEIGHT_DELTA, max(FEEDBACK_MIN_WEIGHT_DELTA, abs(numeric)))
    return abs_value if numeric > 0 else -abs_value


def _record_recommendation_feedback(user_id, work_id, event_type, weight_delta=None, metadata=None):
    if not user_id or not work_id or not event_type:
        return

    normalized_delta = _normalize_feedback_weight(weight_delta if weight_delta is not None else FEEDBACK_DEFAULT_WEIGHT)
    if normalized_delta <= 0:
        normalized_delta = FEEDBACK_DEFAULT_WEIGHT

    # 确保 metadata_value 永远是有效的 JSON 字符串，绝不传递 NULL
    if metadata is None or metadata == '':
        metadata_value = '{}'
    elif isinstance(metadata, dict):
        # 对于字典，直接序列化为 JSON 字符串
        try:
            metadata_value = json.dumps(metadata, ensure_ascii=False)
        except (TypeError, ValueError):
            metadata_value = '{}'
    else:
        # 对于其他类型，使用 _serialize_extra 处理
        serialized = _serialize_extra(metadata)
        metadata_value = serialized if serialized is not None and serialized.strip() else '{}'

    _ensure_recommendation_feedback_table()

    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO user_recommendation_feedback (user_id, work_id, event_type, weight, event_time, metadata)
            VALUES (%s, %s, %s, %s, NOW(), %s)
            ON DUPLICATE KEY UPDATE
                weight = LEAST(weight + VALUES(weight), %s),
                event_time = CASE WHEN VALUES(weight) > 0 THEN GREATEST(event_time, VALUES(event_time)) ELSE event_time END,
                metadata = CASE WHEN VALUES(weight) > 0 THEN COALESCE(VALUES(metadata), metadata) ELSE metadata END
            """,
            [user_id, work_id, event_type, normalized_delta, metadata_value, FEEDBACK_MAX_AGG_WEIGHT]
        )

        cutoff_time = datetime.utcnow() - timedelta(days=FEEDBACK_RETENTION_DAYS)
        cursor.execute(
            """
            DELETE FROM user_recommendation_feedback
            WHERE user_id = %s AND event_time < %s
            """,
            [user_id, cutoff_time]
        )


def _save_uploaded_image(file_obj, subdir, max_size):
    content_type = file_obj.content_type
    if content_type not in ALLOWED_IMAGE_TYPES:
        raise ValueError('不支持的图片类型，仅支持 JPG/PNG/GIF/WebP')

    if file_obj.size > max_size:
        max_size_mb = max_size // (1024 * 1024)
        raise ValueError(f'图片大小不能超过 {max_size_mb}MB')

    extension = os.path.splitext(file_obj.name)[1].lower()
    allowed_extensions = set(ALLOWED_IMAGE_TYPES.values())
    if extension not in allowed_extensions:
        extension = ALLOWED_IMAGE_TYPES.get(content_type, '.jpg')

    filename = f"{uuid.uuid4().hex}{extension}"
    upload_dir = os.path.join(settings.MEDIA_ROOT, subdir)
    os.makedirs(upload_dir, exist_ok=True)

    storage = FileSystemStorage(location=upload_dir, base_url=f"{settings.MEDIA_URL}{subdir}/")
    saved_name = storage.save(filename, file_obj)
    return storage.url(saved_name)


PREFERENCE_WEIGHT_MAP = {
    'collection': 3.0,
    'reading': 1.5,
    'vote': 2.5,
    'subscription': 3.0,
    'feedback': 1.0,
}


def _parse_tags_field(tags_field):
    if not tags_field:
        return []

    if isinstance(tags_field, list):
        return [str(tag).strip() for tag in tags_field if str(tag).strip()]

    if isinstance(tags_field, str):
        try:
            parsed = json.loads(tags_field)
            if isinstance(parsed, list):
                return [str(tag).strip() for tag in parsed if str(tag).strip()]
        except (json.JSONDecodeError, TypeError):
            pass

        separators = [',', '，', ';', '；', '|', '/', ' ']
        fragments = [tags_field]
        for sep in separators:
            temp = []
            for fragment in fragments:
                temp.extend(fragment.split(sep))
            fragments = temp
        return [frag.strip() for frag in fragments if frag.strip()]

    return []


def _normalize_tag(tag):
    if tag is None:
        return ''
    if not isinstance(tag, str):
        tag = str(tag)
    return tag.strip().lower()


def _get_top_keys(score_map, limit=3):
    sorted_items = sorted(score_map.items(), key=lambda item: (-item[1], item[0]))
    return [item[0] for item in sorted_items[:limit]]


def _get_category_names(category_ids):
    if not category_ids:
        return {}
    placeholders = ','.join(['%s'] * len(category_ids))
    query = f"SELECT category_id, name FROM categories WHERE category_id IN ({placeholders})"
    with connection.cursor() as cursor:
        cursor.execute(query, list(category_ids))
        return {int(row[0]): row[1] for row in cursor.fetchall() if row[0] is not None}


def _get_top_categories_by_popularity(limit=3):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT w.category_id,
                   SUM(COALESCE(w.vote_count, 0)) * 3 +
                   SUM(COALESCE(w.collect_count, 0)) * 2 +
                   SUM(COALESCE(w.read_count, 0)) AS popularity
            FROM works w
            WHERE w.status IN (1, 2)
            GROUP BY w.category_id
            ORDER BY popularity DESC
            LIMIT %s
            """,
            [limit]
        )
        return [int(row[0]) for row in cursor.fetchall() if row[0] is not None]


def _serialize_work_row(row):
    work = {
        'work_id': row[0],
        'title': row[1],
        'cover_url': row[2],
        'intro': row[3] or '',
        'tags': _parse_tags_field(row[4]),
        'category_id': row[5],
        'category_name': row[6] or '',
        'read_count': int(row[7] or 0),
        'collect_count': int(row[8] or 0),
        'vote_count': int(row[9] or 0),
        'update_time': row[10].isoformat() if row[10] and hasattr(row[10], 'isoformat') else str(row[10]) if row[10] else None,
        'author_name': row[11] or '',
    }
    work['rating'] = None
    return work


def _fetch_candidate_works(category_ids=None, limit=30, exclude_ids=None):
    params = []
    exclude_ids = set(exclude_ids or [])
    query = """
        SELECT w.work_id, w.title, w.cover_url, w.intro, w.tags,
               w.category_id, COALESCE(c.name, '') AS category_name,
               COALESCE(w.read_count, 0) AS read_count,
               COALESCE(w.collect_count, 0) AS collect_count,
               COALESCE(w.vote_count, 0) AS vote_count,
               w.update_time,
               COALESCE(a.pen_name, r.nickname, u.username, '') AS author_name
        FROM works w
        LEFT JOIN authors a ON w.author_id = a.author_id
        LEFT JOIN readers r ON w.author_id = r.reader_id
        LEFT JOIN users u ON w.author_id = u.user_id
        LEFT JOIN categories c ON w.category_id = c.category_id
        WHERE w.status IN (1, 2)
    """
    if category_ids:
        placeholders = ','.join(['%s'] * len(category_ids))
        query += f" AND w.category_id IN ({placeholders})"
        params.extend(category_ids)

    query += """
        ORDER BY w.vote_count DESC, w.collect_count DESC, w.read_count DESC, w.update_time DESC
        LIMIT %s
    """
    params.append(max(limit, len(exclude_ids) + limit))

    with connection.cursor() as cursor:
        cursor.execute(query, params)
        results = []
        for row in cursor.fetchall():
            work_id = row[0]
            if work_id in exclude_ids:
                continue
            results.append(_serialize_work_row(row))
            if len(results) >= limit:
                break
        return results


def _fetch_user_search_history(user_id, limit=20):
    limit_value = max(1, min(int(limit or 20), 100))
    _ensure_search_records_table()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT keyword, search_time, search_type
            FROM search_records
            WHERE reader_id = %s
            ORDER BY search_time DESC
            LIMIT %s
            """,
            [user_id, limit_value]
        )
        history = []
        seen_keywords = set()
        for keyword, search_time, search_type in cursor.fetchall():
            normalized_keyword = (keyword or '').strip()
            if normalized_keyword.lower() in seen_keywords:
                continue
            seen_keywords.add(normalized_keyword.lower())
            history.append({
                'keyword': keyword,
                'search_time': search_time.isoformat() if search_time and hasattr(search_time, 'isoformat') else str(search_time) if search_time else None,
                'search_type': int(search_type or 1),
            })
        return history

def _ensure_user_permission_record(cursor, user_id):
    cursor.execute("SELECT user_id FROM user_permissions WHERE user_id = %s", [user_id])
    if cursor.fetchone() is None:
        cursor.execute(
            """
            INSERT INTO user_permissions (
                user_id, can_publish, can_subscribe, can_recharge, can_comment, can_vote,
                create_time, update_time
            )
            VALUES (%s, 1, 1, 1, 1, 1, NOW(), NOW())
            """,
            [user_id]
        )


def _ensure_user_permission_exists(user_id):
    with connection.cursor() as cursor:
        _ensure_user_permission_record(cursor, user_id)


def _get_user_permissions(user_id):
    with connection.cursor() as cursor:
        _ensure_user_permission_record(cursor, user_id)
        cursor.execute(
            """
            SELECT can_publish, can_subscribe, can_recharge, can_comment, can_vote
            FROM user_permissions WHERE user_id = %s
            """,
            [user_id]
        )
        row = cursor.fetchone()

    if not row:
        return {key: True for key in USER_PERMISSION_FIELDS}

    return {
        'can_publish': bool(row[0]),
        'can_subscribe': bool(row[1]),
        'can_recharge': bool(row[2]),
        'can_comment': bool(row[3]),
        'can_vote': bool(row[4])
    }


def _user_permission_allowed(user_id, field):
    column = USER_PERMISSION_FIELDS.get(field)
    if not column:
        raise ValueError('Invalid permission field')

    with connection.cursor() as cursor:
        _ensure_user_permission_record(cursor, user_id)
        cursor.execute(f"SELECT {column} FROM user_permissions WHERE user_id = %s", [user_id])
        row = cursor.fetchone()

    return bool(row and row[0])

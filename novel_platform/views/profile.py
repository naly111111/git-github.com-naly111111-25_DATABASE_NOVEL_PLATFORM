from .common import (
    connection,
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
    hash_password,
    Decimal,
    InvalidOperation,
    _ensure_point_transactions_table,
)

def _fetch_user_profile(user_id):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT u.user_id, u.username, u.phone, u.email,
                   u.create_time, u.last_login_time, u.role,
                   r.nickname, r.avatar_url, r.balance,
                   a.intro, a.pen_name
            FROM users u
            LEFT JOIN readers r ON u.user_id = r.reader_id
            LEFT JOIN authors a ON u.user_id = a.author_id
            WHERE u.user_id = %s
        """, [user_id])

        row = cursor.fetchone()

    if not row:
        return None

    balance_value = float(row[9]) if row[9] is not None else 0.0

    profile = {
        'user_id': row[0],
        'username': row[1],
        'phone': row[2],
        'email': row[3],
        'create_time': row[4].isoformat() if row[4] else None,
        'last_login_time': row[5].isoformat() if row[5] else None,
        'role': row[6],
        'nickname': row[7] or row[11] or row[1],
        'avatar_url': row[8] or '',
        'balance': balance_value,
        'intro': row[10] or ''
    }

    return profile


def _fetch_user_stats(user_id):
    stats = {
        'total_reading': 0,
        'reading_time': 0.0,
        'collections': 0,
        'votes': 0
    }

    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT COUNT(DISTINCT ch.work_id) AS total_reading,
                   COALESCE(SUM(ch.word_count * (rr.progress / 100)), 0) AS total_words
            FROM reading_records rr
            JOIN chapters ch ON rr.chapter_id = ch.chapter_id
            WHERE rr.reader_id = %s
        """, [user_id])

        reading_row = cursor.fetchone()
        if reading_row:
            stats['total_reading'] = int(reading_row[0]) if reading_row[0] else 0
            total_words = float(reading_row[1]) if reading_row[1] else 0.0
            stats['reading_time'] = round(total_words / 18000, 2) if total_words else 0.0

        cursor.execute("SELECT COUNT(*) FROM collections WHERE reader_id = %s", [user_id])
        collections_row = cursor.fetchone()
        if collections_row and collections_row[0] is not None:
            stats['collections'] = int(collections_row[0])

        cursor.execute("SELECT COALESCE(SUM(count), 0) FROM votes WHERE reader_id = %s", [user_id])
        votes_row = cursor.fetchone()
        if votes_row and votes_row[0] is not None:
            stats['votes'] = int(votes_row[0])

    return stats


@api_view(['GET', 'PUT'])
@permission_classes([IsAuthenticated])
def user_profile(request):
    try:
        user_id = request.user.user_id

        if request.method == 'GET':
            profile = _fetch_user_profile(user_id)
            if not profile:
                return Response({'success': False, 'error': '用户不存在'}, status=status.HTTP_404_NOT_FOUND)
            return Response({'success': True, 'profile': profile})

        data = request.data
        nickname = data.get('nickname')
        avatar_url = data.get('avatar_url')
        intro = data.get('intro')

        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM readers WHERE reader_id = %s", [user_id])
            reader_exists = cursor.fetchone() is not None

            if reader_exists:
                reader_updates = []
                params = []
                if nickname is not None:
                    reader_updates.append("nickname = %s")
                    params.append(nickname)
                if avatar_url is not None:
                    reader_updates.append("avatar_url = %s")
                    params.append(avatar_url)
                if reader_updates:
                    params.append(user_id)
                    cursor.execute(
                        f"UPDATE readers SET {', '.join(reader_updates)} WHERE reader_id = %s",
                        params
                    )
            elif nickname is not None or avatar_url is not None:
                cursor.execute(
                    """
                    INSERT INTO readers (reader_id, nickname, avatar_url, balance)
                    VALUES (%s, %s, %s, 0)
                    """,
                    [user_id, nickname or request.user.username, avatar_url or '']
                )

            author_updates = []
            params = []
            if nickname is not None:
                author_updates.append("pen_name = %s")
                params.append(nickname)
            if intro is not None:
                author_updates.append("intro = %s")
                params.append(intro)
            if author_updates:
                params.append(user_id)
                cursor.execute(
                    f"UPDATE authors SET {', '.join(author_updates)} WHERE author_id = %s",
                    params
                )

        profile = _fetch_user_profile(user_id)
        return Response({'success': True, 'profile': profile})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def user_profile_stats(request):
    try:
        user_id = request.user.user_id
        stats = _fetch_user_stats(user_id)
        return Response({'success': True, 'stats': stats})
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['PUT'])
@permission_classes([IsAuthenticated])
def update_contact_info(request):
    try:
        user_id = request.user.user_id
        data = request.data

        phone = data.get('phone')
        email = data.get('email')

        if phone is None and email is None:
            return Response({'success': False, 'error': '未提供需要更新的联系方式'}, status=status.HTTP_400_BAD_REQUEST)

        phone_value = None
        if phone is not None:
            phone_value = phone.strip() if isinstance(phone, str) else phone
            if phone_value == '':
                phone_value = None
            elif not str(phone_value).isdigit() or len(str(phone_value)) < 6:
                return Response({'success': False, 'error': '手机号格式不正确'}, status=status.HTTP_400_BAD_REQUEST)

        email_value = None
        if email is not None:
            email_value = email.strip() if isinstance(email, str) else email
            if email_value == '':
                email_value = None
            elif '@' not in email_value:
                return Response({'success': False, 'error': '邮箱格式不正确'}, status=status.HTTP_400_BAD_REQUEST)

        with connection.cursor() as cursor:
            if phone_value is not None:
                cursor.execute(
                    "SELECT user_id FROM users WHERE phone = %s AND user_id != %s",
                    [phone_value, user_id]
                )
                if cursor.fetchone():
                    return Response({'success': False, 'error': '该手机号已被其他账号绑定'}, status=status.HTTP_400_BAD_REQUEST)

            if email_value is not None:
                cursor.execute(
                    "SELECT user_id FROM users WHERE email = %s AND user_id != %s",
                    [email_value, user_id]
                )
                if cursor.fetchone():
                    return Response({'success': False, 'error': '该邮箱已被其他账号绑定'}, status=status.HTTP_400_BAD_REQUEST)

            updates = []
            params = []
            if phone is not None:
                updates.append("phone = %s")
                params.append(phone_value)
            if email is not None:
                updates.append("email = %s")
                params.append(email_value)

            if updates:
                params.append(user_id)
                cursor.execute(
                    f"UPDATE users SET {', '.join(updates)} WHERE user_id = %s",
                    params
                )

        profile = _fetch_user_profile(user_id)
        return Response({'success': True, 'profile': profile})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['PUT'])
@permission_classes([IsAuthenticated])
def change_user_password(request):
    try:
        user_id = request.user.user_id
        data = request.data

        old_password = data.get('old_password')
        new_password = data.get('new_password')

        if not old_password or not new_password:
            return Response({'success': False, 'error': '请输入完整的密码信息'}, status=status.HTTP_400_BAD_REQUEST)

        if len(new_password) < 6:
            return Response({'success': False, 'error': '新密码长度不能少于6位'}, status=status.HTTP_400_BAD_REQUEST)

        hashed_old = hash_password(old_password)
        hashed_new = hash_password(new_password)

        with connection.cursor() as cursor:
            cursor.execute("SELECT password FROM users WHERE user_id = %s", [user_id])
            user_row = cursor.fetchone()

            if not user_row:
                return Response({'success': False, 'error': '用户不存在'}, status=status.HTTP_404_NOT_FOUND)

            if user_row[0] != hashed_old:
                return Response({'success': False, 'error': '当前密码不正确'}, status=status.HTTP_400_BAD_REQUEST)

            cursor.execute(
                "UPDATE users SET password = %s WHERE user_id = %s",
                [hashed_new, user_id]
            )

        return Response({'success': True, 'message': '密码更新成功'})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def recharge_user_balance(request):
    try:
        user_id = request.user.user_id
        data = request.data
        amount = data.get('amount')

        if amount is None:
            return Response({'success': False, 'error': '充值金额不能为空'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            amount_value = Decimal(str(amount))
        except (InvalidOperation, TypeError):
            return Response({'success': False, 'error': '充值金额格式不正确'}, status=status.HTTP_400_BAD_REQUEST)

        if amount_value <= 0:
            return Response({'success': False, 'error': '充值金额必须大于0'}, status=status.HTTP_400_BAD_REQUEST)

        _ensure_point_transactions_table()

        with connection.cursor() as cursor:
            cursor.execute("START TRANSACTION")
            try:
                cursor.execute("SELECT 1 FROM readers WHERE reader_id = %s FOR UPDATE", [user_id])
                reader_exists = cursor.fetchone() is not None

                if not reader_exists:
                    cursor.execute(
                        """
                        INSERT INTO readers (reader_id, nickname, avatar_url, balance)
                        VALUES (%s, %s, '', 0)
                        """,
                        [user_id, request.user.username]
                    )

                cursor.execute(
                    "UPDATE readers SET balance = COALESCE(balance, 0) + %s WHERE reader_id = %s",
                    [amount_value, user_id]
                )

                cursor.execute(
                    """
                    INSERT INTO point_transactions (user_id, transaction_type, amount, description, create_time)
                    VALUES (%s, 'recharge', %s, %s, NOW())
                    """,
                    [user_id, amount_value, f'充值{amount_value}点券']
                )

                cursor.execute("COMMIT")
            except Exception:
                cursor.execute("ROLLBACK")
                raise

            cursor.execute("SELECT balance FROM readers WHERE reader_id = %s", [user_id])
            balance_row = cursor.fetchone()

        balance_value = float(balance_row[0]) if balance_row and balance_row[0] is not None else 0.0

        return Response({'success': True, 'balance': balance_value})

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

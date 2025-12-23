from .common import (
    connection,
    api_view,
    permission_classes,
    IsAuthenticated,
    Response,
    status,
    Decimal,
    MONTHLY_TICKET_UNIT,
    MESSAGE_TYPE_SUBSCRIPTION,
    MESSAGE_TYPE_VOTE,
    USER_ACTION_TARGET_SUBSCRIPTION,
    FEEDBACK_EVENT_SUBSCRIBE,
    FEEDBACK_EVENT_VOTE,
    _user_permission_allowed,
    _ensure_point_transactions_table,
    _ensure_user_tickets_table,
    _get_work_moderation,
    _get_user_subscription_status,
    calculate_chapter_cost,
    _ensure_user_ticket_wallet,
    _record_user_action,
    _record_recommendation_feedback,
    _get_user_display_name,
    _create_message,
)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def subscribe_chapter(request, work_id, chapter_id):
    try:
        user_id = request.user.user_id

        if not _user_permission_allowed(user_id, 'can_subscribe'):
            return Response({'success': False, 'error': '您的账号已被限制订阅付费内容'}, status=status.HTTP_403_FORBIDDEN)

        _ensure_point_transactions_table()
        _ensure_user_tickets_table()

        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT c.chapter_id, c.title, c.word_count, c.is_free, c.status,
                       w.author_id, w.title
                FROM chapters c
                JOIN works w ON c.work_id = w.work_id
                WHERE c.chapter_id = %s AND c.work_id = %s
            """, [chapter_id, work_id])

            chapter_row = cursor.fetchone()
            if not chapter_row:
                return Response({'success': False, 'error': '章节不存在'}, status=status.HTTP_404_NOT_FOUND)

            _, chapter_title, word_count, is_free, status_value, author_id, work_title = chapter_row
            is_free = bool(is_free)

            moderation = _get_work_moderation(work_id)
            if moderation.get('is_hidden'):
                return Response({'success': False, 'error': '作品已被管理员屏蔽，暂无法订阅'}, status=status.HTTP_403_FORBIDDEN)
            if moderation.get('subscriptions_blocked'):
                return Response({'success': False, 'error': '作品订阅功能已被管理员暂停'}, status=status.HTTP_403_FORBIDDEN)
            if moderation.get('chapters_blocked'):
                return Response({'success': False, 'error': '作品章节已被封禁，暂无法订阅'}, status=status.HTTP_403_FORBIDDEN)

            if status_value != 1:
                return Response({'success': False, 'error': '该章节尚未发布，暂无法订阅'},
                                status=status.HTTP_400_BAD_REQUEST)

            if author_id == user_id:
                return Response({'success': True, 'message': '作者无需订阅自己的章节', 'cost': 0})

            if is_free:
                return Response({'success': True, 'message': '该章节为免费章节，无需订阅', 'cost': 0})

            has_full_subscription, subscribed_chapters = _get_user_subscription_status(user_id, work_id)
            if has_full_subscription or chapter_id in subscribed_chapters:
                return Response({'success': True, 'message': '您已订阅该章节', 'cost': 0})

            cost = calculate_chapter_cost(word_count)
            cost_decimal = Decimal(str(cost))

            if cost <= 0:
                return Response({'success': True, 'message': '该章节无需扣除点券', 'cost': 0})

            cursor.execute("SELECT balance FROM readers WHERE reader_id = %s", [user_id])
            reader_row = cursor.fetchone()
            if not reader_row:
                return Response({'success': False, 'error': '读者信息不存在'}, status=status.HTTP_404_NOT_FOUND)

            balance = reader_row[0] if reader_row[0] is not None else Decimal('0')
            if not isinstance(balance, Decimal):
                balance = Decimal(str(balance))

            if balance < cost_decimal:
                return Response({'success': False, 'error': '点券余额不足'}, status=status.HTTP_400_BAD_REQUEST)

            ticket_reward = 0
            cursor.execute("START TRANSACTION")
            try:
                cursor.execute(
                    "UPDATE readers SET balance = balance - %s WHERE reader_id = %s",
                    [cost_decimal, user_id]
                )

                cursor.execute(
                    """
                    INSERT INTO subscriptions (reader_id, work_id, chapter_id, sub_time, amount)
                    VALUES (%s, %s, %s, NOW(), %s)
                    """,
                    [user_id, work_id, chapter_id, cost_decimal]
                )

                cursor.execute(
                    """
                    INSERT INTO point_transactions (user_id, transaction_type, amount, description, create_time)
                    VALUES (%s, 'subscription', -%s, %s, NOW())
                    """,
                    [user_id, cost_decimal, f'订阅章节 {chapter_id}']
                )

                cursor.execute(
                    "UPDATE authors SET total_income = COALESCE(total_income, 0) + %s WHERE author_id = %s",
                    [cost_decimal, author_id]
                )

                _ensure_user_ticket_wallet(cursor, user_id)
                cursor.execute(
                    "SELECT ticket_balance, progress FROM user_tickets WHERE user_id = %s FOR UPDATE",
                    [user_id]
                )
                ticket_row = cursor.fetchone()
                current_progress = Decimal('0')
                if ticket_row and ticket_row[1] is not None:
                    current_progress = Decimal(str(ticket_row[1]))

                total_for_reward = current_progress + cost_decimal
                reward_decimal, new_progress = divmod(total_for_reward, MONTHLY_TICKET_UNIT)
                ticket_reward = int(reward_decimal)
                new_progress = new_progress.quantize(Decimal('0.01'))

                if ticket_reward > 0:
                    cursor.execute(
                        """
                        UPDATE user_tickets
                        SET ticket_balance = ticket_balance + %s,
                            progress = %s,
                            total_earned = total_earned + %s,
                            updated_at = NOW()
                        WHERE user_id = %s
                        """,
                        [ticket_reward, new_progress, ticket_reward, user_id]
                    )
                else:
                    cursor.execute(
                        """
                        UPDATE user_tickets
                        SET progress = %s,
                            updated_at = NOW()
                        WHERE user_id = %s
                        """,
                        [new_progress, user_id]
                    )

                cursor.execute("COMMIT")
            except Exception:
                cursor.execute("ROLLBACK")
                raise

            cursor.execute("SELECT balance FROM readers WHERE reader_id = %s", [user_id])
            new_balance_row = cursor.fetchone()
            new_balance = float(new_balance_row[0]) if new_balance_row and new_balance_row[0] is not None else 0.0
            cursor.execute("SELECT ticket_balance FROM user_tickets WHERE user_id = %s", [user_id])
            ticket_balance_row = cursor.fetchone()
            ticket_balance = int(ticket_balance_row[0]) if ticket_balance_row and ticket_balance_row[0] is not None else 0

            cursor.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM subscriptions WHERE work_id = %s",
                [work_id]
            )
            work_income_row = cursor.fetchone()
            work_income = float(work_income_row[0]) if work_income_row and work_income_row[0] is not None else 0.0

            cursor.execute(
                "SELECT COALESCE(total_income, 0) FROM authors WHERE author_id = %s",
                [author_id]
            )
            author_income_row = cursor.fetchone()
            author_income = float(author_income_row[0]) if author_income_row and author_income_row[0] is not None else 0.0

            success_message = '订阅成功'
            if cost > 0:
                success_message += f'，消耗 {cost} 点券'
            if ticket_reward > 0:
                success_message += f'，获得 {ticket_reward} 张月票'

            detail = f"订阅章节 {chapter_id}"
            _record_user_action(
                user_id,
                'subscribe_chapter',
                USER_ACTION_TARGET_SUBSCRIPTION,
                chapter_id,
                detail=detail,
                request=request,
                extra={
                    'work_id': work_id,
                    'cost': cost,
                    'ticket_reward': ticket_reward
                }
            )

            _record_recommendation_feedback(
                user_id,
                work_id,
                FEEDBACK_EVENT_SUBSCRIBE,
                weight_delta=1.0,
                metadata={
                    'chapter_id': chapter_id,
                    'cost': cost,
                    'ticket_reward': ticket_reward
                }
            )

            if author_id and author_id != user_id:
                reader_name = _get_user_display_name(user_id) or f'用户{user_id}'
                contribution_text = f"，贡献 {cost} 点券" if cost > 0 else ''
                chapter_title_display = chapter_title or f'章节{chapter_id}'
                work_title_display = work_title or f'作品{work_id}'
                message_content = (
                    f"读者「{reader_name}」订阅了作品《{work_title_display}》的章节《{chapter_title_display}》{contribution_text}。"
                )
                _create_message(
                    recipient_id=author_id,
                    message_type=MESSAGE_TYPE_SUBSCRIPTION,
                    content=message_content,
                    related_type=3,
                    related_id=chapter_id,
                    sender_id=user_id
                )

            return Response({
                'success': True,
                'message': success_message,
                'cost': cost,
                'balance': new_balance,
                'ticket_rewarded': ticket_reward,
                'ticket_balance': ticket_balance,
                'work_income': work_income,
                'author_income': author_income
            })

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def get_user_points(request):
    try:
        user_id = request.user.user_id

        _ensure_point_transactions_table()
        _ensure_user_tickets_table()

        with connection.cursor() as cursor:
            cursor.execute("SELECT balance FROM readers WHERE reader_id = %s", [user_id])
            balance_row = cursor.fetchone()
            balance_value = Decimal('0')
            if balance_row and balance_row[0] is not None:
                balance_value = Decimal(str(balance_row[0]))

            cursor.execute("SELECT COALESCE(SUM(amount), 0) FROM point_transactions WHERE user_id = %s", [user_id])
            total_points_row = cursor.fetchone()
            total_points = Decimal(str(total_points_row[0])) if total_points_row and total_points_row[0] is not None else Decimal('0')

            _ensure_user_ticket_wallet(cursor, user_id)
            cursor.execute("SELECT ticket_balance FROM user_tickets WHERE user_id = %s", [user_id])
            ticket_row = cursor.fetchone()
            ticket_balance = int(ticket_row[0]) if ticket_row and ticket_row[0] is not None else 0

            cursor.execute("""
                SELECT transaction_type, amount, description, create_time
                FROM point_transactions 
                WHERE user_id = %s
                ORDER BY create_time DESC
                LIMIT 10
            """, [user_id])
            
            transactions = []
            for row in cursor.fetchall():
                transactions.append({
                    'transaction_type': row[0],
                    'amount': float(row[1]),
                    'description': row[2],
                    'create_time': row[3].isoformat() if row[3] else None
                })
            
            return Response({
                'success': True,
                'balance': float(balance_value),
                'ticket_count': ticket_balance,
                'total_points': float(total_points),
                'transactions': transactions
            })
            
    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def vote_work(request, work_id):
    try:
        data = request.data
        user_id = request.user.user_id
        ticket_count = int(data.get('ticket_count', 1))
        vote_message = data.get('message', '')
        
        if ticket_count <= 0:
            return Response({'success': False, 'error': '投票数量必须大于0'})
        
        if not _user_permission_allowed(user_id, 'can_vote'):
            return Response({'success': False, 'error': '您的账号投票权限已被暂停'}, status=status.HTTP_403_FORBIDDEN)

        _ensure_user_tickets_table()

        author_id = None
        work_title = ''

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT author_id, title
                FROM works
                WHERE work_id = %s
                """,
                [work_id]
            )
            work_row = cursor.fetchone()
            if not work_row:
                return Response({'success': False, 'error': '作品不存在'}, status=status.HTTP_404_NOT_FOUND)
            author_id, work_title = work_row

            cursor.execute("SELECT balance FROM readers WHERE reader_id = %s", [user_id])
            reader_row = cursor.fetchone()
            if not reader_row:
                return Response({'success': False, 'error': '读者信息不存在'}, status=status.HTTP_404_NOT_FOUND)

            moderation = _get_work_moderation(work_id)
            if moderation.get('is_hidden'):
                return Response({'success': False, 'error': '作品已被管理员屏蔽，暂无法投票'}, status=status.HTTP_403_FORBIDDEN)
            if moderation.get('votes_blocked'):
                return Response({'success': False, 'error': '作品投票功能已被管理员暂停'}, status=status.HTTP_403_FORBIDDEN)

            balance_value = reader_row[0] if reader_row[0] is not None else Decimal('0')
            if not isinstance(balance_value, Decimal):
                balance_value = Decimal(str(balance_value))

            cursor.execute("START TRANSACTION")

            try:
                _ensure_user_ticket_wallet(cursor, user_id)
                cursor.execute(
                    "SELECT ticket_balance FROM user_tickets WHERE user_id = %s FOR UPDATE",
                    [user_id]
                )
                ticket_row = cursor.fetchone()
                available_tickets = int(ticket_row[0]) if ticket_row and ticket_row[0] is not None else 0

                if available_tickets < ticket_count:
                    cursor.execute("ROLLBACK")
                    return Response({
                        'success': False,
                        'error': f'月票数量不足，当前仅有 {available_tickets} 张'
                    }, status=status.HTTP_400_BAD_REQUEST)

                cursor.execute(
                    """
                    UPDATE user_tickets
                    SET ticket_balance = ticket_balance - %s,
                        total_spent = total_spent + %s,
                        updated_at = NOW()
                    WHERE user_id = %s
                    """,
                    [ticket_count, ticket_count, user_id]
                )

                cursor.execute("""
                    INSERT INTO votes (reader_id, work_id, vote_type, vote_time, count)
                    VALUES (%s, %s, 1, NOW(), %s)
                """, [user_id, work_id, ticket_count])

                cursor.execute("""
                    UPDATE works 
                    SET vote_count = COALESCE(vote_count, 0) + %s
                    WHERE work_id = %s
                """, [ticket_count, work_id])

                cursor.execute("COMMIT")
            except Exception as e:
                cursor.execute("ROLLBACK")
                raise e

            cursor.execute("SELECT ticket_balance FROM user_tickets WHERE user_id = %s", [user_id])
            remaining_row = cursor.fetchone()
            remaining_tickets = int(remaining_row[0]) if remaining_row and remaining_row[0] is not None else 0

            cursor.execute("SELECT balance FROM readers WHERE reader_id = %s", [user_id])
            new_balance_row = cursor.fetchone()
            new_balance = float(new_balance_row[0]) if new_balance_row and new_balance_row[0] is not None else float(balance_value)

            _record_recommendation_feedback(
                user_id,
                work_id,
                FEEDBACK_EVENT_VOTE,
                weight_delta=1.0,
                metadata={'ticket_count': ticket_count, 'message': vote_message}
            )

            if author_id and author_id != user_id:
                reader_name = _get_user_display_name(user_id) or f'用户{user_id}'
                work_title_display = work_title or f'作品{work_id}'
                vote_message_text = (vote_message or '').strip()
                message_content = f"读者「{reader_name}」为作品《{work_title_display}》投出了 {ticket_count} 张月票"
                if vote_message_text:
                    message_content += f'，留言："{vote_message_text}"'
                message_content += '。'
                _create_message(
                    recipient_id=author_id,
                    message_type=MESSAGE_TYPE_VOTE,
                    content=message_content,
                    related_type=2,
                    related_id=work_id,
                    sender_id=user_id
                )

            return Response({
                'success': True,
                'message': f'投票成功，消耗 {ticket_count} 张月票',
                'balance': new_balance,
                'ticket_count': ticket_count,
                'remaining_tickets': remaining_tickets
            })

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def purchase_points(request):
    try:
        data = request.data
        user_id = request.user.user_id
        amount = int(data.get('amount', 0))
        
        if amount <= 0:
            return Response({'success': False, 'error': '购买金额必须大于0'})

        if not _user_permission_allowed(user_id, 'can_recharge'):
            return Response({'success': False, 'error': '您的账号充值功能已被管理员暂停'}, status=status.HTTP_403_FORBIDDEN)
        
        _ensure_point_transactions_table()

        with connection.cursor() as cursor:
            amount_decimal = Decimal(str(amount))
            cursor.execute("START TRANSACTION")

            try:
                cursor.execute(
                    "UPDATE readers SET balance = COALESCE(balance, 0) + %s WHERE reader_id = %s",
                    [amount_decimal, user_id]
                )

                cursor.execute("""
                    INSERT INTO point_transactions (user_id, transaction_type, amount, description, create_time)
                    VALUES (%s, 'purchase', %s, %s, NOW())
                """, [user_id, amount_decimal, f'购买{amount}点券'])

                cursor.execute("COMMIT")
            except Exception:
                cursor.execute("ROLLBACK")
                raise

        return Response({
            'success': True,
            'message': f'购买成功，获得{amount}点券'
        })

    except Exception as e:
        return Response({'success': False, 'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

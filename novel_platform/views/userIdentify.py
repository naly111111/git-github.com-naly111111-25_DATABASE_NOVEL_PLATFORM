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
from .common import (
    ADMIN_ROLE,
    ADMIN_REGISTRATION_KEY,
    ADMIN_ACTION_TARGET_SYSTEM,
    USER_PERMISSION_FIELDS,
    hash_password,
    generate_token,
    _record_admin_action,
    _ensure_user_permission_record,
)




@csrf_exempt
@require_http_methods(["POST"])
@csrf_exempt
def user_register(request):
    try:
        data = json.loads(request.body)
        username = data.get('username')
        password = data.get('password')
        role = int(data.get('role', 1))  # 默认为读者
        phone = data.get('phone')
        email = data.get('email')
        
        if not username or not password:
            return JsonResponse({'success': False, 'error': '用户名和密码不能为空'})

        if role == ADMIN_ROLE:
            return JsonResponse({'success': False, 'error': '请通过管理员通道注册管理员账号'})

        if role not in (1, 2, 3):
            return JsonResponse({'success': False, 'error': '无效的角色类型'})
        
        with connection.cursor() as cursor:
            # 检查用户名是否已存在
            cursor.execute("SELECT user_id FROM users WHERE username = %s", [username])
            if cursor.fetchone():
                return JsonResponse({'success': False, 'error': '用户名已存在'})
            
            # 检查手机号是否已存在（只检查非空值）
            if phone and phone.strip():
                cursor.execute("SELECT user_id FROM users WHERE phone = %s AND phone IS NOT NULL AND phone != ''", [phone])
                if cursor.fetchone():
                    return JsonResponse({'success': False, 'error': '手机号已被使用'})
            
            # 检查邮箱是否已存在（只检查非空值）
            if email and email.strip():
                cursor.execute("SELECT user_id FROM users WHERE email = %s AND email IS NOT NULL AND email != ''", [email])
                if cursor.fetchone():
                    return JsonResponse({'success': False, 'error': '邮箱已被使用'})
            
            # 插入新用户，空字符串转换为NULL
            hashed_password = hash_password(password)
            phone_value = phone if phone and phone.strip() else None
            email_value = email if email and email.strip() else None
            
            cursor.execute("""
                INSERT INTO users (username, password, role, phone, email, status, create_time)
                VALUES (%s, %s, %s, %s, %s, 1, NOW())
            """, [username, hashed_password, role, phone_value, email_value])
            
            user_id = cursor.lastrowid
            
            # 根据角色插入对应信息表
            if role == 1:  # 读者
                nickname = data.get('nickname', username)
                cursor.execute("""
                    INSERT INTO readers (reader_id, nickname, balance)
                    VALUES (%s, %s, 0)
                """, [user_id, nickname])
                # 为读者也创建作者记录，以便可以创建作品
                cursor.execute("""
                    INSERT INTO authors (author_id, pen_name, intro, identity_status, total_income)
                    VALUES (%s, %s, '', 0, 0)
                """, [user_id, username])
            elif role == 2:  # 作者
                pen_name = data.get('pen_name', username)
                cursor.execute("""
                    INSERT INTO authors (author_id, pen_name, intro, identity_status, total_income)
                    VALUES (%s, %s, '', 0, 0)
                """, [user_id, pen_name])
            elif role == 3:  # 编辑
                real_name = data.get('real_name', username)
                department = data.get('department', '')
                position = data.get('position', '')
                cursor.execute("""
                    INSERT INTO editors (editor_id, real_name, department, position)
                    VALUES (%s, %s, %s, %s)
                """, [user_id, real_name, department, position])
                # 为编辑也创建作者记录，以便可以创建作品
                cursor.execute("""
                    INSERT INTO authors (author_id, pen_name, intro, identity_status, total_income)
                    VALUES (%s, %s, '', 0, 0)
                """, [user_id, real_name])

            # User permissions are automatically created by tr_user_insert trigger
            
            return JsonResponse({'success': True, 'message': '注册成功'})
            
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})

@csrf_exempt
@require_http_methods(["POST"])
@csrf_exempt
def user_login(request):
    try:
        data = json.loads(request.body)
        username = data.get('username')
        password = data.get('password')
        
        if not username or not password:
            return JsonResponse({'success': False, 'error': '用户名和密码不能为空'})
        
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT user_id, username, password, role, status 
                FROM users 
                WHERE username = %s
            """, [username])
            
            user_data = cursor.fetchone()
            if not user_data:
                return JsonResponse({'success': False, 'error': '用户名或密码错误'})
          
            # 验证密码
            stored_password = user_data[2]
            if not bcrypt.checkpw(password.encode('utf-8'), stored_password.encode('utf-8')):
                return JsonResponse({'success': False, 'error': '用户名或密码错误'})
            
            if user_data[4] != 1:  # status != 1
                return JsonResponse({'success': False, 'error': '账号已被禁用'})
            
            # 更新最后登录时间
            cursor.execute("""
                UPDATE users SET last_login_time = NOW() WHERE user_id = %s
            """, [user_data[0]])
            
            token = generate_token(user_data[0], user_data[3])
            
            return JsonResponse({
                'success': True,
                'token': token,
                'user_id': user_data[0],
                'username': user_data[1],
                'role': user_data[3]
            })
            
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


@csrf_exempt
@require_http_methods(["POST"])
def admin_register(request):
    try:
        data = json.loads(request.body)
        secret_key = data.get('secret_key')
        if secret_key != ADMIN_REGISTRATION_KEY:
            return JsonResponse({'success': False, 'error': '管理员密钥无效'}, status=403)

        username = data.get('username')
        password = data.get('password')
        display_name = data.get('display_name') or username
        phone = data.get('phone')
        email = data.get('email')

        if not username or not password:
            return JsonResponse({'success': False, 'error': '用户名和密码不能为空'}, status=400)

        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM users WHERE username = %s", [username])
            if cursor.fetchone():
                return JsonResponse({'success': False, 'error': '用户名已存在'}, status=400)

            if phone and phone.strip():
                cursor.execute("SELECT 1 FROM users WHERE phone = %s", [phone])
                if cursor.fetchone():
                    return JsonResponse({'success': False, 'error': '手机号已被使用'}, status=400)

            if email and email.strip():
                cursor.execute("SELECT 1 FROM users WHERE email = %s", [email])
                if cursor.fetchone():
                    return JsonResponse({'success': False, 'error': '邮箱已被使用'}, status=400)

            hashed_password = hash_password(password)
            phone_value = phone if phone and phone.strip() else None
            email_value = email if email and email.strip() else None

            cursor.execute(
                """
                INSERT INTO users (username, password, role, phone, email, status, create_time)
                VALUES (%s, %s, %s, %s, %s, 1, NOW())
                """,
                [username, hashed_password, ADMIN_ROLE, phone_value, email_value]
            )

            admin_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO admins (admin_id, display_name, status, create_time, update_time)
                VALUES (%s, %s, 1, NOW(), NOW())
                """,
                [admin_id, display_name]
            )

            # User permissions are automatically created by tr_user_insert trigger

        detail = f"管理员账号注册：用户名={username}"
        _record_admin_action(admin_id, ADMIN_ACTION_TARGET_SYSTEM, admin_id, 'admin_register', detail, request=request, extra={'username': username})
        return JsonResponse({'success': True, 'message': '管理员注册成功'})

    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@csrf_exempt
@require_http_methods(["POST"])
def admin_login(request):
    try:
        data = json.loads(request.body)
        username = data.get('username')
        password = data.get('password')

        if not username or not password:
            return JsonResponse({'success': False, 'error': '用户名和密码不能为空'}, status=400)

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT user_id, username, password, role, status
                FROM users
                WHERE username = %s AND role = %s
                """,
                [username, ADMIN_ROLE]
            )

            row = cursor.fetchone()
            if not row:
                return JsonResponse({'success': False, 'error': '账号或密码错误'}, status=400)

            # 验证密码
            stored_password = row[2]
            if not bcrypt.checkpw(password.encode('utf-8'), stored_password.encode('utf-8')):
                return JsonResponse({'success': False, 'error': '账号或密码错误'}, status=400)

            if row[4] != 1:
                return JsonResponse({'success': False, 'error': '管理员账号已被禁用'}, status=403)

            cursor.execute("UPDATE users SET last_login_time = NOW() WHERE user_id = %s", [row[0]])

        token = generate_token(row[0], row[3])
        _record_admin_action(row[0], ADMIN_ACTION_TARGET_SYSTEM, row[0], 'admin_login', '管理员登录成功', request=request, extra={})
        return JsonResponse({
            'success': True,
            'token': token,
            'user_id': row[0],
            'username': row[1],
            'role': row[3]
        })

    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)

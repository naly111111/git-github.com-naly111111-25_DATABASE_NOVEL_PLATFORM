#!/usr/bin/env python
"""
删除华为云数据库中所有表、触发器和存储过程的脚本
用于rebuild_cloud_database.bat调用
"""

import os
import django
from django.db import connection

def delete_all_tables():
    """删除数据库中的所有表、触发器和存储过程"""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')
    django.setup()

    print('正在清理数据库...')

    with connection.cursor() as cursor:
        # 1. 删除所有存储过程
        print('正在删除存储过程...')
        cursor.execute("""
            SELECT CONCAT('DROP PROCEDURE IF EXISTS `', routine_name, '`;')
            FROM information_schema.routines
            WHERE routine_schema = DATABASE()
            AND routine_type = 'PROCEDURE'
        """)
        procedures = cursor.fetchall()
        for (proc_sql,) in procedures:
            cursor.execute(proc_sql)
            print(f'已删除存储过程: {proc_sql.split("`")[1]}')
        
        # 2. 删除所有触发器
        print('正在删除触发器...')
        cursor.execute("""
            SELECT CONCAT('DROP TRIGGER IF EXISTS `', trigger_name, '`;')
            FROM information_schema.triggers
            WHERE trigger_schema = DATABASE()
        """)
        triggers = cursor.fetchall()
        for (trigger_sql,) in triggers:
            cursor.execute(trigger_sql)
            print(f'已删除触发器: {trigger_sql.split("`")[1]}')

        # 3. 删除所有视图
        print('正在删除视图...')
        cursor.execute("""
            SELECT CONCAT('DROP VIEW IF EXISTS `', table_name, '`;')
            FROM information_schema.views
            WHERE table_schema = DATABASE()
        """)
        views = cursor.fetchall()
        for (view_sql,) in views:
            cursor.execute(view_sql)
            print(f'已删除视图: {view_sql.split("`")[1]}')

        # 4. 删除所有表
        print('正在删除所有表...')
        cursor.execute('SHOW TABLES')
        tables = [row[0] for row in cursor.fetchall()]

        if tables:
            # 禁用外键检查
            cursor.execute('SET FOREIGN_KEY_CHECKS = 0')
            
            # 删除所有表
            for table in tables:
                try:
                    cursor.execute(f'DROP TABLE IF EXISTS `{table}`')
                    print(f'已删除表: {table}')
                except Exception as e:
                    print(f'删除表 {table} 失败: {e}')
            
            # 重新启用外键检查
            cursor.execute('SET FOREIGN_KEY_CHECKS = 1')
        else:
            print('没有找到表')

    print('数据库清理完成 - 已删除所有存储过程、触发器和表')

if __name__ == '__main__':
    try:
        delete_all_tables()
        exit(0)
    except Exception as e:
        print(f'删除数据库对象时发生错误: {e}')
        exit(1)

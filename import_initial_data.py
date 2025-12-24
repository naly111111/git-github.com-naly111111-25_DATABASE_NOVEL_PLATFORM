#!/usr/bin/env python
"""
导入初始数据的脚本
用于rebuild_cloud_database.bat调用
"""

import os
import django

def import_initial_data():
    """导入初始分类数据"""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'backend.settings')
    django.setup()

    from novel_platform.models import Category

    # 检查是否已有分类数据
    if Category.objects.exists():
        print(f'分类数据已存在，共 {Category.objects.count()} 个分类，跳过导入')
        return

    # 默认分类数据
    default_categories = [
        {'name': '武侠'},
        {'name': '玄幻'},
        {'name': '言情'},
        {'name': '都市'},
        {'name': '历史'},
        {'name': '科幻'},
        {'name': '游戏'},
        {'name': '悬疑'}
    ]
    
    # 创建分类
    for cat_data in default_categories:
        category, created = Category.objects.get_or_create(
            name=cat_data['name'],
            defaults={'sort_num': 0}
        )
        if created:
            print(f'已创建分类: {category.name}')
        else:
            print(f'分类已存在: {category.name}')
    
    print(f'初始分类数据导入完成，共 {Category.objects.count()} 个分类')

if __name__ == '__main__':
    try:
        import_initial_data()
        exit(0)
    except Exception as e:
        print(f'导入初始数据时发生错误: {e}')
        exit(1)

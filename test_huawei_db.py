#!/usr/bin/env python3
"""
华为云数据库连接测试脚本
用于验证华为云TaurusDB数据库连接配置是否正确
"""

import os
import pymysql
from dotenv import load_dotenv
from pathlib import Path

def test_huawei_db_connection():
    """测试华为云数据库连接"""
    
    # 加载环境变量
    load_dotenv()
    
    # 获取数据库配置
    db_host = os.getenv('DB_HOST')
    db_port = int(os.getenv('DB_PORT', 3306))
    db_name = os.getenv('DB_NAME', 'Taurusdb-9cde')
    db_user = os.getenv('DB_USER')
    db_password = os.getenv('DB_PASSWORD')
    ssl_ca_path = os.getenv('SSL_CA_PATH', './certs/ca-bundle.pem')  # 设置默认路径
    
    # 规范化SSL证书路径
    if ssl_ca_path:
        ssl_ca_path = Path(ssl_ca_path).resolve()
    
    print("=== 华为云数据库连接测试 ===")
    print(f"数据库主机: {db_host}")
    print(f"数据库端口: {db_port}")
    print(f"数据库名称: {db_name}")
    print(f"用户名: {db_user}")
    print(f"SSL CA证书路径: {ssl_ca_path}")
    print()
    
    # 检查必要的环境变量
    if not all([db_host, db_user, db_password]):
        print("❌ 错误: 缺少必要的数据库连接信息")
        print("请确保在.env文件中设置了以下环境变量:")
        print("- DB_HOST: 华为云实例IP地址/域名")
        print("- DB_USER: 数据库用户名")
        print("- DB_PASSWORD: 数据库密码")
        return False
    
    # 检查是否为内网IP
    if db_host.startswith(('192.168.', '10.', '172.')):
        print("⚠️  注意: 当前使用内网IP，仅华为云VPC内可访问")
        print("若本地连接，请改用弹性公网IP/域名")
        print()
    
    # SSL配置
    ssl_config = {}
    if ssl_ca_path and os.path.exists(ssl_ca_path):
        ssl_config = {
            'ssl': {
                'ca': str(ssl_ca_path),
                'check_hostname': False  # 关闭主机名验证，避免IP不匹配问题
            }
        }
    elif ssl_ca_path:
        print(f"⚠️  警告: SSL证书文件不存在: {ssl_ca_path}")
        print("请确保已从华为云控制台下载CA证书并放置在正确路径")
        
        # 如果证书不存在，尝试不使用SSL连接
        use_ssl = input("是否尝试不使用SSL连接? (y/n): ").lower() == 'y'
        if not use_ssl:
            return False
    
    conn = None
    try:
        print("🔄 正在连接华为云数据库...")
        
        # 建立数据库连接
        conn = pymysql.connect(
            host=db_host,
            port=db_port,
            user=db_user,
            password=db_password,
            database=db_name,
            **ssl_config
        )
        
        print("✅ 数据库连接成功!")
        
        # 测试基本查询
        with conn.cursor() as cursor:
            # 测试数据库版本
            cursor.execute("SELECT VERSION()")
            version = cursor.fetchone()
            print(f"📊 数据库版本: {version[0]}")
            
            # 测试当前数据库
            cursor.execute("SELECT DATABASE()")
            current_db = cursor.fetchone()
            print(f"📊 当前数据库: {current_db[0]}")
            
            # 测试表列表
            cursor.execute("SHOW TABLES")
            tables = cursor.fetchall()
            print(f"📊 数据表数量: {len(tables)}")
            if tables:
                print("📊 数据表列表:")
                for table in tables:
                    print(f"   - {table[0]}")
        
        print("✅ 所有测试通过!")
        return True
        
    except pymysql.Error as e:
        print(f"❌ 数据库连接失败: {e}")
        print("\n🔧 可能的解决方案:")
        if "SSL" in str(e) or "certificate" in str(e).lower():
            print("1. 关闭SSL主机名验证（已在脚本中设置）")
            print("2. 使用数据库域名而非IP连接")
            print("3. 确认CA证书文件正确且未过期")
        else:
            print("1. 检查网络连接是否正常")
            print("2. 确认华为云实例IP地址和端口是否正确")
            print("3. 验证用户名和密码是否正确")
            print("4. 确认华为云安全组是否允许您的IP访问")
        return False
        
    except Exception as e:
        print(f"❌ 未知错误: {e}")
        return False
        
    finally:
        if conn and conn.open:
            conn.close()
            print("🔒 数据库连接已关闭")

def test_local_db_connection():
    """测试本地数据库连接（备选方案）"""
    
    print("\n=== 本地数据库连接测试 ===")
    
    conn = None
    try:
        print("🔄 正在连接本地数据库...")
        
        conn = pymysql.connect(
            host='localhost',
            port=3306,
            user='root',
            password='113442',
            database='novel_platform',
            charset='utf8mb4'
        )
        
        print("✅ 本地数据库连接成功!")
        
        with conn.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            version = cursor.fetchone()
            print(f"📊 数据库版本: {version[0]}")
            
            cursor.execute("SHOW TABLES")
            tables = cursor.fetchall()
            print(f"📊 数据表数量: {len(tables)}")
        
        return True
        
    except pymysql.Error as e:
        print(f"❌ 本地数据库连接失败: {e}")
        return False
        
    finally:
        if conn and conn.open:
            conn.close()

if __name__ == "__main__":
    print("华为云数据库连接配置测试工具")
    print("=" * 50)
    
    # 首先测试华为云数据库
    huawei_success = test_huawei_db_connection()
    
    if not huawei_success:
        print("\n" + "=" * 50)
        print("华为云数据库连接失败，测试本地数据库作为备选...")
        local_success = test_local_db_connection()
        
        if local_success:
            print("\n💡 建议: 目前使用本地数据库，请配置华为云环境变量后重试")
        else:
            print("\n❌ 两种数据库连接都失败，请检查数据库配置")
    else:
        print("\n🎉 恭喜! 华为云数据库配置成功!")

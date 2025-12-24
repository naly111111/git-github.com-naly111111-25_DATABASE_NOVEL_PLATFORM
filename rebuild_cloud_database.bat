@echo off
chcp 65001 >nul
echo ========================================
echo 华为云数据库重建脚本
echo 警告: 此操作将删除所有数据，请确认后继续
echo ========================================
echo.

echo 确认要删除云端数据库中的所有表和数据吗？(Y/N)
set /p confirm=
if /i not "%confirm%"=="Y" (
    echo 操作已取消
    pause
    exit /b 0
)

echo.
echo 步骤1: 检查Python环境...
python --version >nul 2>&1
if errorlevel 1 (
    echo 错误: 未找到Python，请先安装Python
    pause
    exit /b 1
)

echo 步骤2: 检查虚拟环境...
if not exist "venv" (
    echo 创建虚拟环境...
    python -m venv venv
    if errorlevel 1 (
        echo 错误: 创建虚拟环境失败
        pause
        exit /b 1
    )
)

echo 激活虚拟环境...
call venv\Scripts\activate.bat
if errorlevel 1 (
    echo 错误: 激活虚拟环境失败
    pause
    exit /b 1
)

echo 步骤3: 安装依赖...
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo 错误: 安装依赖失败
    pause
    exit /b 1
)

echo.
echo 步骤4: 测试华为云数据库连接...
python test_huawei_db.py
if errorlevel 1 (
    echo 错误: 华为云数据库连接失败
    echo 请检查 .env 文件中的配置或网络连接
    pause
    exit /b 1
)

echo.
echo 步骤5: 备份当前数据结构（可选）...
python manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.Permission > backup_before_rebuild.json 2>nul
if exist backup_before_rebuild.json (
    echo 数据已备份到 backup_before_rebuild.json
) else (
    echo 备份失败或无数据可备份
)

echo.
echo 步骤6: 删除所有数据库对象（表、触发器、存储过程）...
python delete_all_tables.py
if errorlevel 1 (
    echo 错误: 删除数据库对象时发生错误
    pause
    exit /b 1
)

echo.
echo 步骤7: 重新创建表结构...
python manage.py migrate
if errorlevel 1 (
    echo 错误: 数据库迁移失败
    pause
    exit /b 1
)

@REM echo.
@REM echo 步骤8: 创建超级用户...
@REM python manage.py createsuperuser
@REM if errorlevel 1 (
@REM     echo 警告: 创建超级用户失败，请稍后手动创建
@REM )

echo.
echo 步骤9: 导入初始数据...
python import_initial_data.py

echo.
echo 步骤10: 验证数据库状态...
python verify_database.py

echo.
echo ========================================
echo 华为云数据库重建完成！
echo ========================================
echo.
echo 数据库状态:
echo - 所有表已重新创建
echo - 所有触发器已重新创建
echo - 所有存储过程已重新创建
echo - 初始数据已导入
echo.
echo 下一步操作：
echo 1. 运行 start_all.bat 启动项目
echo 2. 访问 http://localhost:8000/admin 管理数据
echo 3. 访问 http://localhost:8080 使用前端应用
echo.
echo 备份文件: backup_before_rebuild.json (如果存在)
echo.
pause
